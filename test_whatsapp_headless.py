"""TESTONLY offline native visibility/ownership lifecycle regressions."""
import os
import tempfile
import threading
import unittest
from contextlib import ExitStack, nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

from account_whatsapp_native import native_context


class Lifecycle:
    def __enter__(self):
        self.stack = ExitStack()
        self.folder = self.stack.enter_context(tempfile.TemporaryDirectory(dir=os.environ['TMPDIR']))
        self.native = Mock()
        self.native.profile_busy.return_value = False
        self.native.chrome_path.return_value = 'chrome.exe'
        self.native.roots.return_value = [(12345, 10)]
        self.native.windows.return_value = []
        self.proc = Mock(pid=12345)
        self.alive = True
        self.proc.poll.side_effect = lambda: None if self.alive else 0
        def terminate(): self.alive = False
        self.proc.terminate.side_effect = terminate
        self.session = Mock()
        def close(*args): self.alive = False
        self.session.send.side_effect = close
        self.context = object()
        browser = Mock(contexts=[self.context])
        browser.new_browser_cdp_session.return_value = self.session
        self.pw = Mock()
        self.pw.chromium.connect_over_cdp.return_value = browser
        def launch(*args, **kwargs):
            (Path(self.folder) / 'DevToolsActivePort').write_text('12345\nTESTONLY')
            return self.proc
        self.launch = self.stack.enter_context(patch('account_whatsapp_native.subprocess.Popen', side_effect=launch))
        self.stack.enter_context(patch('google_maps_native_windows.WindowsNative', return_value=self.native))
        self.stack.enter_context(patch('psutil.Process', return_value=Mock(create_time=lambda: 10)))
        self.stack.enter_context(patch('account_whatsapp_native._owned', side_effect=lambda *args: self.alive))
        self.stack.enter_context(patch('playwright.sync_api.sync_playwright', return_value=nullcontext(self.pw)))
        self.show = self.stack.enter_context(patch('win32gui.ShowWindow'))
        return self

    def __exit__(self, *args):
        return self.stack.__exit__(*args)


class HeadlessNative(unittest.TestCase):
    def test_headless_command_keeps_protections_without_requiring_hwnd(self):
        with Lifecycle() as h:
            with native_context(h.folder, threading.Event(), headless=True) as context:
                self.assertIs(context, h.context)
                self.assertTrue(h.alive)
            command = h.launch.call_args.args[0]
            self.assertEqual(command, ['chrome.exe', '--user-data-dir=' + str(Path(h.folder).resolve()),
                '--remote-debugging-address=127.0.0.1', '--remote-debugging-port=0',
                '--no-first-run', '--no-default-browser-check', '--headless=new', 'about:blank'])
            h.show.assert_not_called()
            self.assertFalse(h.alive)
            h.session.send.assert_called_once_with('Browser.close')
            h.pw.chromium.connect_over_cdp.assert_called_once_with('http://127.0.0.1:12345', timeout=15000)

    def test_headless_refuses_any_visible_owned_top_level_window(self):
        with Lifecycle() as h:
            with patch('win32gui.EnumWindows', side_effect=lambda visit, arg: visit(77, arg)), \
                    patch('win32gui.IsWindowVisible', return_value=True):
                h.native.window_pid.return_value = h.proc.pid
                with self.assertRaisesRegex(RuntimeError, 'Headless Chrome visible window'):
                    with native_context(h.folder, threading.Event(), headless=True):
                        self.fail('visible window must refuse')
            h.show.assert_not_called()
            self.assertFalse(h.alive)

    def test_headless_no_hwnd_cdp_failure_terminates_exact_owner(self):
        import subprocess
        with Lifecycle() as h:
            h.session.send.side_effect = RuntimeError('TESTONLY CDP close failed')
            h.proc.wait.side_effect = [subprocess.TimeoutExpired('TESTONLY', 10),
                                      subprocess.TimeoutExpired('TESTONLY', 8), None]
            with native_context(h.folder, threading.Event(), headless=True):
                pass
            h.proc.terminate.assert_called_once_with()
            h.native.close_window.assert_not_called()
            self.assertFalse(h.alive)

    def test_headless_lost_owner_never_terminates_replacement(self):
        with Lifecycle() as h:
            with native_context(h.folder, threading.Event(), headless=True):
                self.stack_owner = h.stack.enter_context(patch('account_whatsapp_native._owned', return_value=False))
            h.proc.terminate.assert_not_called()
            h.native.close_window.assert_not_called()
            h.session.send.assert_not_called()

    def test_both_modes_refuse_busy_before_launch(self):
        for kwargs in ({}, {'headless': False}, {'headless': True}):
            with Lifecycle() as h:
                h.native.profile_busy.return_value = True
                with self.assertRaisesRegex(RuntimeError, 'profile in use'):
                    with native_context(h.folder, threading.Event(), **kwargs):
                        self.fail('busy must refuse')
                h.launch.assert_not_called()

    def test_default_and_explicit_false_retain_exact_minimized_command(self):
        import win32con
        for kwargs in ({}, {'headless': False}):
            with Lifecycle() as h, patch('win32gui.IsIconic', return_value=False):
                h.native.windows.return_value = [77]
                h.native.window_pid.return_value = h.proc.pid
                with native_context(h.folder, threading.Event(), **kwargs):
                    pass
                self.assertEqual(h.launch.call_args.args[0], ['chrome.exe',
                    '--user-data-dir=' + str(Path(h.folder).resolve()),
                    '--remote-debugging-address=127.0.0.1', '--remote-debugging-port=0',
                    '--no-first-run', '--no-default-browser-check', '--start-minimized', 'about:blank'])
                h.show.assert_called_once_with(77, win32con.SW_SHOWMINNOACTIVE)
                self.assertEqual(h.launch.call_args.kwargs['startupinfo'].wShowWindow, win32con.SW_SHOWMINNOACTIVE)

    def test_headless_other_pid_visible_window_is_not_touched(self):
        with Lifecycle() as h, patch('win32gui.EnumWindows', side_effect=lambda visit, arg: visit(88, arg)), \
                patch('win32gui.IsWindowVisible', return_value=True):
            h.native.window_pid.return_value = 99999
            with native_context(h.folder, threading.Event(), headless=True):
                pass
            h.show.assert_not_called()
            h.native.close_window.assert_not_called()

    def test_headless_ownership_mismatch_fails_before_connect(self):
        with Lifecycle() as h:
            h.native.roots.return_value = [(99999, 11)]
            with self.assertRaisesRegex(RuntimeError, 'ownership mismatch'):
                with native_context(h.folder, threading.Event(), headless=True):
                    self.fail('wrong owner')
            h.pw.chromium.connect_over_cdp.assert_not_called()
            h.proc.terminate.assert_not_called()  # mocked wait succeeds, exact owner close only

    def test_headless_requires_strict_bool_before_discovery(self):
        for value in (None, 0, 1, '', 'true', [], {}):
            with self.subTest(value=value), patch('google_maps_native_windows.WindowsNative') as native:
                with self.assertRaisesRegex(ValueError, 'headless must be bool'):
                    with native_context('TESTONLY', threading.Event(), headless=value):
                        self.fail('invalid option yielded')
                native.assert_not_called()
