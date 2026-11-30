"""Compare normal visible/headless source readiness inside app ownership."""
import tempfile
import unittest
from unittest.mock import patch,MagicMock
from google_maps_auth import GoogleMapsAuthService,LoginBrowser,GoogleMapsAuthBusy
URL='https://www.google.com/maps/search/TESTONLY/'

class VisibleSourceTests(unittest.TestCase):
    def test_explicit_visible_check_keeps_same_profile_and_closes(self):
        with tempfile.TemporaryDirectory() as folder:
            calls=[];closed=[]
            class Browser:
                def __init__(self,profile,*,headless=True):calls.append((profile,headless))
                def signed_in(self):return True
                def source_access(self,url):return dict(signed_in=True,limited=False,notice='',notice_url='')
                def close(self):closed.append(True)
            service=GoogleMapsAuthService(folder,profile_busy=lambda _:False)
            with patch('google_maps_auth.LoginBrowser',Browser):
                result=service.check_source(URL,visible=True)
            self.assertEqual(calls,[(service.profile_dir,False)])
            self.assertEqual(result['source_access'],'available')
            self.assertEqual(result['source_client'],'visible')
            self.assertEqual(closed,[True]);service.close()

    def test_visible_flag_is_strict_and_busy_profile_is_never_opened(self):
        with tempfile.TemporaryDirectory() as folder:
            service=GoogleMapsAuthService(folder,profile_busy=lambda _:True)
            with self.assertRaises(ValueError):service.check_source(URL,visible='yes')
            with patch('google_maps_auth.LoginBrowser') as browser:
                with self.assertRaises(GoogleMapsAuthBusy):service.check_source(URL,visible=True)
                browser.assert_not_called()
            service.close()

    def test_existing_headless_check_keeps_single_argument_factory_compatibility(self):
        with tempfile.TemporaryDirectory() as folder:
            service=GoogleMapsAuthService(folder,profile_busy=lambda _:False)
            calls=[]
            class Browser:
                def signed_in(self):return True
                def source_access(self,url):return dict(signed_in=True,limited=True)
                def close(self):pass
            service._source_probe_factory=lambda profile:(calls.append(profile) or Browser())
            result=service.check_source(URL)
            self.assertEqual(calls,[service.profile_dir]);self.assertEqual(result['source_client'],'headless')
            service.close()

    def test_launch_changes_only_visibility_not_browser_identity_or_protection_flags(self):
        pw=MagicMock();ctx=pw.chromium.launch_persistent_context.return_value
        with tempfile.TemporaryDirectory() as folder,patch('playwright.sync_api.sync_playwright') as factory:
            factory.return_value.start.return_value=pw
            browser=LoginBrowser(folder,headless=False);browser.close()
        launch=pw.chromium.launch_persistent_context.call_args
        self.assertIs(launch.kwargs['headless'],False)
        self.assertNotIn('args',launch.kwargs);self.assertNotIn('ignore_default_args',launch.kwargs)
        self.assertEqual(launch.kwargs['channel'],'chrome')

if __name__=='__main__':unittest.main()
