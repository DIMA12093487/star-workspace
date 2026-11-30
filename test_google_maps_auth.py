"""Offline-only login lifecycle and backend contract tests; never live auth."""
import tempfile
import threading
import time
import unittest
from pathlib import Path


def eventually(predicate):
    end=time.monotonic()+2
    while time.monotonic()<end:
        if predicate():return
        time.sleep(.005)
    raise AssertionError('worker did not settle')


class AuthTests(unittest.TestCase):
    def test_connected_profile_busy_refuses_without_revoking_session(self):
        from google_maps_auth import GoogleMapsAuthService,GoogleMapsAuthBusy
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as folder:
            busy=Mock(return_value=True)
            service=GoogleMapsAuthService(folder,profile_busy=busy)
            service._set('connected','Google Карты подключены')
            with self.assertRaisesRegex(GoogleMapsAuthBusy,'Профиль Google Карт занят окном входа. Дождитесь его закрытия'):
                service.require_connected()
            self.assertTrue(service.status()['connected'])
            busy.assert_called_once_with(Path(folder)/'google-maps-profile')
            busy.return_value=False
            self.assertEqual(service.require_connected(),Path(folder)/'google-maps-profile')
            self.assertTrue(service.status()['connected'])
            service.close()

    def test_headless_session_waits_for_delayed_account_control(self):
        from google_maps_auth import LoginBrowser
        from unittest.mock import MagicMock
        from playwright.sync_api import TimeoutError as BrowserTimeout
        browser=LoginBrowser.__new__(LoginBrowser)
        browser.page=MagicMock();browser.page.is_closed.return_value=False
        browser.page.url='https://www.google.com/maps/'
        locator=browser.page.locator.return_value.first
        locator.is_visible.return_value=False
        def arrive(**kwargs):locator.is_visible.return_value=True
        locator.wait_for.side_effect=arrive
        self.assertTrue(browser.signed_in())
        locator.wait_for.assert_called_once_with(state='visible',timeout=15000)
        locator.wait_for.side_effect=BrowserTimeout('not ready')
        locator.is_visible.return_value=False
        self.assertFalse(browser.signed_in())

    def test_status_passive_and_no_profile_receipt_proves_connection(self):
        from google_maps_auth import GoogleMapsAuthService
        with tempfile.TemporaryDirectory() as folder:
            calls=[]
            profile=Path(folder)/'google-maps-profile';profile.mkdir()
            (profile/'receipt.json').write_text('{}')
            service=GoogleMapsAuthService(folder,browser_factory=lambda p:calls.append(p))
            self.assertEqual(service.status(),dict(phase='disconnected',connected=False,message='Google Карты не подключены',checked_at=None,health='unknown'))
            self.assertEqual(calls,[])
            service.close()

    def test_explicit_start_waits_for_positive_ui_and_closes_before_connected(self):
        from google_maps_auth import GoogleMapsAuthService
        with tempfile.TemporaryDirectory() as folder:
            signed=threading.Event();closing=threading.Event();release=threading.Event();calls=[]
            class Browser:
                def signed_in(self):return signed.is_set()
                def close(self):closing.set();release.wait(2)
            def factory(profile):calls.append(profile);return Browser()
            service=GoogleMapsAuthService(folder,browser_factory=factory,poll_seconds=.005)
            try:
                service.start()
                eventually(lambda:service.status()['phase']=='waiting')
                self.assertFalse(service.status()['connected'])
                self.assertEqual(calls,[Path(folder)/'google-maps-profile'])
                signed.set();self.assertTrue(closing.wait(2))
                self.assertFalse(service.status()['connected'])
                release.set();eventually(lambda:service.status()['connected'])
                self.assertEqual(service.status()['phase'],'connected')
            finally:release.set();service.close()

    def test_cancel_timeout_and_provider_failure_are_bounded_and_sanitized(self):
        from google_maps_auth import GoogleMapsAuthService
        with tempfile.TemporaryDirectory() as folder:
            closed=[]
            class Browser:
                def signed_in(self):return False
                def close(self):closed.append(True)
            service=GoogleMapsAuthService(folder,browser_factory=lambda p:Browser(),poll_seconds=.005,timeout_seconds=.03)
            service.start();eventually(lambda:service.status()['phase']=='failed')
            self.assertEqual(closed,[True]);self.assertFalse(service.status()['connected'])
            service.start();service.cancel()
            eventually(lambda:service.status()['phase']=='disconnected')
            service.close()
            def broken(profile):raise RuntimeError('secret-account-and-url')
            service=GoogleMapsAuthService(folder,browser_factory=broken,poll_seconds=.005)
            service.start();eventually(lambda:service.status()['phase']=='failed')
            self.assertNotIn('secret',str(service.status()));service.close()

    def test_start_refuses_busy_search_and_close_blocks_future_start(self):
        from google_maps_auth import GoogleMapsAuthService,GoogleMapsAuthBusy
        with tempfile.TemporaryDirectory() as folder:
            calls=[]
            service=GoogleMapsAuthService(folder,browser_factory=lambda p:calls.append(p),search_busy=lambda:True)
            with self.assertRaises(GoogleMapsAuthBusy):service.start()
            self.assertEqual(calls,[])
            service.close()
            with self.assertRaises(GoogleMapsAuthBusy):service.start()

    def test_session_verifier_uses_dedicated_headless_profile_and_official_ui_only(self):
        from google_maps_auth import LoginBrowser
        from unittest.mock import MagicMock,patch
        pw=MagicMock();context=pw.chromium.launch_persistent_context.return_value
        page=context.pages[0];page.url='https://www.google.com/maps/'
        page.is_closed.return_value=False
        page.locator.return_value.first.is_visible.return_value=True
        with tempfile.TemporaryDirectory() as folder,patch('playwright.sync_api.sync_playwright') as factory:
            factory.return_value.start.return_value=pw
            browser=LoginBrowser(Path(folder)/'google-maps-profile')
            self.assertTrue(browser.signed_in())
            page.url='https://evil.example/maps/'
            self.assertFalse(browser.signed_in())
            page.url='https://www.google.com/maps-not-maps/'
            self.assertFalse(browser.signed_in())
            page.url='https://accounts.google.com/ServiceLogin'
            self.assertFalse(browser.signed_in())
            page.url='https://www.google.com/maps/'
            page.locator.return_value.first.is_visible.return_value=False
            self.assertFalse(browser.signed_in())
            browser.close()
            args=pw.chromium.launch_persistent_context.call_args
            self.assertEqual(args.args,(str(Path(folder)/'google-maps-profile'),))
            self.assertEqual(args.kwargs['headless'],True)
            self.assertEqual(args.kwargs['channel'],'chrome')
            self.assertNotIn('args',args.kwargs)
            self.assertLessEqual(args.kwargs['timeout'],15000)
            self.assertLessEqual(page.goto.call_args.kwargs['timeout'],15000)
            self.assertIn('SignOutOptions',page.locator.call_args.args[0])
            context.close.assert_called_once();pw.stop.assert_called_once()
            context.cookies.assert_not_called();context.storage_state.assert_not_called()
            page.screenshot.assert_not_called();page.content.assert_not_called()

    def test_worker_launch_failure_is_failed_not_stuck_starting(self):
        from google_maps_auth import GoogleMapsAuthService
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as folder:
            service=GoogleMapsAuthService(folder)
            with patch('threading.Thread.start',side_effect=RuntimeError('private')):
                with self.assertRaises(RuntimeError):service.start()
            self.assertEqual(service.status()['phase'],'failed')
            self.assertNotIn('private',str(service.status()))
            service.close()


    def test_cancel_does_not_revoke_already_verified_session(self):
        from google_maps_auth import GoogleMapsAuthService
        with tempfile.TemporaryDirectory() as folder:
            class Browser:
                def signed_in(self):return True
                def close(self):pass
            service=GoogleMapsAuthService(folder,browser_factory=lambda p:Browser(),profile_busy=lambda p:False)
            service.start();eventually(lambda:service.status()['connected'])
            service._thread.join(2)
            self.assertTrue(service.cancel()['connected'])
            self.assertEqual(service.require_connected(),Path(folder)/'google-maps-profile')
            service.close()


class BackendTests(unittest.TestCase):
    def test_google_start_requires_auth_before_creating_job_yandex_unchanged(self):
        import server
        from unittest.mock import MagicMock
        with tempfile.TemporaryDirectory() as folder:
            store=server.Store(folder)
            reader=MagicMock();reader.run.return_value=dict(status='completed',summary={})
            manager=server.Manager(store,reader_factory=lambda p:reader,google_reader_factory=lambda p:reader)
            try:
                with self.assertRaises(server.Conflict):manager.start(dict(kind='google_maps',settings=dict(city='Москва',limit=1)))
                self.assertEqual(store.jobs(),[])
                job=manager.start(dict(kind='maps',settings=dict(city='Москва',limit=1)))
                manager.join();self.assertEqual(store.get(job['id'])['status'],'completed')
            finally:manager.close();store.close()
    def test_http_auth_is_passive_guarded_empty_payload_and_whitelisted(self):
        from http.client import HTTPConnection
        import json
        from types import SimpleNamespace
        from unittest.mock import patch
        import server
        with tempfile.TemporaryDirectory() as folder:
            store=server.Store(folder);manager=server.Manager(store)
            http=server.LocalServer(('127.0.0.1',0),server.Handler)
            http.manager=manager;http.crm=SimpleNamespace(dispatch=lambda *a:False)
            thread=threading.Thread(target=http.serve_forever);thread.start()
            def request(method,path,body=None,guard=True):
                conn=HTTPConnection('127.0.0.1',http.server_port,timeout=3)
                headers={}
                if method=='POST':
                    headers={'Content-Type':'application/json'}
                    if guard:headers.update(Origin='http://127.0.0.1:'+str(http.server_port),**{'X-Repustar-Request':'1'})
                conn.request(method,path,None if body is None else json.dumps(body),headers)
                response=conn.getresponse();data=json.loads(response.read());code=response.status;conn.close()
                return code,data
            try:
                with patch.object(manager.google_maps_auth,'start',wraps=manager.google_maps_auth.start) as start:
                    code,data=request('GET','/api/google-maps/auth/status')
                    self.assertEqual(code,200);self.assertEqual(set(data),{'phase','connected','message','health'})
                    self.assertEqual(data['health'],'unknown')
                    self.assertEqual(data['phase'],'disconnected');start.assert_not_called()
                self.assertEqual(request('GET','/api/google-maps/auth/start')[0],405)
                self.assertEqual(request('POST','/api/google-maps/auth/status',{})[0],405)
                self.assertEqual(request('POST','/api/google-maps/auth/start',{},guard=False)[0],403)
                self.assertEqual(request('POST','/api/google-maps/auth/start',{'profile_dir':'bad'})[0],400)
                closed=[]
                class Browser:
                    def signed_in(self):return False
                    def close(self):closed.append(True)
                manager.google_maps_auth._browser_factory=lambda p:Browser()
                self.assertEqual(request('POST','/api/google-maps/auth/start',{})[0],200)
                eventually(lambda:manager.google_maps_auth.status()['phase']=='waiting')
                self.assertEqual(request('POST','/api/jobs',dict(kind='google_maps',settings=dict(city='Москва',limit=1)))[0],409)
                self.assertEqual(store.jobs(),[])
                self.assertEqual(request('POST','/api/google-maps/auth/cancel',{})[0],200)
                eventually(lambda:bool(closed))
                with patch.object(manager.google_maps_auth,'status',return_value=dict(phase='connected',connected=True,message='secret@example.org',cookies='secret',profile_dir='private')):
                    _,data=request('GET','/api/google-maps/auth/status')
                    self.assertEqual(set(data),{'phase','connected','message'});self.assertNotIn('secret',str(data))
            finally:
                http.shutdown();http.server_close();thread.join();manager.close();store.close()
            self.assertTrue(manager.google_maps_auth._closed)
    def test_verified_profile_reaches_reader_and_persistent_headless_transport(self):
        import server,google_maps_reader as reader
        from unittest.mock import MagicMock,patch
        with tempfile.TemporaryDirectory() as folder:
            store=server.Store(folder);manager=server.Manager(store)
            try:
                result=manager._production_google_reader(Path(folder)/'evidence'/'job')
                self.assertEqual(result.profile_dir,Path(folder)/'google-maps-profile')
                pw=MagicMock();context=pw.chromium.launch_persistent_context.return_value
                page=context.new_page.return_value;page.url='https://www.google.com/maps/place/x/'
                page.goto.return_value=None
                page.is_closed.return_value=False
                page.locator.return_value.first.is_visible.return_value=True
                page.evaluate.return_value={'ready':True,'metrics':True}
                with patch('playwright.sync_api.sync_playwright') as factory:
                    factory.return_value.start.return_value=pw
                    transport=reader.PublicBrowserTransport(profile_dir=result.profile_dir)
                    transport._navigate('https://www.google.com/maps/place/x/')
                    transport.close()
                args=pw.chromium.launch_persistent_context.call_args
                self.assertEqual(args.args,(str(result.profile_dir),))
                self.assertTrue(args.kwargs['headless']);self.assertEqual(args.kwargs['channel'],'chrome')
                pw.chromium.launch.assert_not_called();context.close.assert_called_once()
                # Reader hands the profile to its transport, without network.
                stop=threading.Event();stop.set()
                with patch.object(reader,'PublicBrowserTransport') as factory:
                    result.run(dict(city='Москва',limit=1),lambda e:None,stop)
                    self.assertEqual(factory.call_args.kwargs['profile_dir'],result.profile_dir)
            finally:manager.close();store.close()
    def test_google_resume_requires_verified_auth_without_mutating_job(self):
        import server,google_maps_reader
        from unittest.mock import MagicMock
        with tempfile.TemporaryDirectory() as folder:
            store=server.Store(folder);reader=MagicMock()
            reader.run.return_value=dict(status='completed',summary={})
            manager=server.Manager(store,google_reader_factory=lambda p:reader)
            settings=dict(city='Москва',limit=2,ranges_mode=True,until_target=True,finish_target=True)
            stop=threading.Event();stop.set()
            result=google_maps_reader.Reader(fetch=lambda u:'').run(settings,lambda e:None,stop)
            job=store.create(dict(kind='google_maps',settings=settings))
            store.update(job['id'],result)
            try:
                before=store.get(job['id'])
                with self.assertRaises(server.Conflict):manager.resume(job['id'])
                self.assertEqual(store.get(job['id']),before);reader.run.assert_not_called()
                class Browser:
                    def signed_in(self):return True
                    def close(self):pass
                manager.google_maps_auth._browser_factory=lambda p:Browser()
                manager.google_maps_auth._profile_busy=lambda p:False
                manager.google_maps_auth.start()
                eventually(lambda:manager.google_maps_auth.status()['connected'])
                manager.google_maps_auth._thread.join(2)
                manager.resume(job['id']);manager.join()
                self.assertEqual(len(store.jobs()),1);reader.run.assert_called_once()
            finally:manager.close();store.close()
    def test_login_start_refuses_running_stopping_search_cancel_never_stops_search(self):
        import server
        from google_maps_auth import GoogleMapsAuthBusy
        with tempfile.TemporaryDirectory() as folder:
            store=server.Store(folder);manager=server.Manager(store)
            calls=[];manager.google_maps_auth._browser_factory=lambda p:calls.append(p)
            job=store.create(dict(kind='google_maps',settings=dict(city='Москва')))
            manager.cancel_event=threading.Event()
            try:
                for phase in ('running','stopping'):
                    store.update(job['id'],dict(status=phase))
                    with self.assertRaises(GoogleMapsAuthBusy):manager.google_maps_auth.start()
                    manager.google_maps_auth.cancel()
                    self.assertEqual(store.get(job['id'])['status'],phase)
                    self.assertFalse(manager.cancel_event.is_set())
                self.assertEqual(calls,[])
            finally:manager.close();store.close()
    def test_server_socket_closes_even_if_auth_cleanup_reports_failure(self):
        import server
        from unittest.mock import MagicMock
        http=server.LocalServer(('127.0.0.1',0),server.Handler)
        http.manager=MagicMock()
        http.manager.google_maps_auth.close.side_effect=RuntimeError('cleanup failed')
        try:
            with self.assertRaises(RuntimeError):http.server_close()
            self.assertEqual(http.socket.fileno(),-1)
        finally:server.ThreadingHTTPServer.server_close(http)


if __name__=='__main__':unittest.main()
