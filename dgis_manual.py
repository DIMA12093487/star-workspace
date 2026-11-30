"""Explicit human-only 2GIS challenge coordination; status never opens a browser."""
from pathlib import Path
import threading
import time
from google_maps_native import NativeChrome as _OwnedNativeChrome

CATALOG_URL = 'https://2gis.ru/moscow/rubrics'


class NativeChrome(_OwnedNativeChrome):
    """Same owned Chrome flags/closure, fixed public 2GIS entry point only."""
    def __init__(self, profile_dir, *, backend=None, close_timeout=10):
        if backend is None:
            from google_maps_native_windows import WindowsNative
            backend = WindowsNative()
        self.backend = backend
        self.profile = Path(profile_dir).resolve()
        self.close_timeout = min(10, max(0, close_timeout))
        self.pid = None
        self.created = None
        if backend.profile_busy(self.profile):
            raise ManualChallengeBusy('2GIS manual challenge busy')
        self.profile.mkdir(parents=True, exist_ok=True)
        self.pid = backend.launch([backend.chrome_path(), f'--user-data-dir={self.profile}',
                                  '--no-first-run', '--new-window',
                                  '--force-renderer-accessibility', CATALOG_URL])
        self.created = backend.identity(self.pid)
        if self.created is None or not self._owned():
            raise RuntimeError('2GIS window ownership unconfirmed')


class ManualChallengeBusy(RuntimeError):
    """The dedicated profile cannot safely be acquired."""


class ManualChallengeService:
    """A single explicitly requested challenge, never a scheduler or auto-resume.

    The caller validates that job_id/fingerprint describe the exact saved job.
    Fingerprints are opaque nonempty strings; HTTP callers must not expose them.
    ``available`` proves only a parseable public catalogue, not search/company
    coverage. A grant is single-use and fresh for at most 300 seconds. Callers
    must hold the same Manager RLock while consuming it and reserving search.
    Status is a passive copy with no browser/profile callback or verification.
    Native and transport objects are created, used and closed on one worker.
    Close/release uncertainty latches busy permanently on this service instance.
    """
    def __init__(self, data_dir, *, coordination_lock, search_busy, profile_busy,
                 native_factory=None, transport_factory=None, timeout_seconds=300,
                 clock=time.time, monotonic_clock=time.monotonic):
        self.profile_dir = Path(data_dir) / '2gis-public-profile'
        self._coordination_lock = coordination_lock
        self._lock = threading.RLock()
        self._search_busy = search_busy
        self._profile_busy = profile_busy
        self._native_factory = native_factory or NativeChrome
        self._transport_factory = transport_factory
        self._clock = clock
        self._monotonic_clock = monotonic_clock
        self._issued_at = None
        self._consumed = True
        self._confirmed = False
        self._evidence_dir = Path(data_dir) / '2gis-manual-evidence'
        # Reserve 30s of the 300s lifecycle for owned close and a 15s check.
        self._timeout = min(270, max(.01, timeout_seconds))
        self._thread = None
        self._closed = False
        self._unsafe = False
        self._wake = threading.Event()
        self._cancel = threading.Event()
        self._state = dict(phase='idle', job_id=None, fingerprint=None, checked_at=None)

    def _profile_taken(self):
        try:
            return bool(self._profile_busy(self.profile_dir))
        except Exception:
            return True

    def _busy(self):
        return self._unsafe or bool(self._thread and self._thread.is_alive())

    def status(self):
        with self._lock:
            return dict(self._state, busy=self._busy())

    def start(self, job_id, fingerprint):
        if type(job_id) is not str or not job_id or type(fingerprint) is not str or not fingerprint:
            raise ValueError('Invalid 2GIS challenge binding')
        with self._coordination_lock, self._lock:
            try:
                search_taken = bool(self._search_busy())
            except Exception:
                search_taken = True
            if (self._closed or search_taken or self._busy() or self._profile_taken()):
                raise ManualChallengeBusy('2GIS manual challenge busy')
            self._consumed = True
            self._confirmed = False
            self._issued_at = None
            self._cancel = threading.Event()
            self._wake = threading.Event()
            self._state = dict(phase='opening', job_id=job_id, fingerprint=fingerprint, checked_at=None)
            self._thread = threading.Thread(target=self._run, name='2gis-manual-challenge', daemon=False)
            try:
                self._thread.start()
            except Exception:
                self._thread = None
                self._state['phase'] = 'failed'
                raise ManualChallengeBusy('2GIS manual challenge busy') from None
            return self.status()

    def _run(self):
        native = None
        phase = 'failed'
        try:
            native = self._native_factory(self.profile_dir)
            with self._lock:
                if not self._cancel.is_set():
                    self._state['phase'] = 'waiting'
            self._wake.wait(self._timeout)
            phase = 'idle' if self._cancel.is_set() else 'failed'
        except Exception:
            phase = 'failed'
        finally:
            with self._lock:
                self._state['phase'] = 'closing'
            try:
                if native is not None:
                    native.close()
            except Exception:
                self._unsafe = True
                phase = 'failed'
            if self._profile_taken():
                self._unsafe = True
                phase = 'failed'
            with self._lock:
                self._state['phase'] = phase
        if not self._unsafe and self._confirmed and not self._cancel.is_set():
            self._verify()

    def _verify(self):
        import dgis_reader as d
        from dgis_transport import PublicBrowserTransport, same_public_document
        transport = None
        phase = 'failed'
        with self._lock:
            self._state['phase'] = 'checking'
        try:
            factory = self._transport_factory or PublicBrowserTransport
            transport = factory(profile_dir=self.profile_dir, evidence_dir=self._evidence_dir,
                                cancel=self._cancel, headless=False, timeout_ms=15000,
                                pace_seconds=0, max_scroll_steps=1)
            result = transport.get(CATALOG_URL)
            if result.get('status') in (403, 429):
                phase = 'blocked'
            elif (result.get('status') == 200 and
                  same_public_document(CATALOG_URL, result.get('url'))):
                d.parse_catalog(result['html'], CATALOG_URL)
                phase = 'available'
        except d.m.p.Blocked:
            phase = 'blocked'
        except Exception:
            phase = 'failed'
        finally:
            try:
                if transport is not None:
                    transport.close()
            except Exception:
                self._unsafe = True
                phase = 'failed'
            if self._profile_taken():
                self._unsafe = True
                phase = 'failed'
            with self._lock:
                if self._cancel.is_set():
                    phase = 'idle' if not self._unsafe else 'failed'
                self._state.update(phase=phase, checked_at=self._clock())
                self._issued_at = self._monotonic_clock() if phase == 'available' else None
                self._consumed = phase != 'available'

    def confirm(self):
        with self._lock:
            if (self._closed or self._state['phase'] != 'waiting' or
                    self._cancel.is_set() or self._confirmed):
                raise ManualChallengeBusy('2GIS manual challenge busy')
            self._confirmed = True
            self._state['phase'] = 'closing'
            self._wake.set()
            return self.status()

    def valid_grant(self, job_id, fingerprint):
        with self._coordination_lock, self._lock:
            issued = self._issued_at
            return bool(not self._closed and not self._consumed and not self._busy() and
                        self._state['phase'] == 'available' and
                        self._state['job_id'] == job_id and self._state['fingerprint'] == fingerprint and
                        issued is not None and 0 <= self._monotonic_clock() - issued <= 300 and
                        not self._profile_taken())

    def consume_grant(self, job_id, fingerprint):
        with self._coordination_lock, self._lock:
            if not self.valid_grant(job_id, fingerprint):
                return False
            self._consumed = True
            return True

    def cancel(self):
        with self._lock:
            self._cancel.set()
            self._wake.set()
            self._consumed = True
            active = bool(self._thread and self._thread.is_alive())
            # Terminal phases are published only after owned resources close.
            # The thread can still be returning; keep busy but do not leave a
            # closing phase that no remaining cleanup will ever replace.
            closing = active and self._state['phase'] in ('opening', 'waiting', 'closing', 'checking')
            self._state['phase'] = 'closing' if closing else 'failed' if self._unsafe else 'idle'
            return self.status()

    def close(self):
        with self._lock:
            self._closed = True
        self.cancel()
        if self._thread:
            self._thread.join(40)
