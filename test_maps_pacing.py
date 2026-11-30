"""TESTONLY deterministic pacing; no network or real sleep."""
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import maps_reader as m

URL='https://yandex.ru/maps/'
class PacingTests(unittest.TestCase):
    def setUp(self):
        self.guard=patch.object(m,'_MAPS_PACING',m.MapsPacing())
        self.guard.start(); self.addCleanup(self.guard.stop)

    def test_default_pause_is_half_second_between_completed_requests(self):
        clock=[100.0]; starts=[]
        def sleep(n): clock[0]+=n
        def run(*a,**kw):
            starts.append(clock[0]); clock[0]+=.2
            return SimpleNamespace(returncode=0,stdout=b'HTTP/1.1 200 OK\r\n\r\n<html>public</html>')
        with patch.object(m.time,'monotonic',side_effect=lambda:clock[0]),patch.object(m.time,'sleep',side_effect=sleep),patch.object(m,'resolve_public',return_value=['77.88.55.55']),patch.object(m.subprocess,'run',side_effect=run),patch.object(m.p,'assert_page'):
            http=m.SafeHTTP(); http.get(URL); http.get(URL)
        self.assertAlmostEqual(starts[1]-starts[0],.7)

    def test_readers_share_pause_and_repeated_failures_back_off(self):
        clock=[100.0]; starts=[]; outcomes=[503,503,200,200]
        def run(*a,**kw):
            starts.append(clock[0]); clock[0]+=.2
            status=outcomes.pop(0)
            return SimpleNamespace(returncode=0,stdout=('HTTP/1.1 %d OK\r\n\r\npublic'%status).encode())
        with patch.object(m.time,'monotonic',side_effect=lambda:clock[0]),patch.object(m.time,'sleep',side_effect=lambda n:clock.__setitem__(0,clock[0]+n)),patch.object(m,'resolve_public',return_value=['77.88.55.55']),patch.object(m.subprocess,'run',side_effect=run),patch.object(m.p,'assert_page'):
            for _ in range(2):
                with self.assertRaises(m.p.Unavailable): m.SafeHTTP().get(URL)
            m.SafeHTTP().get(URL); m.SafeHTTP().get(URL)
        self.assertAlmostEqual(starts[1]-starts[0],.7)
        self.assertAlmostEqual(starts[2]-starts[1],1.2)
        self.assertAlmostEqual(starts[3]-starts[2],.7)

    def test_429_stops_other_readers_without_retry_and_keeps_retry_after(self):
        response=SimpleNamespace(returncode=0,stdout=b'HTTP/1.1 429 Too Many Requests\r\nRetry-After: 120\r\n\r\nblocked')
        with patch.object(m,'resolve_public',return_value=['77.88.55.55']),patch.object(m.subprocess,'run',return_value=response) as run,patch.object(m.time,'sleep'):
            for _ in range(2):
                with self.assertRaises(m.p.Blocked): m.SafeHTTP().get(URL)
            self.assertEqual(run.call_count,1)
            self.assertEqual(m._MAPS_PACING.retry_after,120)

    def test_503_retry_after_is_honored_without_retry(self):
        clock=[100.0]; starts=[]; statuses=[b'HTTP/1.1 503 Unavailable\r\nRetry-After: 2\r\n\r\nbusy',b'HTTP/1.1 200 OK\r\n\r\npublic']
        def run(*a,**kw):
            starts.append(clock[0]); return SimpleNamespace(returncode=0,stdout=statuses.pop(0))
        with patch.object(m.time,'monotonic',side_effect=lambda:clock[0]),patch.object(m.time,'sleep',side_effect=lambda n:clock.__setitem__(0,clock[0]+n)),patch.object(m,'resolve_public',return_value=['77.88.55.55']),patch.object(m.subprocess,'run',side_effect=run),patch.object(m.p,'assert_page'):
            with self.assertRaises(m.p.Unavailable): m.SafeHTTP().get(URL)
            m.SafeHTTP().get(URL)
        self.assertAlmostEqual(starts[1]-starts[0],2)

    def test_parallel_readers_and_shared_reader_never_overlap(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor
        for shared in (False,True):
            with self.subTest(shared=shared):
                m._MAPS_PACING=m.MapsPacing()
                clock=[100.0]; entered=threading.Event(); release=threading.Event(); second=threading.Event(); starts=[]
                def run(*a,**kw):
                    starts.append(clock[0])
                    if len(starts)==1:
                        entered.set()
                        if not release.wait(2): raise AssertionError('TESTONLY release timeout')
                    clock[0]+=.2
                    return SimpleNamespace(returncode=0,stdout=b'HTTP/1.1 200 OK\r\n\r\npublic')
                a=m.SafeHTTP(); b=a if shared else m.SafeHTTP()
                def other():
                    second.set(); return b.get(URL)
                with patch.object(m.time,'monotonic',side_effect=lambda:clock[0]),patch.object(m.time,'sleep',side_effect=lambda n:clock.__setitem__(0,clock[0]+n)),patch.object(m,'resolve_public',return_value=['77.88.55.55']),patch.object(m.subprocess,'run',side_effect=run),patch.object(m.p,'assert_page'),ThreadPoolExecutor(2) as pool:
                    first=pool.submit(a.get,URL)
                    self.assertTrue(entered.wait(2))
                    next_=pool.submit(other)
                    self.assertTrue(second.wait(2))
                    self.assertEqual(len(starts),1)
                    release.set(); first.result(timeout=2); next_.result(timeout=2)
                self.assertAlmostEqual(starts[1]-starts[0],.7)

    def test_captcha_latches_and_transport_failure_is_not_retried(self):
        response=SimpleNamespace(returncode=0,stdout=b'HTTP/1.1 200 OK\r\n\r\n<div class="smartcaptcha">challenge</div>')
        with patch.object(m,'resolve_public',return_value=['77.88.55.55']),patch.object(m.subprocess,'run',return_value=response) as run:
            for _ in range(2):
                with self.assertRaises(m.p.Blocked): m.SafeHTTP().get(URL)
            self.assertEqual(run.call_count,1)
        m._MAPS_PACING=m.MapsPacing()
        with patch.object(m,'resolve_public',return_value=['77.88.55.55']),patch.object(m.subprocess,'run',side_effect=OSError('TESTONLY transport')) as run:
            with self.assertRaises(m.p.Unavailable): m.SafeHTTP().get(URL)
            self.assertEqual(run.call_count,1)
            self.assertEqual(m._MAPS_PACING.failures,1)

    def test_retry_after_date_and_deadline_and_delay_cap(self):
        from email.utils import formatdate
        pacing=m._MAPS_PACING
        with patch.object(m.time,'time',return_value=1000),patch.object(m.time,'monotonic',return_value=100):
            pacing.defer(formatdate(1120,usegmt=True))
            self.assertEqual(pacing.retry_after,120)
            with patch.object(m.time,'sleep') as sleep, self.assertRaises(m.p.Unavailable):
                with pacing.slot(115,m.p.Unavailable,m.p.Blocked): self.fail('request beyond deadline')
            sleep.assert_not_called()
        for _ in range(20): pacing.failure()
        self.assertEqual(pacing.delay,3.5)
        for _ in range(20): pacing.success()
        self.assertEqual(pacing.delay,.5)
        for minimum in (0,.49,3.6):
            with self.assertRaises(ValueError): m.MapsPacing(minimum)

if __name__=='__main__': unittest.main()
