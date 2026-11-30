"""TESTONLY parent acceptance: real loopback HTTP, isolated DB, fake readers.
No real source requests, accounts, production workspace or browser profiles.
"""
import concurrent.futures
from http.client import HTTPConnection
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
import server

KINDS=('maps','google_maps','dgis')

class IndependentHTTPAcceptance(unittest.TestCase):
    def test_three_workers_via_http_and_exact_stop_without_cross_cancellation(self):
        entered={kind:threading.Event() for kind in KINDS}
        events={}
        class Reader:
            def __init__(self,kind):self.kind=kind
            def run(self,settings,callback,event,resume=None):
                events[self.kind]=event
                callback({'progress':{'stage':'collecting','candidates':KINDS.index(self.kind)+1,'accepted':0,'rejected':0,'fetched':1}})
                entered[self.kind].set()
                event.wait(12)
                stopped=event.is_set()
                return {'status':'cancelled' if stopped else 'partial','results':[],
                        'progress':{'stage':'finished','accepted':0},
                        'summary':{'reason':'cancelled' if stopped else 'deadline','accepted':0,'requested':settings['limit'],'shortfall':settings['limit']},'errors':[]}
            def close(self):pass
        with tempfile.TemporaryDirectory(prefix='TESTONLY-parent-independent-') as tmp:
            store=server.Store(Path(tmp))
            manager=server.Manager(store,reader_factory=lambda path:Reader('maps'),
                google_reader_factory=lambda path:Reader('google_maps'),
                dgis_reader_factory=lambda path:Reader('dgis'),dgis_profile_busy=lambda path:False)
            # TESTONLY local state, no browser/OAuth launch.
            manager.google_maps_auth._set('connected','TESTONLY parent HTTP fixture')
            http=server.make_server(manager,0)
            thread=threading.Thread(target=http.serve_forever,name='TESTONLY-parent-http')
            thread.start()
            def request(path,method='GET',body=None):
                conn=HTTPConnection('127.0.0.1',http.server_port,timeout=4)
                try:
                    conn.request(method,path,body=json.dumps(body).encode() if body is not None else None,
                        headers={'Origin':'http://127.0.0.1:'+str(http.server_port),'X-Repustar-Request':'1','Content-Type':'application/json'})
                    response=conn.getresponse();return response.status,json.loads(response.read())
                finally:conn.close()
            def start(kind):
                return request('/api/jobs','POST',{'kind':kind,'settings':{'query':'TESTONLY','city':'Москва','limit':10}})
            try:
                with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
                    replies=dict(zip(KINDS,pool.map(start,KINDS)))
                self.assertEqual({k:v[0] for k,v in replies.items()},{k:201 for k in KINDS},replies)
                for kind in KINDS:self.assertTrue(entered[kind].wait(2),kind)
                ids={kind:replies[kind][1]['id'] for kind in KINDS}
                self.assertEqual(len({id(event) for event in events.values()}),3)
                code,jobs=request('/api/jobs');self.assertEqual(code,200)
                self.assertEqual({j['id'] for j in jobs if j['status']=='running'},set(ids.values()))
                for kind in KINDS:
                    self.assertEqual(start(kind)[0],409,kind)
                self.assertEqual(len(request('/api/jobs')[1]),3,'Conflict must not create orphan jobs')
                code,stopped=request('/api/jobs/'+ids['google_maps']+'/cancel','POST',{})
                self.assertEqual(code,200,stopped)
                self.assertTrue(events['google_maps'].is_set())
                self.assertFalse(events['maps'].is_set());self.assertFalse(events['dgis'].is_set())
                until=time.monotonic()+3
                while True:
                    saved=request('/api/jobs/'+ids['google_maps'])[1]
                    if saved['status']=='cancelled':break
                    self.assertLess(time.monotonic(),until,saved);time.sleep(.02)
                for kind in ('maps','dgis'):
                    saved=request('/api/jobs/'+ids[kind])[1]
                    self.assertEqual(saved['status'],'running')
                    self.assertEqual(saved['progress']['candidates'],KINDS.index(kind)+1)
                # Cancelling the already finished job cannot touch another worker.
                self.assertEqual(request('/api/jobs/'+ids['google_maps']+'/cancel','POST',{})[0],200)
                self.assertFalse(events['maps'].is_set());self.assertFalse(events['dgis'].is_set())
                manager.close()
                self.assertTrue(all(event.is_set() for event in events.values()))
                self.assertEqual({j['status'] for j in request('/api/jobs')[1]},{'cancelled'})
                self.assertEqual(store.leads(),[])
            finally:
                for event in events.values():event.set()
                manager.close();http.shutdown();http.server_close();thread.join(3);store.close()
                self.assertFalse(thread.is_alive())

if __name__=='__main__':unittest.main()
