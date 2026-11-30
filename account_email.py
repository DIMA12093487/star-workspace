"""Explicit, bounded IMAP/SMTP authentication only. Never selects a mailbox.

Passwords exist in the running attempt only unless remember=True explicitly
authorizes current-user DPAPI storage after successful authentication. Recheck
is explicit; passive status never decrypts credentials or contacts a server.
"""
import imaplib
import re
import smtplib
import ssl
import threading
import time

_FIELDS = {'email','password','imap_host','imap_port','smtp_host','smtp_port'}

def manual_presets():
    return {provider:dict(imap_host='imap.'+domain,smtp_host='smtp.'+domain,imap_port=993,smtp_port=465)
            for provider,domain in (('google','gmail.com'),('yandex','yandex.ru'),('mailru','mail.ru'))}


def validate_config(value):
    if not isinstance(value,dict) or set(value) not in (_FIELDS,_FIELDS|{'remember'}): raise ValueError('Invalid email configuration')
    if 'remember' in value and type(value['remember']) is not bool: raise ValueError('Invalid remember choice')
    result=dict(value)
    if not isinstance(result['email'],str) or len(result['email'])>254 or not re.fullmatch(r'[^\s@\x00-\x1f\x7f]+@[^\s@\x00-\x1f\x7f]+\.[^\s@\x00-\x1f\x7f]+',result['email']):
        raise ValueError('Invalid email')
    password=result['password']
    if not isinstance(password,str) or not 1<=len(password)<=4096 or '\x00' in password: raise ValueError('Invalid password')
    for key in ('imap_host','smtp_host'):
        host=result[key]
        if not isinstance(host,str) or len(host)>253 or not re.fullmatch(r'(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?',host) or '..' in host:
            raise ValueError('Invalid mail host')
    if type(result['imap_port']) is not int or result['imap_port']!=993: raise ValueError('IMAPS required')
    if type(result['smtp_port']) is not int or result['smtp_port'] not in (465,587): raise ValueError('TLS SMTP required')
    return result

class EmailConnector:
    def __init__(self, *, imap_factory=None, smtp_factory=None, smtp_ssl_factory=None, timeout=8, attempt_timeout=45, credential_store=None):
        self._credentials=credential_store
        from account_email_transport import PinnedIMAP, PinnedSMTP, PinnedSMTPSSL
        self._imap=imap_factory or PinnedIMAP
        self._smtp=smtp_factory or PinnedSMTP
        self._smtp_ssl=smtp_ssl_factory or PinnedSMTPSSL
        self._timeout=timeout
        self._attempt_timeout=attempt_timeout
        self._timer=None
        self._lock=threading.RLock()
        self._thread=None
        self._epoch=0
        self._state=self._snapshot('disconnected')

    @staticmethod
    def _snapshot(phase, **fields):
        messages={'disconnected':'Почта не подключена.', 'checking':'Проверка IMAP/SMTP авторизации без чтения писем.', 'connected':'IMAP/SMTP авторизация проверена. Чтение и отправка отключены.', 'error':'Не удалось проверить IMAP/SMTP. Проверьте настройки и пароль приложения.', 'expired':'Время проверки почты истекло. Повторите подключение.'}
        return dict(provider='email',phase=phase,message=messages[phase],outbound_allowed=False,conversations_allowed=False,identity_verified=phase=='connected',**fields)

    def status(self):
        with self._lock:
            saved=self._credentials is not None and self._credentials.exists()
            return dict(self._state,configured=saved,session_saved=saved,mailbox_read_available=False)

    def recheck(self):
        if self._credentials is None: raise ValueError('No protected connection saved')
        config=self._credentials.load()
        try: return self.start(config)
        finally: config.clear()

    def start(self, config):
        config=validate_config(config)
        if config.get('remember') and self._credentials is None: raise ValueError('Protected storage unavailable')
        with self._lock:
            if self._thread is not None and self._thread.is_alive(): return self.status()
            self._epoch+=1
            self._state=self._snapshot('checking')
            self._thread=threading.Thread(target=self._run,args=(config,self._epoch),daemon=True,name='repustar-email-auth')
            self._timer=threading.Timer(self._attempt_timeout,self._expire,args=(self._epoch,))
            self._timer.daemon=True
            self._timer.start()
            self._thread.start()
            return self.status()

    def _expire(self, epoch):
        with self._lock:
            if epoch==self._epoch and self._state['phase']=='checking':
                self._epoch+=1
                self._state=self._snapshot('expired')

    def _current(self, epoch):
        with self._lock: return epoch==self._epoch

    def _run(self, config, epoch):
        imap=smtp=None
        stage='imap_connect'
        try:
            tls=ssl.create_default_context()
            if not self._current(epoch): return
            imap=self._imap(config['imap_host'],config['imap_port'],ssl_context=tls,timeout=self._timeout)
            if not self._current(epoch): return
            stage='imap_auth'
            result=imap.login(config['email'],config['password'])
            if result[0]!='OK': raise ValueError('Authentication failed')
            with self._lock:
                if epoch!=self._epoch: return
            stage='smtp_connect'
            if config['smtp_port']==465:
                smtp=self._smtp_ssl(config['smtp_host'],465,context=tls,timeout=self._timeout)
            else:
                smtp=self._smtp(config['smtp_host'],587,timeout=self._timeout)
                if not self._current(epoch): return
                smtp.ehlo()
                stage='smtp_tls'
                smtp.starttls(context=tls)
            if not self._current(epoch): return
            smtp.ehlo()
            if not self._current(epoch): return
            stage='smtp_auth'
            smtp.login(config['email'],config['password'])
            with self._lock:
                if epoch==self._epoch:
                    stage='credential_store'
                    if config.get('remember'): self._credentials.save({k:v for k,v in config.items() if k!='remember'})
                    elif config.get('remember') is False and self._credentials is not None: self._credentials.forget()
                    self._state=self._snapshot('connected',email=config['email'],name=config['email'],last_verified=time.time(),last_observed=time.time())
        except Exception:
            with self._lock:
                if epoch==self._epoch: self._state=self._snapshot('error',error_stage=stage)
        finally:
            config.clear()
            if self._timer is not None: self._timer.cancel()
            for client, method in ((imap,'logout'),(smtp,'quit')):
                if client is not None:
                    try: getattr(client,method)()
                    except Exception:
                        try:
                            close=getattr(client,'shutdown',None) or getattr(client,'close',None)
                            if close: close()
                        except Exception: pass

    def cancel(self):
        with self._lock:
            self._epoch+=1
            if self._timer is not None: self._timer.cancel()
            self._state=self._snapshot('disconnected')
            return self.status()

    def qr_png(self): return None
    def avatar(self): return None
