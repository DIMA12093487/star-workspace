"""Explicit, local-only Google Maps browser authentication (separate from Sheets)."""
from pathlib import Path
import os
import re
import threading
import time


from urllib.parse import urlsplit


class LoginBrowser:
    """Headless saved-session verification, on its owning worker only.

    Manual credential entry happens in ordinary Chrome, never Playwright.
    No snapshots, cookies, identity extraction or credential fields are read.
    """
    def __init__(self,profile_dir,*,headless=True):
        from playwright.sync_api import sync_playwright
        self.pw=None;self.context=None
        try:
            Path(profile_dir).mkdir(parents=True,exist_ok=True)
            self.pw=sync_playwright().start()
            self.context=self.pw.chromium.launch_persistent_context(
                str(profile_dir),channel='chrome',headless=headless,locale='ru-RU',
                accept_downloads=False,timeout=15000)
            self.context.set_default_timeout(2000)
            self.page=self.context.pages[0] if self.context.pages else self.context.new_page()
            self.page.goto('https://www.google.com/maps/?hl=ru',wait_until='domcontentloaded',timeout=15000)
        except Exception:
            self.close()
            raise

    def signed_in(self):
        if self.page.is_closed():raise RuntimeError('Окно входа закрыто')
        parsed=urlsplit(self.page.url)
        if (parsed.scheme!='https' or parsed.hostname not in ('www.google.com','maps.google.com')
                or not (parsed.path=='/maps' or parsed.path.startswith('/maps/')) or parsed.username or parsed.password
                or parsed.port not in (None,443)):return False
        from playwright.sync_api import TimeoutError as BrowserTimeout
        account=self.page.locator('a[href="https://accounts.google.com/SignOutOptions"], a[href^="https://accounts.google.com/SignOutOptions?"]').first
        try:
            account.wait_for(state='visible',timeout=15000)
        except BrowserTimeout:return False
        # Recheck the official page after the bounded readiness wait.
        parsed=urlsplit(self.page.url)
        if (parsed.scheme!='https' or parsed.hostname not in ('www.google.com','maps.google.com')
                or not (parsed.path=='/maps' or parsed.path.startswith('/maps/')) or parsed.username or parsed.password
                or parsed.port not in (None,443)):return False
        return account.is_visible()

    def source_access(self,url):
        """Inspect one public search and its own limitation notice, not identity."""
        response=self.page.goto(url,wait_until='domcontentloaded',timeout=15000)
        if response and response.status in (403,429):raise RuntimeError('Source blocked')
        if '/sorry/' in self.page.url or 'consent.google.' in self.page.url:raise RuntimeError('Manual action required')
        self.page.wait_for_selector('[role="feed"] a[href*="/maps/place/"]',timeout=15000)
        connected=self.signed_in()
        notice=self.page.locator('[role="main"] .S3H0Nb').filter(has_text='Это ограниченная версия Google Карт')
        limited=notice.count()>0
        text='';notice_url=''
        if limited:
            text=notice.first.inner_text(timeout=2000)
            button=notice.first.get_by_role('button',name=re.compile(r'^(Ещё|Узнайте больше об ограниченной версии)$'))
            if button.count():
                before=set(self.page.context.pages)
                try:
                    button.click(timeout=2000)
                    self.page.wait_for_timeout(500)
                    dialog=self.page.get_by_role('dialog').last
                    if dialog.count() and dialog.is_visible():text=dialog.inner_text(timeout=2000)
                    for popup in self.page.context.pages:
                        if popup in before:continue
                        try:popup.wait_for_load_state('domcontentloaded',timeout=5000)
                        except Exception:pass
                        target=urlsplit(popup.url)
                        if target.scheme=='https' and target.hostname=='support.google.com' and target.path.startswith('/maps/') and not target.username and not target.password:
                            notice_url=popup.url[:2000]
                except Exception:pass  # Help unavailable never erases an observed limit.
        return dict(signed_in=connected,limited=limited,sign_in_requested='Войдите в аккаунт' in text,notice=text,notice_url=notice_url)

    def close(self):
        try:
            if self.context:self.context.close()
        finally:
            if self.pw:self.pw.stop()
            self.context=None;self.pw=None


def NativeChrome(profile_dir):
    from google_maps_native import NativeChrome as Adapter
    return Adapter(profile_dir)


class ManualLoginBrowser:
    """Restore an existing session before opening normal Chrome for manual entry."""
    def __init__(self,profile_dir,*,verify_saved_first=True):
        self.profile_dir=profile_dir
        self.native=None
        self._saved_verified=False
        if verify_saved_first:
            verifier=None
            try:
                verifier=LoginBrowser(profile_dir)
                self._saved_verified=verifier.signed_in()
            except Exception:
                self._saved_verified=False
            finally:
                if verifier:verifier.close()
            if self._saved_verified:return
        self.native=NativeChrome(profile_dir)

    def signed_in(self):
        if self._saved_verified:return True
        if not self.native.signed_in() and not self.native.is_closed():return False
        self.close()  # WM_CLOSE + profile release, before opening the verifier.
        verifier=LoginBrowser(self.profile_dir)
        try:
            if not verifier.signed_in():raise RuntimeError('Saved session unconfirmed')
            return True
        finally:verifier.close()

    def close(self):
        if self.native:
            self.native.close()
            self.native=None


class GoogleMapsAuthBusy(RuntimeError):
    pass


class GoogleMapsAuthService:
    def __init__(self,data_dir,*,browser_factory=None,poll_seconds=.5,timeout_seconds=300,
                 coordination_lock=None,search_busy=None,profile_busy=None):
        self.profile_dir=Path(data_dir)/'google-maps-profile'
        self._browser_factory=browser_factory or ManualLoginBrowser
        self._lock=threading.RLock()
        self._coordination_lock=coordination_lock or threading.RLock()
        self._search_busy=search_busy or (lambda:False)
        if profile_busy is None and os.name=='nt':
            from google_maps_native_windows import WindowsNative
            profile_busy=WindowsNative().profile_busy
        self._profile_busy=profile_busy or (lambda profile:False)
        self._poll_seconds=poll_seconds
        self._timeout_seconds=min(300,max(.01,timeout_seconds))
        self._closed=False
        self._thread=None
        self._cancel=threading.Event()
        self._state=dict(phase='disconnected',connected=False,message='Google Карты не подключены',checked_at=None,health='unknown')

    def _set(self,phase,message):
        with self._lock:
            self._state=dict(phase=phase,connected=phase=='connected',message=message,
                             checked_at=time.time() if phase=='connected' else self._state.get('checked_at'),
                             health='verified' if phase=='connected' else 'unknown')

    def status(self):
        with self._lock:
            state=dict(self._state)
            if state['health']=='verified' and time.time()-state['checked_at']>300:state['health']='stale'
            return state

    def record_session_health(self,connected):
        """Called only by the search transport owning the coordinated profile."""
        if type(connected) is not bool:raise ValueError('Некорректная проверка сессии')
        with self._lock:
            if self._closed:return
            self._set('connected' if connected else 'disconnected',
                      'Google Карты подключены' if connected else 'Сохранённый вход не подтверждён. Повторите вход в Google Карты')
            self._state['checked_at']=time.time()
            self._state['health']='verified' if connected else 'unconfirmed'

    def check_source(self,url,*,visible=False):
        if type(visible) is not bool:raise ValueError('Некорректный режим проверки')
        parsed=urlsplit(url)
        if (parsed.scheme!='https' or parsed.hostname not in ('www.google.com','maps.google.com')
                or parsed.username or parsed.password or parsed.port not in (None,443)
                or not parsed.path.startswith('/maps/search/') or len(url)>8000):
            raise ValueError('Нужен публичный поиск Google Карт')
        with self._coordination_lock:
            with self._lock:
                if self._closed or self._search_busy() or (self._thread and self._thread.is_alive()):
                    raise GoogleMapsAuthBusy('Сначала дождитесь завершения поиска или входа')
                if self._profile_busy(self.profile_dir):raise GoogleMapsAuthBusy('Профиль Google Карт занят')
                self._state['source_access']='checking'
            browser=None;connected=False;access='unavailable';notice='';notice_url='';requested=False
            try:
                factory=getattr(self,'_source_probe_factory',LoginBrowser)
                browser=factory(self.profile_dir,headless=False) if visible else factory(self.profile_dir)
                connected=browser.signed_in()
                if connected:
                    proof=browser.source_access(url)
                    if type(proof.get('signed_in')) is bool:connected=proof['signed_in']
                    access='limited' if proof.get('limited') is True else 'available' if connected else 'needs_login'
                    requested=proof.get('sign_in_requested') is True
                    raw=proof.get('notice','')
                    if isinstance(raw,str):notice=re.sub(r'[\w.+-]+@[\w.-]+','[скрыто]',raw)[:1200]
                    target=proof.get('notice_url','')
                    if isinstance(target,str) and re.match(r'^https://support\.google\.com/maps/',target):notice_url=target[:2000]
                else:access='needs_login'
            except Exception:access='unavailable'
            finally:
                try:
                    if browser:browser.close()
                except Exception:access='unavailable'
            with self._lock:
                self.record_session_health(connected)
                if not self._closed:self._state.update(source_access=access,source_checked_at=time.time(),source_notice=notice,source_notice_url=notice_url,source_sign_in_requested=requested,source_client='visible' if visible else 'headless')
                return self.status()

    def start(self):
        with self._coordination_lock,self._lock:
            if self._closed:raise GoogleMapsAuthBusy('Сервис входа закрыт')
            if self._search_busy():raise GoogleMapsAuthBusy('Сначала дождитесь завершения поиска')
            if self._thread and self._thread.is_alive():return self.status()
            self._cancel=threading.Event()
            self._set('starting','Открываем вход в Google Карты')
            self._thread=threading.Thread(target=self._run,name='google-maps-login')
            try:self._thread.start()
            except Exception:
                self._thread=None
                self._set('failed','Не удалось открыть окно входа в Google Карты')
                raise
            return self.status()

    def _run(self):
        browser=None;connected=False;failed=False
        deadline=time.monotonic()+self._timeout_seconds
        try:
            browser=self._browser_factory(self.profile_dir)
            with self._lock:
                if not self._cancel.is_set():self._set('waiting','Завершите вход в открытом окне Google Карт. После подтверждения окно закроется автоматически')
            while not self._cancel.is_set():
                if time.monotonic()>=deadline:failed=True;break
                if browser.signed_in():
                    if time.monotonic()>=deadline:failed=True
                    else:connected=True
                    break
                self._cancel.wait(min(self._poll_seconds,max(0,deadline-time.monotonic())))
        except Exception:failed=True
        finally:
            self._set('closing','Закрываем окно входа')
            try:
                if browser:browser.close()
            except Exception:failed=True
            with self._lock:
                if self._cancel.is_set():self._set('disconnected','Google Карты не подключены')
                elif failed:self._set('failed','Сохранённый вход не подтверждён или окно ещё закрывается. Повторите вход после закрытия окна.')
                elif connected:self._set('connected','Google Карты подключены')
                else:self._set('disconnected','Google Карты не подключены')

    def require_connected(self):
        with self._lock:
            if (self._closed or not self._state['connected'] or
                    (self._thread and self._thread.is_alive())):
                raise GoogleMapsAuthBusy('Сначала войдите в Google Карты и дождитесь закрытия окна входа')
            try:busy=self._profile_busy(self.profile_dir)
            except Exception:busy=True  # Ownership unavailable: never race a browser.
            if busy:
                raise GoogleMapsAuthBusy('Профиль Google Карт занят окном входа. Дождитесь его закрытия')
            return self.profile_dir

    def cancel(self):
        with self._lock:
            active=self._thread and self._thread.is_alive()
            if not active and self._state['connected'] and not self._closed:
                return self.status()
            self._cancel.set()
            self._set('closing' if active else 'disconnected',
                      'Закрываем окно входа' if active else 'Google Карты не подключены')
            return self.status()

    def close(self):
        with self._lock:self._closed=True
        self.cancel()
        if self._thread:self._thread.join(40)
        if self._thread and self._thread.is_alive():raise RuntimeError('Окно входа ещё закрывается')
