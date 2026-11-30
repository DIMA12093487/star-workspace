"""Explicit auth-only VK Web connector. GET is passive; QR stays in memory.

Uses ordinary official VK UI and a dedicated native Chrome profile. Never reads
cookies, tokens, inbox/feed/body text, private stores or internal RPCs. A detected
web session is not API access or verified personal identity. No sending surface.
"""
import base64
from contextlib import contextmanager
import io
import json
from pathlib import Path
import re
import threading
import time
from urllib.parse import urlsplit

from account_cache import atomic_write, safe_path

_LOGIN = 'https://vk.ru/'
_ROOT_HOSTS = frozenset(('vk.ru', 'vk.com'))
_AUTH_HOSTS = frozenset(('id.vk.ru', 'id.vk.com'))
_QR_SELECTOR = 'svg[class*="QRCode__image"]'
_OWN_NAV = 'ul[class*="TopNavigationWrapper__inner--"] > li:last-child > a[accesskey][aria-expanded]:has(img)'
_OWN_NAME = 'span[class*="UserPlaceholder-module_header__"]:visible'


def _official(url, hosts, paths=None):
    try:
        u = urlsplit(url)
        return (u.scheme == 'https' and u.hostname in hosts and not u.username
                and not u.password and u.port in (None, 443)
                and (paths is None or u.path in paths))
    except (TypeError, ValueError):
        return False


def _valid_png(value):
    if not isinstance(value, bytes) or not 100 <= len(value) <= 2_000_000:
        return None
    try:
        from PIL import Image
        with Image.open(io.BytesIO(value)) as image:
            if image.format != 'PNG' or not all(64 <= n <= 1024 for n in image.size):
                return None
            image.verify()
        return value
    except Exception:
        return None


def _visible(locator):
    from playwright.sync_api import TimeoutError as BrowserTimeout
    try:
        return locator.is_visible()
    except BrowserTimeout:
        return False


class VKConnector:
    def __init__(self, profile, *, context_factory=None, timeout_seconds=240,
                 poll_interval=1, clock=time.monotonic):
        self._profile = Path(profile)
        self._context_factory = context_factory
        self._timeout = timeout_seconds
        self._interval = poll_interval
        self._clock = clock
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._show_request = None
        self._phase = 'disconnected'
        self._message = 'VK не подключён. Войдите через официальный QR-код.'
        self._qr = None
        self._qr_revision = 0
        self._expires_at = None
        self._self = {}
        self._observed = None
        self._saved = False
        # Nonsensitive receipt only. Never inspect Chrome credentials/storage.
        receipt = safe_path(self._profile / 'vk-session-observed.json')
        try:
            if receipt.stat().st_size <= 256:
                data = json.loads(receipt.read_text(encoding='utf-8'))
                observed = data.get('observed_at') if isinstance(data, dict) else None
                if type(observed) in (int, float) and 0 < observed < 10**12:
                    self._observed = observed
                    self._saved = True
        except (FileNotFoundError, ValueError, OSError):
            pass

    def status(self):
        with self._lock:
            return dict(provider='vk', phase=self._phase, message=self._message,
                        identity_verified=False, profile_observed=self._phase == 'connected',
                        session_detected=self._phase == 'connected',
                        session_saved=self._saved, configured=self._saved,
                        last_observed=self._observed, last_verified=None,
                        qr_revision=self._qr_revision, expires_at=self._expires_at,
                        outbound_allowed=False, conversations_allowed=False,
                        avatar_kind='none', avatar_available=False, **self._self)

    def qr_png(self):
        with self._lock:
            return self._qr if self._phase == 'qr_ready' else None

    def avatar(self):
        return None

    def start(self):
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return self.status()
            self._stop = threading.Event()
            self._drop_show_request()
            self._qr, self._self = None, {}
            self._phase = 'starting'
            self._message = 'Открываем официальный вход VK в служебном Chrome.'
            self._expires_at = time.time() + self._timeout
            self._thread = threading.Thread(target=self._run, name='repustar-vk-auth', daemon=False)
            self._thread.start()
            return self.status()

    def cancel(self):
        with self._lock:
            self._stop.set()
            self._drop_show_request()
            self._phase = 'disconnected'
            self._qr, self._self = None, {}
            self._expires_at = None
            self._message = 'Подключение остановлено. Сохранённая сессия не удалена; выход из VK не выполнялся.'
            return self.status()

    def wait_closed(self, timeout=5):
        thread = self._thread
        if thread is not None:
            thread.join(timeout)
        return thread is None or not thread.is_alive()

    def _publish(self, phase, message, qr=None):
        with self._lock:
            if self._stop.is_set():
                return
            if qr is not None and qr != self._qr:
                self._qr_revision += 1
            self._phase, self._message, self._qr = phase, message, qr
            if phase not in ('starting', 'checking', 'qr_ready'):
                self._expires_at = None

    def _drop_show_request(self):
        if self._show_request is not None:
            request, self._show_request = self._show_request, None
            request[0].set()

    def show_login(self):
        with self._lock:
            if (self._phase not in ('qr_ready','checking') or self._stop.is_set()
                    or not self._thread or not self._thread.is_alive() or self._show_request is not None):
                return 'unavailable'
            request = [threading.Event(), 'unavailable']
            self._show_request = request
        request[0].wait(3)
        with self._lock:
            if self._show_request is request:
                self._show_request = None
            return request[1]

    def _show_pending_login(self, pages):
        with self._lock:
            request = self._show_request
        if request is None:
            return
        try:
            approved = [p for p in dict.fromkeys(pages) if not p.is_closed()
                        and _official(p.url, _AUTH_HOSTS | _ROOT_HOSTS)]
            login = next((p for p in approved if _official(p.url, _AUTH_HOSTS)), None)
            if login is None and approved:login = approved[0]
            if login is not None and not self._stop.is_set():
                request[1] = self._restore_login_window(login, request)
        except Exception:
            pass  # Never return raw browser errors, URLs or challenge data.
        finally:
            with self._lock:
                if self._show_request is request:self._show_request = None
                request[0].set()

    def _restore_login_window(self, page, request):
        import win32gui, win32con
        from google_maps_native_windows import WindowsNative
        native = WindowsNative(); owners = native.roots(self._profile)
        if len(owners)!=1 or not _official(page.url, _AUTH_HOSTS | _ROOT_HOSTS):
            return 'unavailable'
        pid, _ = owners[0]
        windows = native.windows(pid)
        if len(windows)!=1:  # Do not guess which native window has the selected tab.
            return 'unavailable'
        hwnd = windows[0]
        with self._lock:
            if (self._show_request is not request or self._stop.is_set()
                    or native.window_pid(hwnd)!=pid or native.roots(self._profile)!=owners):
                return 'unavailable'
            if win32gui.IsIconic(hwnd):win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        page.bring_to_front()
        with self._lock:
            if (self._show_request is not request or self._stop.is_set()
                    or native.window_pid(hwnd)!=pid or native.roots(self._profile)!=owners
                    or not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd)):
                return 'unavailable'
            if win32gui.GetForegroundWindow()!=hwnd:
                try:win32gui.SetForegroundWindow(hwnd)
                except Exception:pass
            return 'focused' if win32gui.GetForegroundWindow()==hwnd else 'restored'

    @contextmanager
    def _context(self):
        if self._context_factory is not None:
            with self._context_factory(self._profile, self._stop) as context:
                yield context
        else:
            from account_whatsapp import _profile_guard
            from account_whatsapp_native import native_context
            profile = safe_path(self._profile)
            with _profile_guard(profile), native_context(profile, self._stop) as context:
                yield context

    @staticmethod
    def _qr_from_page(page):
        if not _official(page.url, _ROOT_HOSTS):
            return None
        # QR is inside the official cross-origin iframe observed on VK.ru.
        for frame in page.frames:
            if not _official(frame.url, _AUTH_HOSTS, ('/qr_auth',)):
                continue
            qr = frame.locator(_QR_SELECTOR).first
            if not _visible(qr):
                continue
            # Serialize only this QR SVG into a local canvas; no screenshot,
            # signed link, SVG markup or QR token leaves the browser protocol.
            value = qr.evaluate('''async svg => {
              const w=Number(svg.getAttribute('width'))||svg.getBoundingClientRect().width;
              const h=Number(svg.getAttribute('height'))||svg.getBoundingClientRect().height;
              if(w<64||h<64||w>1024||h>1024)return null;
              const c=document.createElement('canvas');c.width=Math.ceil(w);c.height=Math.ceil(h);
              const x=c.getContext('2d');x.fillStyle='white';x.fillRect(0,0,c.width,c.height);
              const url=URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(svg)],{type:'image/svg+xml'}));
              try {
                const image=new Image();image.src=url;
                await Promise.race([image.decode(),new Promise((_,r)=>setTimeout(()=>r(Error('qr-render-timeout')),1200))]);
                x.drawImage(image,0,0,c.width,c.height);return c.toDataURL('image/png');
              } finally {URL.revokeObjectURL(url);}
            }''', timeout=1800)
            prefix = 'data:image/png;base64,'
            if isinstance(value, str) and value.startswith(prefix) and len(value) < 2_700_000:
                try:
                    result = _valid_png(base64.b64decode(value[len(prefix):], validate=True))
                except (ValueError, TypeError):
                    result = None
                if result is not None:
                    return result
        return None

    @staticmethod
    def _own_session(page):
        if not _official(page.url, _ROOT_HOSTS):
            return None
        # Only the dedicated own-account navigation control; never body/feed.
        control = page.locator('#top_profile_link').first
        # Login forms and a usable auth QR contradict an authenticated UI.
        if _visible(page.locator('[class*="AuthQR__root"], #index_login').first):
            return None
        if not _visible(control):
            modern = page.locator(_OWN_NAV).first
            if not _visible(modern):
                return None
            # Current VK uses an avatar control and a separate self-profile link
            # to the same address. Only return a boolean; never export the URL.
            observed = modern.evaluate(r'''a => {
                const u = new URL(a.href);
                if (u.origin !== location.origin || u.username || u.password || u.search || u.hash
                    || !/^\/[a-z][\w.]{1,40}\/?$/i.test(u.pathname)
                    || !/^(true|false)$/.test(a.getAttribute('aria-expanded') || '')) return false;
                return Array.from(document.querySelectorAll('nav a,[role=navigation] a')).some(e =>
                    e !== a && e.href === a.href && !!e.getClientRects().length &&
                    /^(Моя страница|Мой профиль|Профиль)$/.test((e.getAttribute('aria-label') || e.textContent || '').trim()));
            }''', timeout=1000)
            return {} if observed is True else None
        result = {}
        name = page.locator('#top_profile_name').first
        if _visible(name):
            value = name.inner_text(timeout=1000).strip()
            if value and len(value) <= 200 and not any(ord(c) < 32 or ord(c) == 127 for c in value):
                result['name'] = value
        return result

    @staticmethod
    def _modern_profile_name(page):
        from playwright.sync_api import Error as BrowserError
        if not _official(page.url, _ROOT_HOSTS):return None
        try:
            control = page.locator(_OWN_NAV).first
            if not _visible(control):return None
            alt = (control.locator('img').first.get_attribute('alt', timeout=800) or '').strip()
            if not alt or len(alt)>100 or not any(c.isalpha() for c in alt):return None
            before = page.url
            if control.get_attribute('aria-expanded', timeout=800)=='false':
                control.click(timeout=3500)  # Opens only VK's own account menu, never changes slots.
            page.locator(_OWN_NAV+'[aria-expanded="true"]').first.wait_for(state='visible', timeout=1500)
            if page.url!=before or not _official(page.url, _ROOT_HOSTS):return None
            if control.get_attribute('aria-expanded', timeout=800)!='true':return None
            names=page.locator(_OWN_NAME)
            if not names.count():names.first.wait_for(state='visible', timeout=1800)
            matched=set()
            for value in names.all_inner_texts()[:12]:
                value=value.strip()
                if len(value)<=200 and value.casefold().startswith(alt.casefold()+' ') and not any(ord(c)<32 or ord(c)==127 for c in value):
                    matched.add(value)
            return matched.pop() if len(matched)==1 else None
        except BrowserError:
            return None  # The display name must not prevent a valid login.

    def _run(self):
        stage = 'browser'
        qr_shown = False
        qr_note = ' QR-код уже был показан.'
        deadline = self._clock() + self._timeout
        try:
            with self._context() as context:
                if self._stop.is_set():
                    return
                page = context.pages[0] if context.pages else context.new_page()
                page.set_default_timeout(1000)
                from playwright.sync_api import Error as BrowserError, TimeoutError as BrowserTimeout
                stage = 'navigation'
                page.goto(_LOGIN, wait_until='domcontentloaded', timeout=25000)
                found = None
                while not self._stop.is_set() and self._clock() < deadline:
                    stage = 'window'
                    main_open = not page.is_closed()
                    stage = 'redirect'
                    if main_open and not _official(page.url, _ROOT_HOSTS | _AUTH_HOSTS):
                        raise ValueError('Unapproved navigation')
                    pages = [p for p in (page, *context.pages) if not p.is_closed()
                             and _official(p.url, _ROOT_HOSTS | _AUTH_HOSTS)]
                    if not pages and not main_open:
                        stage = 'window'
                        raise RuntimeError('Login page closed')
                    self._show_pending_login(pages)
                    stage = 'session'
                    for candidate in dict.fromkeys(pages):
                        if not _official(candidate.url, _ROOT_HOSTS):
                            continue

                        try:
                            found = self._own_session(candidate)
                        except BrowserError:
                            if not candidate.is_closed() or candidate is page:
                                raise
                            continue  # A transient popup closed before it could be inspected.
                        if found is not None:
                            if not found.get('name'):
                                name=self._modern_profile_name(candidate)
                                if name:found['name']=name
                            break
                    if found is not None:
                        break

                    stage = 'qr'
                    try:
                        qr = self._qr_from_page(page) if main_open else None
                    except BrowserTimeout:
                        qr = None
                    if qr is not None:
                        self._publish('qr_ready', 'Отсканируйте официальный QR-код VK в приложении VK или VK Мессенджер и подтвердите вход на телефоне.', qr)
                        qr_shown = True
                    elif qr_shown:
                        self._publish('checking', 'QR-код уже был показан. Ожидаем завершения входа. Если VK просит дополнительное подтверждение, пройдите его в официальном окне VK.')
                    else:
                        self._publish('checking', 'Ожидаем официальный QR-код или подтверждение входа VK. Если сервис требует дополнительную проверку, автоматическое подключение остановится по таймауту.')
                    if self._stop.is_set():
                        return
                    # A blocking threading wait does not dispatch Playwright's
                    # popup/navigation events in the synchronous API. Pump it
                    # even when the original tab is on VK ID and has no QR.
                    stage = 'window'
                    live = next((p for p in pages if not p.is_closed()), None)
                    if live is not None:
                        try:
                            live.wait_for_timeout(max(1, min(1000, int(self._interval*1000))))
                        except BrowserError:
                            if not live.is_closed():
                                raise
                stage = 'cleanup'
            # Browser is fully closed before committing the successful receipt.
            with self._lock:
                if self._stop.is_set():
                    return
                if found is None:
                    text = ('VK не подтвердил вход до истечения времени. Код: login_not_confirmed.'+qr_note
                            if qr_shown else 'QR-код VK не появился до истечения времени. Код: qr_not_shown.')
                    self._publish('expired', text)
                    return
                observed = time.time()
                stage = 'storage'
                atomic_write(self._profile / 'vk-session-observed.json', json.dumps({'observed_at': observed}).encode())
                self._self, self._saved, self._observed = found, True, observed
                self._publish('connected', 'Сессия VK обнаружена и сохранена на этом компьютере. Чтение переписок и отправка сообщений отключены.')
        except Exception as error:
            # Fixed allowlisted metadata only, never raw exception/URL/QR.
            from account_whatsapp import ProfileInUse
            steps = {
                'browser': ('Не удалось запустить служебный Chrome.', 'browser_start_error'),
                'navigation': ('Не удалось открыть страницу входа VK.', 'login_page_error'),
                'window': ('Окно входа VK закрылось или стало недоступным.', 'login_window_closed'),
                'redirect': ('Переход после открытия VK не удалось подтвердить. Подключение остановлено.', 'unsupported_redirect'),
                'session': ('Не удалось проверить, завершился ли вход VK.', 'session_check_error'),
                'qr': ('Не удалось обработать QR-экран VK.', 'qr_view_error'),
                'cleanup': ('Не удалось завершить работу служебного окна VK. Подключение не отмечено как сохранённое.', 'browser_cleanup_error'),
                'storage': ('Вход обнаружен, но не удалось сохранить отметку о подключении.', 'profile_storage'),
            }
            text, code = steps[stage]
            if isinstance(error, ProfileInUse):
                text, code = 'Профиль VK уже используется.', 'profile_busy'
            elif isinstance(error, ImportError):
                code = 'dependency_missing'
            self._publish('error', text+' Код: '+code+'.'+(qr_note if qr_shown else ''))
