"""Explicit, short-lived desktop OAuth. No listener/network activity on init or GET.

The parent HTTP server must CSRF-protect start(). OAuth URLs are returned only by
that explicit call, never status(), files, or logs. No application-wide logging
settings are changed. Injected flow/verifier/sealer are for isolated tests.
"""
import base64
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import secrets
from urllib.parse import parse_qs, urlencode, urlsplit
from pathlib import Path
import threading
import time

HOME = Path('C:/Users/coolf/AppData/Local/hermes')
_MESSAGES = {
    'client_missing': 'Добавьте исходный google_client_secret.json в профиль Hermes.',
    'disconnected': 'Нужен вход в Google для экспорта.',
    'waiting': 'Завершите вход в Google в открытой вкладке.',
    'verifying': 'Проверяем доступ к Google Таблицам.',
    'connected': 'Google подключён. Доступ к таблице проверен.',
    'failed': 'Вход не завершён. Попробуйте снова; прежний доступ сохранён.',
}


class GoogleAuthService:
    def __init__(self, home=HOME, *, clock=time.monotonic, flow_factory=None,
                 verifier=None, timeout=300, sealer=None):
        self.home = Path(home)
        self.clock = clock
        self.flow_factory = flow_factory
        self.verifier = verifier
        self.timeout = timeout
        self.sealer = sealer
        self._lock = threading.RLock()
        self._phase = 'disconnected'
        self._session = None
        self._thread = None
        self._closed = False
        self._verified_digest = None

    def _status(self):
        return {'phase': self._phase, 'message': _MESSAGES[self._phase],
                'connected': self._phase == 'connected'}

    def _expire(self):
        session = self._session
        if session and self._phase == 'waiting' and self.clock() >= session['deadline']:
            session['stop'].set()
            session['server'].server_close()
            self._session = None
            self._phase = 'failed'

    def status(self):
        with self._lock:
            self._expire()
            if self._phase == 'connected':
                try:
                    raw = (self.home / 'google_token.json').read_bytes()
                    if hashlib.sha256(raw).digest() != self._verified_digest:
                        self._phase = 'disconnected'
                except OSError:
                    self._phase = 'disconnected'
            if not (self.home / 'google_client_secret.json').is_file():
                self._phase = 'client_missing'
            return self._status()

    def start(self):
        with self._lock:
            self._expire()
            if self._closed:
                self._phase = 'failed'
                return self._status()
            if self._session and self._phase in ('waiting', 'verifying'):
                result = self._status()
                if self._phase == 'waiting':
                    result['authorization_url'] = self._session['url']
                return result
            client = self.home / 'google_client_secret.json'
            if not client.is_file():
                self._phase = 'client_missing'
                return self._status()
            server = None
            try:
                config = json.loads(client.read_text(encoding='utf-8'))
                installed = config['installed']
                if installed.get('auth_uri') not in AUTH_URIS or installed.get('token_uri') != TOKEN_URI:
                    raise ValueError('Unsupported endpoint')
                if not installed.get('client_id') or not installed.get('client_secret'):
                    raise ValueError('Incomplete client')
                token = self.home / 'google_token.json'
                old_raw = token.read_bytes() if token.exists() else None
                old = json.loads(old_raw) if old_raw else {}
                if old and old.get('client_id') != installed['client_id']:
                    raise ValueError('Original client required')
                scopes = old.get('scopes') or old.get('scope')
                if isinstance(scopes, str):
                    scopes = scopes.split()
                if old and not scopes:
                    raise ValueError('Original scopes missing')
                scopes = scopes or ['https://www.googleapis.com/auth/spreadsheets']
                if not isinstance(scopes, list) or not all(isinstance(s, str) and s for s in scopes):
                    raise ValueError('Invalid scopes')
                state = secrets.token_urlsafe(32)
                verifier = secrets.token_urlsafe(64)
                callback_path = '/oauth/callback/' + secrets.token_urlsafe(24)
                server = _LoopbackServer(('127.0.0.1', 0), _Callback)
                server.timeout = 0.2
                redirect = 'http://127.0.0.1:' + str(server.server_port) + callback_path
                factory = self.flow_factory or _GoogleFlow
                flow = factory(config, scopes=list(scopes), code_verifier=verifier)
                flow.redirect_uri = redirect
                url, returned_state = flow.authorization_url(state=state, access_type='offline', prompt='consent')
                parsed = urlsplit(url)
                query = parse_qs(parsed.query)
                if (parsed.scheme != 'https' or parsed.netloc != 'accounts.google.com'
                        or returned_state != state or query.get('state') != [state]
                        or query.get('redirect_uri') != [redirect]
                        or query.get('code_challenge') != [_challenge(verifier)]
                        or query.get('code_challenge_method') != ['S256']):
                    raise ValueError('Invalid authorization URL')
                session = dict(server=server, stop=threading.Event(), flow=flow,
                    state=state, path=callback_path, url=url, scopes=list(scopes),
                    config=installed, old_raw=old_raw, deadline=self.clock() + self.timeout,
                    consumed=False)
                server.service = self
                server.session = session
                self._session = session
                self._phase = 'waiting'
                self._thread = threading.Thread(target=self._listen, args=(session,),
                                                name='google-oauth-loopback', daemon=True)
                self._thread.start()
                return dict(self._status(), authorization_url=url)
            except Exception:
                if server:
                    server.server_close()
                self._session = None
                self._phase = 'failed'
                return self._status()

    def _listen(self, session):
        try:
            while not session['stop'].is_set():
                with self._lock:
                    self._expire()
                    if self._session is not session or self._closed:
                        break
                session['server'].handle_request()
        except Exception:
            with self._lock:
                if self._session is session and not self._closed:
                    self._phase = 'failed'
        finally:
            session['server'].server_close()

    def _complete(self, session, code):
        """Network work outside the lock; commit rechecks identity and cancellation."""
        temporary = None
        try:
            flow = session['flow']
            flow.fetch_token(code=code, timeout=15)
            creds = flow.credentials
            scopes = session['scopes']
            granted = getattr(creds, 'granted_scopes', None) or getattr(creds, 'scopes', None)
            if not creds.refresh_token or not granted or set(granted) != set(scopes):
                raise ValueError('Persistent exact-scope authorization required')
            if (getattr(creds, 'client_id', None) != session['config']['client_id']
                    or getattr(creds, 'token_uri', None) != TOKEN_URI):
                raise ValueError('Credential identity mismatch')
            if not (self.verifier or _verify)(creds):
                raise ValueError('Read verification failed')
            new = json.loads(creds.to_json())
            new['type'] = 'authorized_user'
            new['scopes'] = list(scopes)
            with self._lock:
                if (self._closed or self._session is not session or session['stop'].is_set()
                        or self.clock() >= session['deadline']):
                    raise ValueError('Cancelled')
                target = self.home / 'google_token.json'
                current = target.read_bytes() if target.exists() else None
                if current != session['old_raw']:
                    raise ValueError('Shared token changed concurrently')
                if current is not None:
                    from google_reconnect import seal_backup
                    backup = self.home / ('google_token.backup.' + secrets.token_hex(12) + '.dpapi')
                    (self.sealer or seal_backup)(current, backup)
                import tempfile
                fd, temporary = tempfile.mkstemp(prefix='.google-token-', suffix='.tmp', dir=self.home)
                with os.fdopen(fd, 'w', encoding='utf-8') as output:
                    json.dump(new, output, ensure_ascii=False)
                    output.flush()
                    os.fsync(output.fileno())
                verified_digest = hashlib.sha256(Path(temporary).read_bytes()).digest()
                os.replace(temporary, target)
                temporary = None
                self._verified_digest = verified_digest
                self._phase = 'connected'
            return True
        except Exception:
            with self._lock:
                if self._session is session:
                    self._phase = 'failed'
            return False
        finally:
            if temporary:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass
            session['stop'].set()

    def close(self):
        with self._lock:
            self._closed = True
            if self._session:
                self._session['stop'].set()
                self._session['server'].server_close()
                self._session = None
            thread = self._thread
            if self._phase in ('waiting', 'verifying'):
                self._phase = 'failed'
        if thread and thread is not threading.current_thread():
            thread.join(timeout=3)


AUTH_URIS = frozenset(('https://accounts.google.com/o/oauth2/auth',
                       'https://accounts.google.com/o/oauth2/v2/auth'))
TOKEN_URI = 'https://oauth2.googleapis.com/token'


def _challenge(verifier):
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest()).rstrip(b'=').decode('ascii')


class _GoogleFlow:
    """Small pinned-endpoint desktop PKCE flow; no OAuth library debug logging.

    Never takes URLs from a callback. Client metadata is validated before this
    object is constructed, and token exchange uses a pinned constant.
    """
    def __init__(self, config, *, scopes, code_verifier):
        self.client = config['installed']
        self.scopes = scopes
        self.code_verifier = code_verifier
        self.redirect_uri = None

    def authorization_url(self, *, state, access_type, prompt):
        return self.client['auth_uri'] + '?' + urlencode({
            'client_id': self.client['client_id'], 'redirect_uri': self.redirect_uri,
            'response_type': 'code', 'scope': ' '.join(self.scopes), 'state': state,
            'access_type': access_type, 'prompt': prompt,
            'code_challenge': _challenge(self.code_verifier), 'code_challenge_method': 'S256'}), state


    def fetch_token(self, *, code, timeout):
        from datetime import datetime, timedelta, timezone
        from urllib.request import Request, HTTPSHandler, HTTPRedirectHandler, build_opener, ProxyHandler
        from google.oauth2.credentials import Credentials
        import ssl

        class NoRedirect(HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None

        body = urlencode({'client_id': self.client['client_id'],
            'client_secret': self.client['client_secret'], 'code': code,
            'code_verifier': self.code_verifier, 'redirect_uri': self.redirect_uri,
            'grant_type': 'authorization_code'}).encode('ascii')
        opener = build_opener(ProxyHandler({}), NoRedirect(), HTTPSHandler(context=ssl.create_default_context()))
        request = Request(TOKEN_URI, data=body, headers={'Content-Type': 'application/x-www-form-urlencoded'}, method='POST')
        with _dns_guard(), opener.open(request, timeout=timeout) as response:
            raw = response.read(65537)
        if len(raw) > 65536:
            raise ValueError('Oversized token response')
        token = json.loads(raw)
        granted = token.get('scope')
        if not isinstance(granted, str) or not granted.strip():
            raise ValueError('Granted scopes missing')
        if not token.get('access_token') or token.get('token_type', '').lower() != 'bearer':
            raise ValueError('Invalid token response')
        self.credentials = Credentials(token=token['access_token'],
            refresh_token=token.get('refresh_token'), token_uri=TOKEN_URI,
            client_id=self.client['client_id'], client_secret=self.client['client_secret'],
            scopes=granted.split(), granted_scopes=granted.split(),
            expiry=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(seconds=int(token.get('expires_in', 3600))))


def _dns_guard():
    import maps_reader
    return maps_reader.p.google_dns_guard()


def _verify(creds):
    from google_reconnect import verify
    with _dns_guard():
        return verify(creds)


class _LoopbackServer(HTTPServer):
    allow_reuse_address = False

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(2)
        return connection, address

    def handle_error(self, request, client_address):
        pass  # Base implementation prints tracebacks including callback contents.


class _Callback(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Never log request targets, codes, states, headers or exceptions.

    def do_GET(self):
        service, session = self.server.service, self.server.session
        try:
            parsed = urlsplit(self.path)
            query = parse_qs(parsed.query, keep_blank_values=True, max_num_fields=16)
            expected_host = '127.0.0.1:' + str(self.server.server_port)
            origin = self.headers.get('Origin')
            if (self.headers.get_all('Host') != [expected_host]
                    or origin not in (None, 'http://' + expected_host)
                    or self.headers.get('Sec-Fetch-Mode') not in (None, 'navigate')
                    or parsed.scheme or parsed.netloc or parsed.path != session['path']):
                self._reply(400, False)
                return
            states = query.get('state', [])
            if len(states) != 1 or not hmac.compare_digest(states[0].encode(), session['state'].encode()):
                self._reply(400, False)
                return
            with service._lock:
                service._expire()
                if (service._closed or service._session is not session or session['consumed']
                        or service._phase != 'waiting'):
                    self._reply(410, False)
                    return
                session['consumed'] = True
                codes = query.get('code', [])
                if 'error' in query or len(codes) != 1 or not codes[0] or len(codes[0]) > 4096:
                    service._phase = 'failed'
                    session['stop'].set()
                    self._reply(400, False)
                    return
                service._phase = 'verifying'
            success = service._complete(session, codes[0])
            self._reply(200 if success else 400, success)
        except Exception:
            # Fixed response only: never echo untrusted OAuth query or exception.
            try:
                self._reply(400, False)
            except OSError:
                pass

    def _reply(self, code, success):
        text = 'Google подключён. Можно закрыть вкладку.' if success else 'Вход не завершён. Вернитесь в парсер и попробуйте снова.'
        script = "history.replaceState(null, '', '/oauth/done');"
        if success:
            script += 'window.close();'
        script_hash = base64.b64encode(hashlib.sha256(script.encode('utf-8')).digest()).decode('ascii')
        body = ('<!doctype html><html lang="ru"><meta charset="utf-8"><title>Google</title>'
                '<p>' + text + '</p><script>' + script + '</script></html>').encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'sha256-" + script_hash + "'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Connection', 'close')
        self.end_headers()
        self.wfile.write(body)
