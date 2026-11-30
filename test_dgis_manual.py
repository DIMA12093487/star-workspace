"""Offline lifecycle tests: real worker threads, no browser or network."""
import tempfile
import threading
import time
import unittest
from pathlib import Path

from dgis_manual import ManualChallengeService, ManualChallengeBusy


class ManualTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.calls = []
        self.profile_taken = False
        self.search_taken = False

    def service(self, **kwargs):
        def native(profile):
            self.calls.append(('open', profile, threading.get_ident()))
            outer = self
            class Window:
                def close(self):
                    outer.calls.append(('close', profile, threading.get_ident()))
            return Window()
        defaults = dict(coordination_lock=threading.RLock(),
                        search_busy=lambda: self.search_taken,
                        profile_busy=lambda p: self.profile_taken,
                        native_factory=native, timeout_seconds=1)
        defaults.update(kwargs)
        service = ManualChallengeService(self.tmp.name, **defaults)
        self.addCleanup(service.close)
        return service

    def wait(self, predicate):
        end = time.monotonic() + 2
        while not predicate():
            if time.monotonic() > end:
                self.fail('worker did not reach expected state')
            time.sleep(.002)

    def transport(self, **kwargs):
        self.calls.append(('transport', kwargs))
        outer = self
        class Transport:
            def get(self, url):
                outer.calls.append(('get', url))
                return dict(status=200, url=url + '?immersive=on',
                            html='<a href="/moscow/rubrics/subrubrics/1">Rubric</a>')
            def close(self):
                outer.calls.append(('transport_close',))
        return Transport()

    def test_confirm_closes_before_single_visible_catalog_check_and_bound_grant(self):
        now = [1000.0]
        service = self.service(transport_factory=self.transport, clock=lambda: now[0])
        self.assertFalse(service.valid_grant('job', 'digest'))
        with self.assertRaises(ManualChallengeBusy):
            service.confirm()
        service.start('job', 'digest')
        self.wait(lambda: service.status()['phase'] == 'waiting')
        service.confirm()
        self.wait(lambda: not service.status()['busy'])
        self.assertEqual(service.status()['phase'], 'available')
        self.assertEqual(service.status()['checked_at'], 1000.0)
        self.assertEqual([c[0] for c in self.calls],
                         ['open', 'close', 'transport', 'get', 'transport_close'])
        args = self.calls[2][1]
        self.assertFalse(args['headless'])
        self.assertEqual(args['profile_dir'], service.profile_dir)
        self.assertEqual(self.calls[3][1], 'https://2gis.ru/moscow/rubrics')
        self.assertFalse(service.valid_grant('other', 'digest'))
        self.assertFalse(service.valid_grant('job', 'other'))
        self.assertTrue(service.valid_grant('job', 'digest'))
        # Wall checked_at is display-only: neither forward nor backward jumps
        # change the lifetime of a freshly verified proof.
        now[0] = 1301
        self.assertTrue(service.valid_grant('job', 'digest'))
        now[0] = 999
        self.assertTrue(service.valid_grant('job', 'digest'))
        now[0] = 1001
        self.assertTrue(service.consume_grant('job', 'digest'))
        self.assertFalse(service.consume_grant('job', 'digest'))

    def test_monotonic_expiry_cannot_be_prolonged_or_resurrected_by_wall_clock(self):
        wall = [1000.0]
        mono = [50.0]
        service = self.service(transport_factory=self.transport,
                               clock=lambda: wall[0], monotonic_clock=lambda: mono[0])
        service.start('job', 'digest')
        self.wait(lambda: service.status()['phase'] == 'waiting')
        service.confirm()
        service._thread.join(2)
        self.assertEqual(service.status()['checked_at'], 1000.0)
        for elapsed, expected in ((0, True), (299.999, True), (300, True),
                                  (300.001, False), (301, False)):
            mono[0] = 50.0 + elapsed
            for changed_wall in (999, 1301, 1001, -10000, 100000):
                wall[0] = changed_wall
                with self.subTest(elapsed=elapsed, wall=changed_wall):
                    self.assertEqual(service.valid_grant('job', 'digest'), expected)
        self.assertFalse(service.consume_grant('job', 'digest'))
        self.assertEqual(service.status()['checked_at'], 1000.0)

    def test_cancel_after_verification_publication_finishes_idle(self):
        published = threading.Event()
        release = threading.Event()
        service = self.service(transport_factory=self.transport)
        self.addCleanup(release.set)
        original = service._verify
        def verify():
            original()
            published.set()
            release.wait(2)
        service._verify = verify
        service.start('job', 'digest')
        self.wait(lambda: service.status()['phase'] == 'waiting')
        service.confirm()
        self.assertTrue(published.wait(1))
        self.assertEqual(service.status()['phase'], 'available')
        self.assertTrue(service.status()['busy'])
        self.assertFalse(service.valid_grant('job', 'digest'))
        service.cancel()
        self.assertTrue(service.status()['busy'])
        with self.assertRaises(ManualChallengeBusy):service.start('other', 'digest')
        release.set()
        service._thread.join(2)
        self.assertFalse(service.status()['busy'])
        self.assertEqual(service.status()['phase'], 'idle')
        self.assertFalse(service.consume_grant('job', 'digest'))

    def test_wait_retains_profile_until_cancel_without_verifying(self):
        service = self.service()
        service.start('job', 'digest')
        self.wait(lambda: service.status()['phase'] == 'waiting')
        for _ in range(3):
            self.assertTrue(service.status()['busy'])
        self.assertEqual([c[0] for c in self.calls], ['open'])
        self.assertEqual(self.calls[0][1], Path(self.tmp.name) / '2gis-public-profile')
        with self.assertRaises(ManualChallengeBusy):
            service.start('other', 'digest')
        service.cancel()
        self.wait(lambda: not service.status()['busy'])
        self.assertEqual(service.status()['phase'], 'idle')
        self.assertEqual([c[0] for c in self.calls], ['open', 'close'])
        self.assertEqual(self.calls[0][2], self.calls[1][2])

    def test_native_adapter_uses_fixed_url_and_inherited_ownership(self):
        import dgis_manual
        import google_maps_native
        class Backend:
            def __init__(self):
                self.alive = False
                self.args = None
            def profile_busy(self, profile): return self.alive
            def chrome_path(self): return 'chrome'
            def launch(self, args):
                self.args = args
                self.alive = True
                return 42
            def identity(self, pid): return 'created' if self.alive else None
            def roots(self, profile): return [(42, 'created')] if self.alive else []
            def windows(self, pid): return [43]
            def window_pid(self, hwnd): return 42
            def close_window(self, hwnd): self.alive = False
        backend = Backend()
        adapter = dgis_manual.NativeChrome(Path(self.tmp.name)/'profile', backend=backend)
        self.assertIsInstance(adapter, google_maps_native.NativeChrome)
        self.assertIs(type(adapter).close, google_maps_native.NativeChrome.close)
        self.assertEqual(backend.args[2:], ['--no-first-run', '--new-window',
                         '--force-renderer-accessibility', 'https://2gis.ru/moscow/rubrics'])
        self.assertEqual(google_maps_native.MAPS_URL, 'https://www.google.com/maps/?hl=ru')
        adapter.close()
        self.assertTrue(adapter.is_closed())

    def test_binding_requires_nonempty_opaque_strings_before_profile_use(self):
        service = self.service()
        for job, fingerprint in [(None, 'digest'), ('job', None), ('', 'digest'),
                                 ('job', ''), (1, 'digest'), ('job', {})]:
            with self.assertRaisesRegex(ValueError, '^Invalid 2GIS challenge binding$'):
                service.start(job, fingerprint)
        self.assertEqual(self.calls, [])

    def test_start_invalidates_prior_proof_and_cancel_revokes_it(self):
        service = self.service(transport_factory=self.transport)
        service.start('job', 'digest')
        self.wait(lambda: service.status()['phase'] == 'waiting')
        service.confirm()
        self.wait(lambda: not service.status()['busy'])
        self.assertTrue(service.valid_grant('job', 'digest'))
        self.profile_taken = True
        self.assertFalse(service.valid_grant('job', 'digest'))
        self.profile_taken = False
        service.start('job', 'new-digest')
        self.assertFalse(service.valid_grant('job', 'digest'))
        self.wait(lambda: service.status()['phase'] == 'waiting')
        service.cancel()
        self.wait(lambda: not service.status()['busy'])
        self.assertFalse(service.valid_grant('job', 'new-digest'))
        self.assertIsNone(service.status()['checked_at'])

    def test_timeout_closes_without_implicit_verification(self):
        service = self.service(timeout_seconds=.02)
        service.start('job', 'digest')
        self.wait(lambda: not service.status()['busy'])
        self.assertEqual(service.status()['phase'], 'failed')
        self.assertEqual([c[0] for c in self.calls], ['open', 'close'])
        self.assertFalse(service.valid_grant('job', 'digest'))

    def test_profile_busy_and_unknown_ownership_refuse_before_factory(self):
        self.profile_taken = True
        service = self.service()
        with self.assertRaises(ManualChallengeBusy):
            service.start('job', 'digest')
        self.assertEqual(self.calls, [])
        def unknown(profile):
            raise RuntimeError('private/profile?secret')
        service = self.service(profile_busy=unknown)
        with self.assertRaisesRegex(ManualChallengeBusy, '^2GIS manual challenge busy$'):
            service.start('job', 'digest')
        self.assertEqual(self.calls, [])

    def test_close_failure_latches_busy_and_never_verifies(self):
        def factory(profile):
            class Window:
                def close(self):
                    raise RuntimeError('private/path?secret')
            return Window()
        service = self.service(native_factory=factory, transport_factory=self.transport)
        service.start('job', 'digest')
        self.wait(lambda: service.status()['phase'] == 'waiting')
        service.confirm()
        self.wait(lambda: service.status()['phase'] == 'failed')
        self.assertTrue(service.status()['busy'])
        self.assertFalse(service.valid_grant('job', 'digest'))
        self.assertEqual(set(service.status()), {'phase', 'busy', 'job_id', 'fingerprint', 'checked_at'})
        self.assertNotIn('private', str(service.status()))
        with self.assertRaisesRegex(ManualChallengeBusy, '^2GIS manual challenge busy$'):
            service.start('job', 'digest')
        self.assertEqual(self.calls, [])
        service.close()
        self.assertEqual(service.status()['phase'], 'failed')
        self.assertTrue(service.status()['busy'])

    def test_confirmation_waits_for_close_release_and_status_stays_busy(self):
        entered = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        def native(profile):
            class Window:
                def close(self):
                    entered.set()
                    release.wait(1)
            return Window()
        service = self.service(native_factory=native, transport_factory=self.transport)
        service.start('job', 'digest')
        self.wait(lambda: service.status()['phase'] == 'waiting')
        service.confirm()
        self.assertTrue(entered.wait(1))
        self.assertTrue(service.status()['busy'])
        self.assertEqual(service.status()['phase'], 'closing')
        self.assertEqual(self.calls, [])
        with self.assertRaises(ManualChallengeBusy):
            service.confirm()
        release.set()
        self.wait(lambda: not service.status()['busy'])
        self.assertEqual(service.status()['phase'], 'available')

    def test_unreleased_profile_prevents_verification_after_native_close(self):
        service = self.service(transport_factory=self.transport)
        service.start('job', 'digest')
        self.wait(lambda: service.status()['phase'] == 'waiting')
        self.profile_taken = True
        service.confirm()
        self.wait(lambda: service.status()['phase'] == 'failed')
        self.assertTrue(service.status()['busy'])
        self.assertEqual([c[0] for c in self.calls], ['open', 'close'])

    def test_catalog_verification_rejects_blocks_unparseable_and_redirects(self):
        good = '<a href="/moscow/rubrics/subrubrics/1">Rubric</a>'
        cases = [(403, 'https://2gis.ru/moscow/rubrics', good, 'blocked'),
                 (429, 'https://2gis.ru/moscow/rubrics', good, 'blocked'),
                 (200, 'https://2gis.ru/moscow/rubrics', '<p>access denied</p>', 'blocked'),
                 (200, 'https://2gis.ru/moscow/rubrics', '<p>empty</p>', 'failed'),
                 (200, 'https://2gis.ru/moscow/search/test', good, 'failed'),
                 (200, 'https://2gis.ru/moscow/rubrics?secret=x', good, 'failed')]
        for status, url, html, expected in cases:
            with self.subTest(expected=expected, status=status, url=url):
                closed = threading.Event()
                class Transport:
                    def get(self, request): return dict(status=status, url=url, html=html)
                    def close(self): closed.set()
                service = self.service(transport_factory=lambda **kw: Transport())
                service.start('job', 'digest')
                self.wait(lambda: service.status()['phase'] == 'waiting')
                service.confirm()
                self.wait(lambda: not service.status()['busy'])
                self.assertEqual(service.status()['phase'], expected)
                self.assertFalse(service.valid_grant('job', 'digest'))
                self.assertTrue(closed.is_set())

    def test_transport_close_failure_cannot_issue_grant(self):
        original = self.transport
        def transport(**kwargs):
            result = original(**kwargs)
            def fail(): raise RuntimeError('private/path?secret')
            result.close = fail
            return result
        service = self.service(transport_factory=transport)
        service.start('job', 'digest')
        self.wait(lambda: service.status()['phase'] == 'waiting')
        service.confirm()
        self.wait(lambda: service.status()['phase'] == 'failed')
        self.assertTrue(service.status()['busy'])
        self.assertFalse(service.consume_grant('job', 'digest'))
        self.assertNotIn('private', str(service.status()))

    def test_close_joins_worker_and_refuses_further_start(self):
        service = self.service()
        service.start('job', 'digest')
        self.wait(lambda: service.status()['phase'] == 'waiting')
        service.close()
        self.assertFalse(service.status()['busy'])
        with self.assertRaises(ManualChallengeBusy): service.start('job', 'digest')
        self.assertEqual([c[0] for c in self.calls], ['open', 'close'])

    def test_worker_does_not_inherit_request_thread_daemon_flag(self):
        service = self.service()
        parent = threading.Thread(target=lambda: service.start('job', 'digest'), daemon=True)
        parent.start()
        parent.join(1)
        self.wait(lambda: service.status()['phase'] == 'waiting')
        self.assertFalse(service._thread.daemon)
        service.close()

    def test_worker_start_failure_has_fixed_error_and_no_orphan_thread(self):
        from unittest.mock import patch
        service = self.service()
        with patch('dgis_manual.threading.Thread.start', side_effect=RuntimeError('private/path?secret')):
            with self.assertRaisesRegex(ManualChallengeBusy, '^2GIS manual challenge busy$'):
                service.start('job', 'digest')
        self.assertEqual(service.status()['phase'], 'failed')
        self.assertFalse(service.status()['busy'])
        self.assertEqual(self.calls, [])
        service.close()

    def test_wait_budget_reserves_time_for_bounded_close_and_verification(self):
        service = self.service(timeout_seconds=1000)
        original = service._native_factory
        waits = []
        def native(profile):
            window = original(profile)
            service._wake.wait = lambda seconds: waits.append(seconds)
            return window
        service._native_factory = native
        service.start('job', 'digest')
        self.wait(lambda: not service.status()['busy'])
        self.assertEqual(len(waits), 1)
        self.assertLessEqual(waits[0], 270)
        self.assertEqual([c[0] for c in self.calls], ['open', 'close'])

    def test_search_callback_exception_is_fixed_busy_refusal(self):
        def unknown():
            raise RuntimeError('private/path?secret')
        service = self.service(search_busy=unknown)
        with self.assertRaisesRegex(ManualChallengeBusy, '^2GIS manual challenge busy$'):
            service.start('job', 'digest')
        self.assertEqual(self.calls, [])

    def test_status_is_passive_and_search_busy_refuses_before_profile(self):
        def profile(p):
            self.calls.append(('profile', p))
            return False
        service = self.service(profile_busy=profile)
        for _ in range(3):
            self.assertEqual(service.status()['phase'], 'idle')
        self.assertEqual(self.calls, [])
        self.search_taken = True
        with self.assertRaisesRegex(ManualChallengeBusy, '^2GIS manual challenge busy$'):
            service.start('job', 'digest')
        self.assertEqual(self.calls, [])


if __name__ == '__main__':
    unittest.main()
