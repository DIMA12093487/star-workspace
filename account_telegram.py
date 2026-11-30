"""Opt-in own-account QR connection; passive access never starts networking."""
import base64
import json
import math
import os
from pathlib import Path
import re
import subprocess
import threading
import time

_MESSAGES = {
 'disconnected': 'Telegram не подключён.',
 'starting': 'Подготовка подключения Telegram.',
 'qr_ready': 'Сканируйте QR в Telegram → Настройки → Устройства.',
 'password_required': 'Введите облачный пароль Telegram в локальной форме.',
 'checking': 'Проверка сохранённой авторизации Telegram.',
 'connected': 'Telegram подключён; проверьте username и ID. Отправка отключена.',
 'expired': 'Время подключения истекло. Запустите подключение заново.',
 'error': 'Не удалось подключить Telegram. Проверьте сеть и локальные зависимости.',
}
_INTERPRETER = Path('C:/Users/coolf/tguserbot/.venv144/Scripts/python.exe')
_WORKER = Path(__file__).resolve().with_name('account_telegram_worker.py')
_ACTIVE = {'starting', 'qr_ready', 'password_required', 'checking'}

class AccountTelegram:
    """Own one worker. Transport injection is only for offline tests."""
    def __init__(self, popen=None, clock=None, background=True, session_dir=None):
        self._session_dir = Path(session_dir) if session_dir is not None else None
        self._avatar = None
        self._lock = threading.RLock()
        self._popen = popen or subprocess.Popen
        self._clock = clock or time.time
        self._background = background
        self._proc = None
        self._deadline = 0
        self._two_factor = False
        self._png = None
        self._set('disconnected')

    def _set(self, phase, **fields):
        if phase != 'connected': self._avatar = None
        self._state = dict(provider='telegram', phase=phase,
            message=_MESSAGES[phase], outbound_allowed=False,
            identity_verified=phase == 'connected', **fields)
        self._state.setdefault('avatar_kind','none')
        if phase != 'qr_ready':
            self._png = None

    def status(self):
        with self._lock:
            return dict(self._state)

    def qr_png(self):
        with self._lock:
            if self._state['phase'] != 'qr_ready' or self._clock() >= self._state['expires_at']:
                return None
            return self._png

    def avatar(self):
        with self._lock:
            if self._avatar is None and self._state['phase']=='connected':
                # Default initials are generated locally from the verified self.
                import io
                from PIL import Image, ImageDraw, ImageFont
                uid=self._state.get('user_id',0)
                palette=('#5c83c4','#8e6bb2','#599c90','#cc805f','#b56888','#71975b')
                image=Image.new('RGB',(256,256),palette[uid%len(palette)])
                name=self._state.get('name') or self._state.get('username') or '?'
                initials=''.join(word[0] for word in name.split()[:2]).upper() or '?'
                try: font=ImageFont.truetype('arial.ttf',92)
                except OSError: font=ImageFont.load_default(size=80)
                ImageDraw.Draw(image).text((128,128),initials,font=font,fill='white',anchor='mm')
                output=io.BytesIO();image.save(output,format='PNG');self._avatar=output.getvalue()
                self._state['avatar_kind']='initials'
            return self._avatar

    def start(self):
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return self.status()
            self._stop()
            self._set('starting')
            self._deadline = self._clock() + 480
            self._two_factor = False
            env = {k:v for k,v in os.environ.items()
                if k.upper() not in ('PYTHONPATH', 'PYTHONSTARTUP', 'PYTHONINSPECT')}
            try:
                command = [str(_INTERPRETER), '-I', '-B', str(_WORKER)]
                if self._session_dir is not None: command += ['--session-dir', str(self._session_dir)]
                self._proc = self._popen(command,
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    text=True, encoding='utf-8', bufsize=1, env=env,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            except (OSError, ValueError):
                self._set('error')
                return self.status()
            if self._background:
                proc = self._proc
                threading.Thread(target=self._read, args=(proc,), daemon=True).start()
                threading.Thread(target=self._watch, args=(proc,), daemon=True).start()
            return self.status()

    def _stop(self):
        proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            pass
        for stream in (proc.stdin, proc.stdout):
            try:
                stream.close()
            except (AttributeError, OSError, ValueError):
                pass

    def cancel(self):
        """Never revoke authorization or delete a saved session."""
        with self._lock:
            self._stop()
            self._set('disconnected')
            return self.status()

    def password(self, value):
        with self._lock:
            if self._state['phase'] != 'password_required':
                return self.status()
            if not isinstance(value, str) or not value or len(value) > 1024:
                return self.status()
            if self._clock() >= self._deadline:
                self._tick()
                return self.status()
            try:
                self._proc.stdin.write(json.dumps({'password':value}, ensure_ascii=True) + '\n')
                self._proc.stdin.flush()
                self._set('checking')
            except (OSError, ValueError, AttributeError):
                self._set('error')
                self._stop()
            return self.status()

    def _accept(self, raw):
        with self._lock:
            if self._proc is None:
                return
            try:
                phase = raw['phase']
                if phase not in _MESSAGES or phase == 'disconnected':
                    raise ValueError()
                fields = {}
                if phase in ('qr_ready', 'password_required'):
                    expiry = raw['expires_at']
                    if type(expiry) not in (int,float) or not math.isfinite(expiry):
                        raise ValueError()
                    if phase == 'password_required' and not self._two_factor:
                        self._deadline = self._clock() + 300
                        self._two_factor = True
                    fields['expires_at'] = min(expiry, self._deadline)
                image = None
                if phase == 'qr_ready':
                    image = base64.b64decode(raw['png'], validate=True)
                    if len(image) > 262144 or not image.startswith(b'\x89PNG\r\n\x1a\n'):
                        raise ValueError()
                if phase == 'connected':
                    uid = raw.get('user_id')
                    if raw.get('verified') is not True or raw.get('reopened') is not True or type(uid) is not int or uid <= 0:
                        raise ValueError()
                    fields['user_id'] = uid
                    fields.update(last_verified=self._clock(),last_observed=self._clock(),session_saved=True)
                    name = raw.get('name')
                    if isinstance(name,str) and len(name)<=200 and not any(ord(c)<32 for c in name): fields['name']=name
                    phone = raw.get('phone')
                    if isinstance(phone,str) and re.fullmatch(r'\+?[0-9]{5,20}',phone): fields['phone']=phone
                    avatar = raw.get('avatar_png')
                    self._avatar = None
                    if isinstance(avatar,str) and len(avatar)<=350000:
                        candidate=base64.b64decode(avatar,validate=True)
                        if candidate.startswith(b'\x89PNG\r\n\x1a\n') and len(candidate)<=262144: self._avatar=candidate
                    fields['avatar_kind']='provider_photo' if self._avatar is not None else 'initials'
                    username = raw.get('username')
                    if isinstance(username,str) and re.fullmatch(r'[A-Za-z0-9_]{1,64}',username):
                        fields['username'] = username
                self._set(phase, **fields)
                self._png = image
            except (KeyError,TypeError,ValueError):
                self._set('error')
            if self._state['phase'] in ('error','expired'):
                self._stop()

    def _read(self, proc):
        try:
            while True:
                line = proc.stdout.readline(400001)
                if not line:
                    break
                with self._lock:
                    if self._proc is not proc:
                        return
                    if len(line) > 400000 or not line.endswith('\n'):
                        raise ValueError()
                    self._accept(json.loads(line))
        except (OSError,ValueError,TypeError):
            with self._lock:
                if self._proc is proc:
                    self._set('error')
        finally:
            with self._lock:
                if self._proc is proc:
                    if self._state['phase'] in _ACTIVE:
                        self._set('error')
                    self._stop()

    def _tick(self):
        with self._lock:
            if self._proc is not None and self._state['phase'] in _ACTIVE and self._clock() >= self._deadline:
                self._set('expired')
                self._stop()

    def _watch(self, proc):
        while True:
            time.sleep(0.25)
            with self._lock:
                if self._proc is not proc:
                    return
                self._tick()

_backend = AccountTelegram()

def status():
    return _backend.status()

def start():
    return _backend.start()

def password(value):
    return _backend.password(value)

def cancel():
    return _backend.cancel()

def qr_png():
    return _backend.qr_png()

def avatar():
    return _backend.avatar()
