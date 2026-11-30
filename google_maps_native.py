"""Owned normal Chrome lifecycle; never controls credential entry."""
from pathlib import Path
import time

MAPS_URL='https://www.google.com/maps/?hl=ru'


class NativeChrome:
    def __init__(self,profile_dir,*,backend=None,close_timeout=10):
        if backend is None:
            from google_maps_native_windows import WindowsNative
            backend=WindowsNative()
        self.backend=backend
        self.profile=Path(profile_dir).resolve()
        self.close_timeout=min(10,max(0,close_timeout))
        self.pid=None;self.created=None
        if backend.profile_busy(self.profile):raise RuntimeError('Profile already in use')
        self.profile.mkdir(parents=True,exist_ok=True)
        args=[backend.chrome_path(),f'--user-data-dir={self.profile}',
              '--no-first-run','--new-window','--force-renderer-accessibility',MAPS_URL]
        self.pid=backend.launch(args)
        self.created=backend.identity(self.pid)
        # A launcher handed off to another process is NOT owned. Never rediscover
        # an arbitrary Chrome window or close it on this failed launch.
        if self.created is None or not self._owned():raise RuntimeError('Chrome owner unconfirmed')

    def _owned(self):
        identity=self.backend.identity(self.pid)
        if identity is None:return False
        if identity!=self.created:
            raise RuntimeError('Chrome ownership changed')
        if self.backend.roots(self.profile)!=[(self.pid,self.created)]:
            # WM_CLOSE may finish between the identity and process-list reads.
            # Only an absent PID is a normal exit; a live/reused PID still fails.
            if self.backend.identity(self.pid) is None:return False
            raise RuntimeError('Chrome ownership changed')
        return True

    def _windows(self):
        if not self._owned():return []
        windows=self.backend.windows(self.pid)
        for hwnd in windows:
            if self.backend.window_pid(hwnd)!=self.pid:raise RuntimeError('Window owner mismatch')
        return windows

    def signed_in(self):
        for hwnd in self._windows():
            positive=self.backend.probe(hwnd,self.pid)
            # Recheck after potentially slow native call, including PID reuse.
            if not self._owned() or self.backend.window_pid(hwnd)!=self.pid:
                raise RuntimeError('Window owner changed')
            if positive:return True
        return False

    def is_closed(self):
        return not self._owned()

    def close(self):
        deadline=time.monotonic()+self.close_timeout
        sent=set()
        while True:
            for hwnd in self._windows():
                if hwnd not in sent:
                    if not self._owned() or self.backend.window_pid(hwnd)!=self.pid:
                        raise RuntimeError('Window owner changed')
                    self.backend.close_window(hwnd);sent.add(hwnd)
            if not self._owned() and not self.backend.profile_busy(self.profile):return
            if time.monotonic()>=deadline:raise RuntimeError('Chrome profile not released')
            time.sleep(.1)
