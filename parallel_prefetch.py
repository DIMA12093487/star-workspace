"""Explicit bounded I/O gate, enabled at cap2 by the approved server factory.

Other callers remain opt-in; benchmark arms install one shared gate explicitly.
SafeHTTP owns URL validation, pinned public DNS, bounded curl, redirects,
Retry-After, CAPTCHA and source block detection.
"""
import threading,time
from contextlib import contextmanager
from maps_pacing import MapsPacing

class BoundedTrace(list):
 """Keep JSON/list compatibility for the bounded read-only benchmark."""
 def append(self,event):
  if len(self)>=4096:del self[:1024]
  super().append(event)

class PrototypeMapsPacing(MapsPacing):
 def __init__(self,workers=1):
  super().__init__()
  if type(workers) is not int or workers not in (1,2,4):raise ValueError('workers must be 1, 2 or 4')
  self.workers=workers;self.active=0;self.last_started=None
  self.condition=threading.Condition(threading.RLock());self.events=BoundedTrace();self.maximum=0
 def failure(self):
  with self.condition:super().failure();self.condition.notify_all()
 def success(self):
  with self.condition:super().success();self.condition.notify_all()
 def defer(self,retry_after):
  with self.condition:super().defer(retry_after);self.condition.notify_all()
 def block(self,reason,retry_after=None):
  with self.condition:super().block(reason,retry_after);self.condition.notify_all()
 def request_start(self,deadline,unavailable,blocked):
  """Pace actual HTTP dispatch AFTER DNS, not only pre-DNS reservations."""
  with self.condition:
   while True:
    if self.blocked:raise blocked(self.blocked)
    admission=getattr(self,'admission',None)
    if admission is not None:admission()
    now=time.monotonic();anchor=getattr(self,'last_request_started',None)
    pause=max(0,self.delay-(now-anchor)) if anchor is not None else 0
    if self.retry_until is not None:pause=max(pause,self.retry_until-now)
    if now+pause>=deadline:raise unavailable('Prototype HTTP dispatch deadline')
    if pause:self.condition.wait(timeout=pause);continue
    self.last_request_started=now;self.events.append(dict(event='http_start',at=now,active=self.active,thread=threading.get_ident()));return
 @contextmanager
 def slot(self,deadline,unavailable,blocked):
  entered=False
  with self.condition:
   while True:
    if self.blocked:raise blocked(self.blocked)
    admission=getattr(self,'admission',None)
    if admission is not None:admission()
    now=time.monotonic()
    if now>=deadline:raise unavailable('Prototype Maps queue deadline')
    if self.active>=self.workers:
     self.condition.wait(timeout=min(.1,deadline-now));continue
    anchor=self.last_finished if self.workers==1 else self.last_started
    pause=max(0,self.delay-(now-anchor)) if anchor is not None else 0
    if self.retry_until is not None:pause=max(pause,self.retry_until-now)
    if now+pause>=deadline:raise unavailable('Prototype Maps pacing deadline')
    if pause:
     # Condition wait releases the state lock; a block wakes all waiters.
     self.condition.wait(timeout=pause);continue
    self.active+=1;self.maximum=max(self.maximum,self.active);self.last_started=now
    self.events.append(dict(event='start',at=now,active=self.active));entered=True;break
  try:yield
  except blocked as exc:
   self.block(str(exc));raise
  finally:
   if entered:
    with self.condition:
     self.active-=1;self.last_finished=time.monotonic()
     self.events.append(dict(event='finish',at=self.last_finished,active=self.active,thread=threading.get_ident()));self.condition.notify_all()

class PrototypeTransport:
 """Explicit bounded I/O permits, one site request per redirect-hop host."""
 def __init__(self,evidence_dir=None,*,workers=1):
  if type(workers) is not int or workers not in (1,2,4):raise ValueError('workers must be 1, 2 or 4')
  self.workers=workers
  self.evidence_dir=evidence_dir;self.local=threading.local();self.permits=threading.BoundedSemaphore(workers)
  self.lock=threading.Lock();self.hosts={}
 def get(self,url):
  import maps_reader as m
  if not isinstance(m._MAPS_PACING,PrototypeMapsPacing):
   raise ValueError('Install the shared prototype gate explicitly in an isolated process')
  if m._MAPS_PACING.workers!=self.workers:
   raise ValueError('Prototype transport and shared gate capacities must match')
  if not self.permits.acquire(timeout=15):raise m.p.Unavailable('Prototype I/O queue deadline')
  try:
   if m._MAPS_PACING.blocked:raise m.p.Blocked(m._MAPS_PACING.blocked)
   if not hasattr(self.local,'http'):
    owner=self
    class HopLockedHTTP(m.SafeHTTP):
     def _hop(http,url,started,maps):
      if maps:return super()._hop(url,started,maps)
      # Lock the resolved redirect destination too, not just the initial URL.
      with owner.lock:hostlock=owner.hosts.setdefault(m.p.domain(url),threading.Lock())
      if not hostlock.acquire(timeout=max(0,15-(time.monotonic()-started))):raise m.p.Unavailable('Prototype site host deadline')
      try:
       if m._MAPS_PACING.blocked:raise m.p.Blocked(m._MAPS_PACING.blocked)
       return super()._hop(url,started,maps)
      finally:hostlock.release()
    self.local.http=HopLockedHTTP(evidence_dir=self.evidence_dir)
   try:return self.local.http.get(url)
   except m.p.Blocked as exc:
    m._MAPS_PACING.block(str(exc));raise
  finally:self.permits.release()
