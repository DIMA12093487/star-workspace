"""Provider-hosted identity-only login. No mailbox APIs, passwords or Sheets tokens.

Stores a local identity receipt, not an access/refresh token. A restored receipt
is stale/disconnected; only this process's verified sign-in is connected.
Neither state grants mailbox access.
"""
import json
import os
from pathlib import Path
import secrets
import threading
from urllib.parse import parse_qs, urlsplit
from google_auth_ui import (GoogleAuthService, HOME, AUTH_URIS, TOKEN_URI,
    _LoopbackServer, _Callback, _GoogleFlow, _challenge)

SCOPES = ['openid', 'email', 'profile']

def validate_config(value):
    if not isinstance(value,dict) or set(value)!={'provider'} or value['provider'] not in ('google','yandex','mailru'):
        raise ValueError('Choose an OAuth provider; passwords are not accepted')
    return dict(value)

def _identity(creds):
    from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self,*a,**kw): return None
    request=Request('https://openidconnect.googleapis.com/v1/userinfo',headers={'Authorization':'Bearer '+creds.token})
    with build_opener(ProxyHandler({}),NoRedirect()).open(request,timeout=15) as response:
        raw=response.read(65537)
    if len(raw)>65536: raise ValueError('Oversized identity response')
    return json.loads(raw)

class EmailOAuthConnector(GoogleAuthService):
    def __init__(self, slot, *, client_path=None, identity_verifier=None, **kwargs):
        super().__init__(home=slot, **kwargs)
        self.client_path=Path(client_path or HOME/'google_client_secret.json')
        self.identity_verifier=identity_verifier or _identity
        self._receipt=None
        self._verified_now=False
        try:
            receipt=json.loads((self.home/'identity.json').read_text(encoding='utf-8'))
            self._receipt=self._validate_identity(receipt)
            self._phase='disconnected'
        except (OSError,ValueError,TypeError,KeyError): pass

    @staticmethod
    def _validate_identity(value):
        if not isinstance(value,dict) or value.get('email_verified') is not True: raise ValueError('Unverified email')
        for key in ('sub','email'):
            if not isinstance(value.get(key),str) or not value[key] or len(value[key])>254 or any(ord(c)<32 for c in value[key]): raise ValueError('Invalid identity')
        if '@' not in value['email']: raise ValueError('Invalid email')
        return dict(sub=value['sub'],email=value['email'],email_verified=True,name=str(value.get('name') or value['email'])[:200])

    def _client(self):
        config=json.loads(self.client_path.read_text(encoding='utf-8'))
        c=config['installed']
        if c.get('auth_uri') not in AUTH_URIS or c.get('token_uri')!=TOKEN_URI or not c.get('client_id') or not c.get('client_secret'):
            raise ValueError('Desktop Google client required')
        return config

    def _status(self):
        try: self._client(); available=True
        except (OSError,ValueError,KeyError,TypeError): available=False
        messages={'disconnected':'Выберите сервис и войдите в официальном окне.', 'waiting':'Завершите вход в официальном окне Google.', 'verifying':'Проверяем личность аккаунта, без доступа к письмам.', 'connected':'Вход в аккаунт подтверждён. Чтение писем и отправка отключены.', 'failed':'Вход не завершён. Попробуйте снова.'}
        phase='error' if self._phase=='failed' else self._phase
        result=dict(provider='email',phase=phase,message=messages.get(self._phase,messages['failed']),identity_verified=phase=='connected',outbound_allowed=False,conversations_allowed=False,
            oauth_providers=[dict(id='google',name='Google / Gmail',available=available,reason='' if available else 'Нужен настроенный Google OAuth desktop client.'),dict(id='yandex',name='Яндекс Почта',available=False,reason='Нужно зарегистрированное OAuth-приложение Яндекса и callback URL.'),dict(id='mailru',name='Mail.ru',available=False,reason='Нужно зарегистрированное OAuth-приложение Mail.ru и callback URL.')])
        result.update(configured=bool(self._receipt),restored=bool(self._receipt) and not self._verified_now,stale=bool(self._receipt) and not self._verified_now,session_saved=False,mailbox_read_available=False)
        if self._receipt: result.update(email=self._receipt['email'],name=self._receipt['name'])
        return result

    def status(self):
        with self._lock:
            self._expire()
            return self._status()

    def start(self, value):
        value=validate_config(value)
        with self._lock:
            self._expire()
            if self._session and self._phase in ('waiting','verifying'):
                return dict(self._status(),**({'authorization_url':self._session['url']} if self._phase=='waiting' else {}))
            server=None
            try:
                if value['provider']!='google': raise ValueError('OAuth client not configured')
                config=self._client()
                state=secrets.token_urlsafe(32); verifier=secrets.token_urlsafe(64)
                path='/oauth/email/'+secrets.token_urlsafe(24)
                server=_LoopbackServer(('127.0.0.1',0),_Callback);server.timeout=.2
                redirect='http://127.0.0.1:'+str(server.server_port)+path
                flow=(self.flow_factory or _GoogleFlow)(config,scopes=list(SCOPES),code_verifier=verifier)
                flow.redirect_uri=redirect
                url,returned=flow.authorization_url(state=state,access_type='online',prompt='select_account')
                p=urlsplit(url);q=parse_qs(p.query)
                if p.scheme!='https' or p.netloc!='accounts.google.com' or p.path not in ('/o/oauth2/auth','/o/oauth2/v2/auth') or returned!=state or q.get('state')!=[state] or q.get('redirect_uri')!=[redirect] or q.get('code_challenge')!=[_challenge(verifier)] or q.get('code_challenge_method')!=['S256'] or set(q.get('scope',[''])[0].split())!=set(SCOPES): raise ValueError('Invalid authorization URL')
                session=dict(server=server,stop=threading.Event(),flow=flow,state=state,path=path,url=url,deadline=self.clock()+self.timeout,consumed=False)
                server.service=self;server.session=session
                self._closed=False;self._session=session;self._phase='waiting'
                self._thread=threading.Thread(target=self._listen,args=(session,),daemon=True,name='email-oauth-loopback');self._thread.start()
                return dict(self._status(),authorization_url=url)
            except Exception:
                if server: server.server_close()
                self._phase='failed'; return self._status()

    def _complete(self,session,code):
        try:
            flow=session['flow']; flow.fetch_token(code=code,timeout=15)
            creds=flow.credentials
            granted=getattr(creds,'granted_scopes',None) or getattr(creds,'scopes',None)
            aliases={'https://www.googleapis.com/auth/userinfo.email':'email','https://www.googleapis.com/auth/userinfo.profile':'profile'}
            if not granted or {aliases.get(s,s) for s in granted}!=set(SCOPES): raise ValueError('Identity-only scopes required')
            receipt=self._validate_identity(self.identity_verifier(creds))
            with self._lock:
                if self._closed or self._session is not session or session['stop'].is_set() or self.clock()>=session['deadline']: raise ValueError('Cancelled')
                self.home.mkdir(parents=True,exist_ok=True)
                temporary=self.home/('identity.'+secrets.token_hex(12)+'.tmp')
                try:
                    with temporary.open('x',encoding='utf-8') as out:
                        json.dump(receipt,out,ensure_ascii=False);out.flush();os.fsync(out.fileno())
                    os.replace(temporary,self.home/'identity.json')
                finally: temporary.unlink(missing_ok=True)
                self._receipt=receipt;self._phase='connected';self._verified_now=True
            return True
        except Exception:
            with self._lock:
                if self._session is session:self._phase='failed'
            return False
        finally: session['stop'].set()

    def cancel(self):
        self.close()
        with self._lock:
            self._phase='connected' if self._receipt and self._verified_now else 'disconnected'
            return self._status()

    def qr_png(self): return None
    def avatar(self): return None
