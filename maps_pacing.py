"""Local conservative Maps policy; not a published source rate limit.

A single process-wide gate covers DNS, curl and validation per Maps hop.
No retry is performed. A source block latches until process/operator reset.
"""
import threading
from contextlib import contextmanager
from email.utils import parsedate_to_datetime
import time

class MapsPacing:
    def __init__(self, minimum=.5):
        if not .5 <= minimum <= 3.5: raise ValueError('Maps pause outside safety bounds')
        self.minimum=minimum
        self.delay=minimum
        self.last_finished=None
        self.failures=0
        self.blocked=None
        self.retry_after=None
        self.retry_until=None
        self.lock=threading.Lock()

    def failure(self):
        self.failures+=1
        if self.failures>=2: self.delay=min(3.5,self.delay*2)

    def success(self):
        self.failures=0
        self.delay=max(self.minimum,self.delay/2)

    def block(self, reason, retry_after=None):
        self.blocked=reason
        self.defer(retry_after)

    def defer(self, retry_after):
        if retry_after is not None:
            try: seconds=max(0,int(retry_after))
            except ValueError:
                try: seconds=max(0,parsedate_to_datetime(retry_after).timestamp()-time.time())
                except (ValueError,TypeError,OverflowError): return
            self.retry_after=seconds
            self.retry_until=time.monotonic()+seconds

    @contextmanager
    def slot(self, deadline, unavailable, blocked):
        if not self.lock.acquire(timeout=max(0,deadline-time.monotonic())):
            raise unavailable('Лимит ожидания очереди Maps')
        entered=False
        try:
            if self.blocked: raise blocked(self.blocked)
            now=time.monotonic()
            wait=max(0,self.delay-(now-self.last_finished)) if self.last_finished is not None else 0
            if self.retry_until is not None: wait=max(wait,self.retry_until-now)
            if now+wait>=deadline: raise unavailable('Лимит ожидания паузы Maps')
            if wait: time.sleep(wait)
            entered=True
            yield
        except blocked as exc:
            self.blocked=str(exc)
            raise
        finally:
            if entered: self.last_finished=time.monotonic()
            self.lock.release()
