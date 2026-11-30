import tempfile,threading,unittest,os
tempfile.tempdir=os.environ.get('TMPDIR',tempfile.gettempdir())
from pathlib import Path
from unittest.mock import MagicMock,patch
import google_maps_reader as g

class HeadedReaderTests(unittest.TestCase):
    def test_reader_passes_explicit_browser_visibility_without_changing_settings(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(g,'PublicBrowserTransport') as factory:
            result=g.Reader(profile_dir=folder,headless=False,local_known=lambda:None).run({'city':'Москва','limit':10},lambda e:None,threading.Event())
            factory.assert_called_once_with(None,profile_dir=Path(folder),headless=False)
            self.assertNotIn('headless',result['checkpoint']['settings'])
    def test_browser_visibility_is_strict_boolean(self):
        with self.assertRaises(ValueError):g.PublicBrowserTransport(headless='false')
        with self.assertRaises(ValueError):g.Reader(headless='false')
    def test_authenticated_transport_launches_visible_without_identity_masking(self):
        pw=MagicMock();page=pw.chromium.launch_persistent_context.return_value.new_page.return_value
        page.url='https://www.google.com/maps/search/TESTONLY/'
        page.locator.return_value.inner_text.return_value='TESTONLY'
        with tempfile.TemporaryDirectory() as folder,patch('playwright.sync_api.sync_playwright') as factory,patch('google_maps_auth.LoginBrowser.signed_in',return_value=True):
            factory.return_value.start.return_value=pw
            transport=g.PublicBrowserTransport(profile_dir=folder,headless=False)
            transport._navigate(page.url,search=True)
            transport.close()
        opts=pw.chromium.launch_persistent_context.call_args.kwargs
        self.assertIs(opts['headless'],False)
        self.assertNotIn('args',opts);self.assertNotIn('ignore_default_args',opts)
    def test_production_keeps_verified_visible_mode_across_service_restarts(self):
        from server import Manager,Store
        with tempfile.TemporaryDirectory() as folder:
            manager=Manager(Store(Path(folder)),dgis_profile_busy=lambda p:False)
            try:
                with patch.object(g,'Reader') as reader:
                    manager._production_google_reader(Path(folder)/'evidence'/'TESTONLY')
                    self.assertIs(reader.call_args.kwargs['headless'],False)
                    manager.google_maps_auth._state.update(source_access='available',source_client='visible')
                    manager._production_google_reader(Path(folder)/'evidence'/'TESTONLY')
                    self.assertIs(reader.call_args.kwargs['headless'],False)
            finally:manager.close();manager.google_maps_auth.close();manager.store.close()

    def test_dgis_live_compatibility_check_uses_visible_owned_transport(self):
        from server import Manager,Store
        with tempfile.TemporaryDirectory() as folder:
            manager=Manager(Store(Path(folder)),dgis_profile_busy=lambda p:False)
            try:
                with patch('dgis_transport.PublicBrowserTransport') as transport,patch('dgis_reader.Reader'):
                    manager._production_dgis_reader(Path(folder)/'evidence'/'TESTONLY')
                    self.assertIs(transport.call_args.kwargs['headless'],False)
                    self.assertEqual(transport.call_args.kwargs['profile_dir'],manager.dgis_profile_dir)
            finally:manager.close();manager.google_maps_auth.close();manager.store.close()

if __name__=='__main__':unittest.main()
