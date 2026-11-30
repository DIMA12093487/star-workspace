"""Opt-in WhatsApp Web connection; status/QR reads are entirely passive.

Call start() ONLY from an owner-approved explicit action, never a page-load GET.
QR bytes are credentials: serve locally with no-store; never persist or log them.
The native Chrome window is minimized during authentication and closed on
completion; its dedicated profile retains session data locally. Connected means
an observed web-session UI, not verified phone identity. No messaging, chat reads,
cookies or private internals. Cancellation queues cleanup on the owning thread;
launch/navigation may take up to their bounded timeouts. Cleanup is restricted to
the exact spawned Chrome owner; normal browser close is attempted first.
Connected status is a cached observation, not a continuing health check.
"""
import base64
from contextlib import contextmanager
import os
import re
from pathlib import Path
import threading
import time

_PROFILE = 'C:/Users/coolf/AppData/Local/repustar-whatsapp-browser'
_QR_SELECTORS = ('[data-ref] canvas', '[data-testid="qrcode"] canvas')
_APP_SELECTORS = ('#app [data-testid="new-chat-button"]',
                  '#app [data-icon="new-chat-outline"]',
                  '#app button[aria-label="New chat"]',
                  '#app button[aria-label="Новый чат"]')


class ProfileInUse(RuntimeError):
    """Dedicated profile is already owned by another connector."""


@contextmanager
def _profile_guard(profile=None):
    # OS-released advisory lock: no stale PID files or touching Chrome's locks.
    directory = Path(profile or _PROFILE)
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / '.repustar-connector.lock').open('a+b') as handle:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b'0')
            handle.flush()
        handle.seek(0)
        if os.name == 'nt':
            import msvcrt
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                raise ProfileInUse() from None
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise ProfileInUse() from None
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)


def _playwright():
    # Deliberately lazy: importing this module/status never imports Playwright.
    from playwright.sync_api import sync_playwright
    return sync_playwright()


def _native_context(profile, stop):
    from account_whatsapp_native import native_context
    return native_context(profile, stop)


def _visible(locator):
    """A busy loading document is not an authentication failure.

    Retry only the browser's bounded observation timeout in the owning loop;
    closed pages, browser exits and all other failures remain errors.
    """
    from playwright.sync_api import TimeoutError as BrowserTimeoutError
    try:
        return locator.is_visible()
    except BrowserTimeoutError:
        return False


def _safe_failure(error, stage):
    """Fixed categories and own-source location only; never expose raw errors."""
    import traceback
    detail = str(error).lower()
    known = (
        ('installed chrome not found', 'chrome_missing'),
        ('native chrome startup failed', 'chrome_start_timeout'),
        ('native chrome ownership mismatch', 'chrome_owner_mismatch'),
        ('chrome process ownership unavailable', 'chrome_owner_unavailable'),
        ('native service window missing', 'chrome_window_missing'),
        ('native chrome owner exited', 'chrome_exited'),
        ('unexpected native context count', 'chrome_context_count'),
        ('native chrome profile still busy after cleanup', 'profile_cleanup_busy'),
        ('service window owner changed', 'chrome_window_owner_changed'),
        ('invalid local debugging port', 'invalid_debug_port'),
        ('err_name_not_resolved', 'network_dns'),
        ('err_connection_reset', 'network_reset'),
        ('err_connection_timed_out', 'network_timeout'),
        ('err_cert_', 'network_certificate'),
    )
    code = next((code for token, code in known if token in detail), None)
    if code is None:
        code = {'TimeoutError':'operation_timeout', 'AttributeError':'internal_attribute',
                'TypeError':'internal_type', 'ModuleNotFoundError':'dependency_missing',
                'PermissionError':'permission_denied'}.get(type(error).__name__, 'internal_error')
    location = ''
    for frame in traceback.extract_tb(error.__traceback__):
        name = Path(frame.filename).name
        if name in ('account_whatsapp.py', 'account_whatsapp_native.py', 'google_maps_native_windows.py'):
            location = ' · ' + name + ':' + str(frame.lineno)
    label = {'profile_lock':'Блокировка профиля', 'browser_start':'Запуск Chrome',
             'navigation':'Открытие WhatsApp Web', 'qr_read':'Получение QR-кода',
             'session_check':'Проверка веб-сессии'}.get(stage, 'Подключение')
    return 'Не удалось подключить WhatsApp Web. Этап: ' + label + '. Код: ' + code + location


class WhatsAppConnector:
    def __init__(self, *, playwright_factory=None, profile_guard=None,
                 timeout_seconds=480, poll_interval=1, profile=None):
        self._profile = str(profile) if profile is not None else _PROFILE
        self._factory = playwright_factory or _playwright
        self._use_native = playwright_factory is None
        self._guard = profile_guard or (lambda: _profile_guard(self._profile))
        self._timeout = timeout_seconds
        self._interval = poll_interval
        self._lock = threading.RLock()
        self._phase = 'disconnected'
        self._message = 'WhatsApp не подключён.'
        self._qr = None
        self._qr_revision = 0
        self._thread = None
        self._self_profile = {}
        self._avatar = None
        self._last_observed = None
        self._stop = threading.Event()

    def status(self):
        with self._lock:
            return dict(provider='whatsapp', phase=self._phase, message=self._message,
                        qr_revision=self._qr_revision,
                        avatar_kind='provider_photo' if self._avatar is not None else 'none',
                        last_verified=None,last_observed=self._last_observed,session_saved=self._last_observed is not None,
                        outbound_allowed=False, conversations_allowed=False,
                        identity_verified=False, session_detected=self._phase == 'connected',
                        profile_observed=self._self_profile.get('profile_observed') is True,
                        avatar_available=self._avatar is not None, **{
                            k: v for k, v in self._self_profile.items() if k != 'profile_observed'})

    def avatar(self):
        with self._lock:
            return self._avatar

    def qr_png(self):
        with self._lock:
            return self._qr

    def start(self):
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return self.status()
            self._stop = threading.Event()
            self._phase = 'starting'
            self._self_profile, self._avatar = {}, None
            self._message = 'Подготавливаем QR-код WhatsApp в этой карточке.'
            self._qr = None
            self._thread = threading.Thread(target=self._run, name='repustar-whatsapp',
                                            daemon=True)
            self._thread.start()
            return self.status()

    def cancel(self):
        with self._lock:
            self._stop.set()
            self._self_profile, self._avatar = {}, None
            self._phase = 'disconnected'
            self._message = ('Подключение остановлено. Локальная сессия сохранена; '
                             'выход из WhatsApp не выполнялся.')
            self._qr = None
            return self.status()

    def wait_closed(self, timeout=5):
        """Archive is permitted only after the owning browser thread exits."""
        thread=self._thread
        if thread is not None: thread.join(timeout)
        return thread is None or not thread.is_alive()

    def _publish(self, phase, message, qr=None):
        with self._lock:
            if not self._stop.is_set():
                if qr is not None and qr!=self._qr: self._qr_revision+=1
                self._phase, self._message, self._qr = phase, message, qr
                if phase=='connected': self._last_observed=time.time()

    @staticmethod
    def _read_qr(page):
        for selector in _QR_SELECTORS:
            canvas = page.locator(selector).first
            if _visible(canvas):
                try:
                    data = canvas.evaluate('(canvas) => canvas.toDataURL("image/png")',
                                           timeout=1500)
                    prefix = 'data:image/png;base64,'
                    if (isinstance(data, str) and data.startswith(prefix)
                            and len(data) < 2_000_000):
                        png = base64.b64decode(data[len(prefix):], validate=True)
                        if png.startswith(b'\x89PNG\r\n\x1a\n'):
                            return True, png
                except Exception:
                    # A QR canvas commonly detaches during refresh/login. Retry
                    # within the same bounded attempt; never retain the old QR.
                    pass
                return True, None
        return False, None

    def _read_self_profile(self, page):
        """Best-effort own Profile only; never inspect chats or expose image URLs.

        The explicit Profile button and an own-profile-labelled drawer are both
        required. Missing/changed UI is not a session failure. Every potentially
        waiting operation shares a five-second budget (no default waits).
        """
        deadline = time.monotonic() + 5
        def remaining():
            if self._stop.is_set() or time.monotonic() >= deadline:
                raise TimeoutError()
            return max(1, int((deadline - time.monotonic()) * 1000))
        try:
            button = page.locator(
                '#app button[aria-label="Profile"], #app button[aria-label="Профиль"], '
                '#app button[title="Profile"], #app button[title="Профиль"]').first
            remaining()
            button.wait_for(state='visible', timeout=remaining())
            button.evaluate('(e)=>e.click()', timeout=remaining())
            panel = page.locator(
                '#app [data-testid="profile-drawer"], '
                '#app [data-testid="drawer-left"], '
                '#app [role="region"][aria-label="Profile"], '
                '#app [role="region"][aria-label="Профиль"]').filter(
                    has=page.get_by_text(re.compile(r'^(Profile|Профиль)$'), exact=True)).first
            panel.wait_for(state='visible', timeout=remaining())
            from account_whatsapp_profile import collect
            modern = collect(panel, remaining)
            if modern is not None:
                return modern
            data = {}
            for key, labels, limit in (
                    ('name', ('Your name', 'Ваше имя'), 200),
                    ('phone', ('Phone number', 'Номер телефона'), 30)):
                for label in labels:
                    remaining()
                    field = panel.get_by_text(label, exact=True).first
                    if field.is_visible():
                        # Only the value immediately following the specific own
                        # field label, never the drawer/body text as a whole.
                        value = field.locator('xpath=following-sibling::*[1]').inner_text(
                            timeout=remaining()).strip()
                        if value and len(value) <= limit and not any(
                                ord(c) < 32 or ord(c) == 127 for c in value):
                            data[key] = value
                        break
            if not data:
                return {}, None
            png = None
            avatar = panel.locator(
                'img[alt="Profile photo"], img[alt="Фото профиля"], '
                'img[data-testid="profile-photo"], [data-testid="profile-photo"] img').first
            if avatar.is_visible():
                try:
                    image = avatar.screenshot(type='png', timeout=remaining(), animations='disabled')
                    if isinstance(image, bytes) and len(image) <= 2_000_000 and image.startswith(b'\x89PNG\r\n\x1a\n'):
                        png = image
                except Exception:
                    pass
            remaining()
            return dict(data, profile_observed=True), png
        except Exception:
            return {}, None

    @contextmanager
    def _open_context(self):
        if self._use_native:
            with _native_context(self._profile, self._stop) as context:
                yield context
        else:
            # Preserve the established injected factory contract for offline tests.
            with self._factory() as playwright:
                yield playwright.chromium.launch_persistent_context(
                    self._profile, channel='chrome', headless=True, timeout=30000)

    def _run(self):
        deadline = time.monotonic() + self._timeout
        stage = 'profile_lock'
        try:
            with self._guard():
                if self._stop.is_set():
                    return
                stage = 'browser_start'
                with self._open_context() as context:
                    try:
                        if self._stop.is_set():
                            return
                        page = context.pages[0] if context.pages else context.new_page()
                        page.set_default_timeout(1500)
                        stage = 'navigation'
                        page.goto('https://web.whatsapp.com/',
                                  wait_until='domcontentloaded', timeout=30000)
                        while not self._stop.is_set() and time.monotonic() < deadline:
                            stage = 'qr_read'
                            qr_visible, png = self._read_qr(page)
                            if png is not None:
                                self._publish('qr_ready',
                                    'Сканируйте QR-код своим WhatsApp: '
                                    'Настройки → Связанные устройства.', png)
                            else:
                                self._publish('starting',
                                    'Ожидаем QR-код или завершение входа в WhatsApp Web.')
                            stage = 'session_check'
                            if not qr_visible and any(_visible(page.locator(s).first)
                                                      for s in _APP_SELECTORS):
                                try:
                                    observed, avatar = self._read_self_profile(page)
                                except Exception:
                                    observed, avatar = {}, None
                                with self._lock:
                                    if not self._stop.is_set():
                                        self._self_profile, self._avatar = observed, avatar
                                        self._publish('connected',
                                            'Обнаружена веб-сессия WhatsApp. Личность и номер '
                                            'телефона не проверены. Отправка сообщений запрещена.')
                                return
                            self._stop.wait(min(self._interval,
                                                max(0, deadline - time.monotonic())))
                        self._publish('expired', 'Время подключения истекло. Запустите подключение заново.')
                    finally:
                        if not self._use_native:
                            context.close()
        except Exception as error:
            # Never expose raw diagnostics: URLs/tokens/profile data.
            detail = str(error).lower()
            conflict = isinstance(error, ProfileInUse) or any(token in detail for token in
                ('processsingleton', 'profile in use', 'user data directory is already in use',
                 'singletonlock', 'profile appears to be in use',
                 'opening in existing browser session'))
            message = ('Отдельный профиль WhatsApp уже занят. Закройте окно этого '
                       'профиля и повторите подключение.' if conflict else
                       _safe_failure(error, stage))
            self._publish('error', message)


_connector = WhatsAppConnector()


def status():
    return _connector.status()


def start():
    """Explicit owner-approved action: inline QR with minimized native Chrome."""
    return _connector.start()


def cancel():
    return _connector.cancel()


def qr_png():
    return _connector.qr_png()


def avatar():
    """Passive in-memory own-panel PNG, including for the legacy account slot."""
    return _connector.avatar()


def wait_closed(timeout=5):
    return _connector.wait_closed(timeout)
