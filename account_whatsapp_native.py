"""Bounded native Chrome: minimized QR auth, opt-in headless own-test sender.

Uses an isolated persistent profile, loopback-only ephemeral CDP and ordinary
Chrome protections. No stealth switches, credential extraction or chat reads.
The caller must hold its profile guard. Close only the verified launched owner.
"""
from contextlib import contextmanager
from pathlib import Path
import subprocess
import time


def _owned(proc, created, profile):
    import psutil
    from google_maps_native_windows import _normalized, _profile_argument
    if proc.poll() is not None:
        return False
    try:
        owner=psutil.Process(proc.pid)
        return (owner.create_time()==created and
                _normalized(_profile_argument(owner.cmdline()) or '')==_normalized(profile))
    except psutil.NoSuchProcess:
        return False


@contextmanager
def native_context(profile, stop, *, headless=False):
    if type(headless) is not bool:
        raise ValueError('headless must be bool')
    import psutil
    import win32gui
    import win32con
    from playwright.sync_api import sync_playwright
    from account_cache import safe_path
    from google_maps_native_windows import WindowsNative
    native=WindowsNative()
    directory=safe_path(Path(profile).resolve())
    directory.mkdir(parents=True,exist_ok=True)
    if native.profile_busy(directory):
        raise RuntimeError('Dedicated Chrome profile in use')
    portfile=directory/'DevToolsActivePort'
    safe_path(portfile).unlink(missing_ok=True)
    if stop.is_set():
        raise RuntimeError('Auth cancelled')
    info=subprocess.STARTUPINFO()
    info.dwFlags|=subprocess.STARTF_USESHOWWINDOW
    info.wShowWindow=win32con.SW_SHOWMINNOACTIVE
    command=[native.chrome_path(),'--user-data-dir='+str(directory),
             '--remote-debugging-address=127.0.0.1','--remote-debugging-port=0',
             '--no-first-run','--no-default-browser-check',
             '--headless=new' if headless else '--start-minimized','about:blank']
    proc=subprocess.Popen(command,startupinfo=info,stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    created=psutil.Process(proc.pid).create_time()
    session=None
    try:
        until=time.monotonic()+20
        while not portfile.exists():
            if proc.poll() is not None or time.monotonic()>until:
                raise RuntimeError('Native Chrome startup failed')
            if stop.wait(.1):
                raise RuntimeError('Auth cancelled')
        if not _owned(proc,created,directory) or native.roots(directory)!=[(proc.pid,created)]:
            raise RuntimeError('Native Chrome ownership mismatch')
        port=int(portfile.read_text(encoding='utf-8').splitlines()[0])
        if not 1<=port<=65535:
            raise RuntimeError('Invalid local debugging port')
        with sync_playwright() as pw:
            try:
                browser=pw.chromium.connect_over_cdp('http://127.0.0.1:'+str(port),timeout=15000)
                session=browser.new_browser_cdp_session()
                if not _owned(proc,created,directory):
                    raise RuntimeError('Native Chrome owner exited')
                windows=native.windows(proc.pid)
                if headless:
                    visible=[]
                    def visit(hwnd, unused):
                        if win32gui.IsWindowVisible(hwnd) and native.window_pid(hwnd)==proc.pid:
                            visible.append(hwnd)
                    win32gui.EnumWindows(visit,None)
                    if visible:
                        raise RuntimeError('Headless Chrome visible window')
                else:
                    if not windows:
                        raise RuntimeError('Native service window missing')
                    for hwnd in windows:
                        if native.window_pid(hwnd)!=proc.pid:
                            raise RuntimeError('Service window owner changed')
                        if not win32gui.IsIconic(hwnd):
                            win32gui.ShowWindow(hwnd,win32con.SW_SHOWMINNOACTIVE)
                if stop.is_set():
                    raise RuntimeError('Auth cancelled')
                if len(browser.contexts)!=1:
                    raise RuntimeError('Unexpected native context count')
                yield browser.contexts[0]
            finally:
                if session is not None and _owned(proc,created,directory):
                    try:
                        session.send('Browser.close')
                    except Exception:
                        pass
                if proc.poll() is None:
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        pass
    finally:
        if _owned(proc,created,directory):
            for hwnd in native.windows(proc.pid):
                if native.window_pid(hwnd)==proc.pid:
                    native.close_window(hwnd)
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                if _owned(proc,created,directory):
                    proc.terminate()
                    proc.wait(timeout=5)
        # Children can release the profile a short moment after the owner exits.
        until=time.monotonic()+3
        while native.profile_busy(directory) and time.monotonic()<until:
            time.sleep(.1)
        if native.profile_busy(directory):
            raise RuntimeError('Native Chrome profile still busy after cleanup')
