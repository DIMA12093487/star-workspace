"""Offline lifecycle regression; no real browser, credentials or network."""
from contextlib import nullcontext
from unittest.mock import patch, Mock
import unittest
import test_account_whatsapp as harness
import account_whatsapp as wa

class NativeDefault(unittest.TestCase):
    def test_default_uses_native_context_without_playwright_launcher(self):
        context=harness.FakeContext()
        with patch.object(wa,'_native_context',return_value=nullcontext(context),create=True) as native, patch.object(wa,'_playwright',side_effect=AssertionError('Native path must not launch automation browser')):
            connector=wa.WhatsAppConnector(profile='TESTONLY-NOT-REAL',profile_guard=lambda:nullcontext(),poll_interval=.005)
            self.addCleanup(connector.cancel)
            connector.start()
            harness.wait_phase(connector,'qr_ready')
            connector.cancel()
            self.assertTrue(connector.wait_closed(3))
            native.assert_called_once_with(connector._profile,connector._stop)
            self.assertFalse(connector.status()['outbound_allowed'])

    def test_busy_profile_refused_before_native_process_launch(self):
        import os,tempfile,threading
        from account_whatsapp_native import native_context
        with tempfile.TemporaryDirectory(dir=os.environ['TMPDIR']) as folder, patch('google_maps_native_windows.WindowsNative') as native, patch('account_whatsapp_native.subprocess.Popen') as launch:
            native.return_value.profile_busy.return_value=True
            with self.assertRaisesRegex(RuntimeError,'profile in use'):
                with native_context(folder,threading.Event()):
                    self.fail('Busy profile must not yield a context')
            launch.assert_not_called()

    def test_cleanup_identity_rejects_reused_pid_or_other_profile(self):
        from account_whatsapp_native import _owned
        proc=Mock(pid=12345);proc.poll.return_value=None
        owner=Mock();owner.create_time.return_value=10
        owner.cmdline.return_value=['chrome.exe','--user-data-dir=C:/TESTONLY/profile']
        with patch('psutil.Process',return_value=owner):
            self.assertTrue(_owned(proc,10,'C:/TESTONLY/profile'))
            self.assertFalse(_owned(proc,11,'C:/TESTONLY/profile'))
            self.assertFalse(_owned(proc,10,'C:/TESTONLY/other'))
        proc.poll.return_value=0
        self.assertFalse(_owned(proc,10,'C:/TESTONLY/profile'))
