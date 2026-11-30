"""Bounded contact preparation. Coordinator owns admission and public updates.

Workers mutate detached company rows only. Transport factories MUST return an
independent HTTP client; never pass a shared Playwright page. No storage owner.
"""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from copy import deepcopy
import threading
from urllib.parse import urlsplit


class ContactTransport:
    """Thread-local clients, one active request per host, bounded singleflight LRU."""
    def __init__(self, factory, max_documents=128, check=lambda:None):
        self.factory=factory; self.max_documents=max_documents;self.check=check
        self.local=threading.local(); self.lock=threading.Lock()
        self.hosts={}; self.cache=OrderedDict()

    def get(self, url):
        host=(urlsplit(url).hostname or '').lower()
        with self.lock:
            gate=self.hosts.setdefault(host,threading.Lock())
        with gate:
            self.check()  # a host wait is an await-equivalent authorization boundary
            with self.lock:
                if url in self.cache:
                    failed,value=self.cache[url]; self.cache.move_to_end(url)
                    if failed:raise value
                    return value
            if not hasattr(self.local,'fetch'):self.local.fetch=self.factory()
            try:value=self.local.fetch(url); failed=False
            except Exception as exc:value=exc;failed=True
            with self.lock:
                self.cache[url]=(failed,value)
                while len(self.cache)>self.max_documents:self.cache.popitem(last=False)
            if failed:raise value
            return value


class ContactPipeline:
    def __init__(self, *, workers, fetch_factory, cancel, state=None):
        if type(workers) is not int or workers not in (1,2,4):raise ValueError('contact_workers must be 1, 2 or 4')
        self.workers=workers;self.capacity=workers*2;self.cancel=cancel;self.halt=threading.Event()
        self.transport=ContactTransport(fetch_factory,check=self.check_transport)
        self.lock=threading.Lock(); self.state=deepcopy(state or {})
        self.futures={};self.peak=0

    def check_transport(self):
        if self.cancel.is_set() or self.halt.is_set():
            from maps_reader import p
            raise p.Stopped('cancelled or target reached before HTTP')

    def snapshot(self):
        with self.lock:return deepcopy(self.state)

    def pending(self):
        return [deepcopy(v['row']) for v in self.snapshot().values() if v['stage'] not in ('accepted','rejected')]

    def metrics(self):
        snapshot=self.snapshot();rows=list(snapshot.values())
        return dict(contact_candidates=len(snapshot),contact_inflight=len(self.futures),
                    contact_checking=sum(v['stage']=='preparing' for v in rows),
                    contact_queued=sum(v['stage']=='qualified' for v in rows),
                    contact_checked=sum(v.get('checked',False) for v in rows),
                    contact_qualified=sum(v['stage']=='accepted' for v in rows),
                    contact_unavailable=sum(v.get('unavailable',False) for v in rows),
                    contact_queue_capacity=self.capacity,contact_peak_inflight=self.peak)

    def run(self, candidates, *, prepare, admit, full, check, publish, pump=lambda:None):
        """Consume cheap-qualified candidates while independent HTTP jobs execute.

        `admit` is coordinator-only and rechecks typed policy/chain reservations.
        All started work is joined on pause/error; pending/prepared rows survive.
        """
        def saved(row,stage,**extra):
            with self.lock:
                previous=self.state.get(row['key'],{})
                self.state[row['key']]=dict(previous,row=deepcopy(row),stage=stage,**extra)
        def worker(row):
            saved(row,'preparing')
            def persist():saved(row,'preparing')
            try:
                prepare(row,self.transport.get,persist)
            finally:
                saved(row,'prepared',checked='contact_preparation' in row,
                      unavailable=row.get('contact_preparation',{}).get('complete') is False)
            return row
        def drain(block=False):
            if not self.futures:return
            done,_=wait(self.futures,timeout=0.05 if block else 0,return_when=FIRST_COMPLETED)
            for future in done:
                key=self.futures.pop(future)
                if full():continue
                row=future.result()
                check()  # stop after last awaited HTTP, before admission
                if full():continue
                reason=admit(row)
                saved(row,('unavailable' if reason=='contact_unavailable' else 'rejected') if reason else 'accepted',reason=reason)
                if full():self.halt.set()
            publish(True)
        pool=ThreadPoolExecutor(max_workers=self.workers,thread_name_prefix='contact-prepare')
        try:
            candidates=iter(candidates)
            while True:
                check();drain()
                if full():break
                try:row=next(candidates)
                except StopIteration:break
                entry=self.snapshot().get(row['key'])
                if entry and entry['stage'] in ('accepted','rejected'):continue
                if row['key'] in self.futures.values():continue
                # The producer has yielded ownership. Conserve this row before
                # any cancellation, completed-target drain or backpressure I/O.
                saved(row,'qualified')
                check();drain()
                if full():break
                while len(self.futures)>=self.capacity:
                    check();pump();drain(True)
                    if full():break
                if full():break
                saved(row,'qualified');publish(True)
                self.futures[pool.submit(worker,deepcopy(row))]=row['key']
                self.peak=max(self.peak,len(self.futures))
            while self.futures and not full():check();drain(True)
        finally:
            # Do not abandon background work or leak clients past the job slot.
            # Guarded transport requests and company slices have their own bounds.
            self.halt.set()
            for future in self.futures:future.cancel()
            pool.shutdown(wait=True,cancel_futures=True)
            self.futures.clear()
            self.halt.clear()
            publish(True)
