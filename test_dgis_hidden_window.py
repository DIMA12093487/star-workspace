"""Offline ownership/visibility contract; real Windows probe is separate."""
import os,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch,MagicMock
from test_dgis_transport import FakePage,FakePlaywright
import dgis_transport as d

tempfile.tempdir=os.environ.get('TMPDIR',tempfile.gettempdir())

class HiddenWindowTests(unittest.TestCase):
    def test_hidden_launch_prepares_before_browser_and_rehides_with_pinned_owner(self):
        with tempfile.TemporaryDirectory() as root,patch('google_maps_native_windows.WindowsNative') as native:
            pw=FakePlaywright(FakePage([])); n=native.return_value
            n.hide_owned_windows.return_value=(123,456)
            def start():
                n.prepare_hidden_collection.assert_called_once_with(Path(root).resolve())
                return pw
            pw.start=start
            t=d.PublicBrowserTransport(profile_dir=root,evidence_dir=Path(root)/'evidence',headless=False,hide_owned_window=True,playwright_factory=lambda:pw)
            t._open();t._check()
            opts=pw.launches[0][1]
            self.assertIs(opts['headless'],False)
            self.assertIn('--start-minimized',opts['args'])
            self.assertNotIn('ignore_default_args',opts)
            self.assertEqual(n.hide_owned_windows.call_args.args,(Path(root).resolve(),(123,456)))
            self.assertGreaterEqual(n.hide_owned_windows.call_count,2)
            t.close();self.assertTrue(pw.context.closed);self.assertTrue(pw.stopped)

    def test_production_worker_requests_hidden_dedicated_headed_chrome(self):
        from server import Manager,Store
        with tempfile.TemporaryDirectory() as root:
            store=Store(Path(root));manager=Manager(store,dgis_profile_busy=lambda p:False)
            try:
                manager._workers['TESTONLY']={'kind':'dgis','thread':threading.current_thread(),'event':threading.Event()}
                with patch('dgis_transport.PublicBrowserTransport') as factory,patch('dgis_reader.Reader'):
                    manager._production_dgis_reader(Path(root)/'evidence'/'TESTONLY')
                    opts=factory.call_args.kwargs
                    self.assertIs(opts.get('hide_owned_window'),True)
                    self.assertIs(opts['headless'],False)
                    self.assertEqual(opts['profile_dir'],Path(root)/'2gis-public-profile')
            finally:
                manager._workers.clear();manager.close();manager.google_maps_auth.close();store.close()

    def test_default_launch_remains_compatible_and_visible_when_headed(self):
        with tempfile.TemporaryDirectory() as root,patch('google_maps_native_windows.WindowsNative') as native:
            pw=FakePlaywright(FakePage([]))
            t=d.PublicBrowserTransport(profile_dir=root,evidence_dir=root,headless=False,playwright_factory=lambda:pw)
            t._open();t._check();t.close()
            native.assert_not_called();self.assertNotIn('args',pw.launches[0][1])

    def test_hidden_configuration_is_strict(self):
        for kw in ({'hide_owned_window':'false'}, {'hide_owned_window':True},
                   {'hide_owned_window':True,'headless':False,'channel':'chromium'}):
            with self.subTest(kw=kw),self.assertRaises(ValueError):
                d.PublicBrowserTransport(profile_dir='unused',evidence_dir='unused',**kw)

    def test_busy_or_unverifiable_profile_refuses_before_browser_launch(self):
        with tempfile.TemporaryDirectory() as root,patch('google_maps_native_windows.WindowsNative') as native:
            native.return_value.prepare_hidden_collection.side_effect=RuntimeError('profile busy')
            factory=MagicMock()
            t=d.PublicBrowserTransport(profile_dir=root,evidence_dir=root,headless=False,hide_owned_window=True,playwright_factory=factory)
            with self.assertRaisesRegex(RuntimeError,'profile busy'):t._open()
            factory.assert_not_called();t.close()

    def test_changed_owner_closes_context_and_playwright(self):
        with tempfile.TemporaryDirectory() as root,patch('google_maps_native_windows.WindowsNative') as native:
            pw=FakePlaywright(FakePage([]));n=native.return_value
            n.hide_owned_windows.return_value=(123,456)
            t=d.PublicBrowserTransport(profile_dir=root,evidence_dir=root,headless=False,hide_owned_window=True,playwright_factory=lambda:pw)
            t._open();n.hide_owned_windows.side_effect=RuntimeError('owner changed')
            with self.assertRaisesRegex(RuntimeError,'owner changed'):t._check()
            self.assertTrue(t._closed);self.assertTrue(pw.context.closed);self.assertTrue(pw.stopped)

if __name__=='__main__':unittest.main()
