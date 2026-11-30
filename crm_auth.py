"""Persistent loopback authentication; all secrets are hashed at rest."""
import hashlib
import hmac
import secrets
import time
import uuid
from datetime import datetime, timezone
from http.cookies import SimpleCookie, CookieError

OWNER = {'id': 'local-owner', 'name': 'Дима', 'role': 'owner'}
COOKIE = 'repustar_session'


class AuthError(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


def fields(body, required):
    if not isinstance(body, dict) or set(body) != set(required):
        raise ValueError('Неверные поля')


def text(value, cap=120):
    if not isinstance(value, str) or not value.strip() or len(value) > cap or any(ord(c) < 32 for c in value):
        raise ValueError('Неверный текст')
    return value.strip()


def password_hash(password, salt=None):
    if not isinstance(password, str) or not 12 <= len(password) <= 256:
        raise ValueError('Пароль: от 12 до 256 символов')
    salt = salt or secrets.token_hex(16)
    return salt + ':' + hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 240000).hex()


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


class Auth:
    session_seconds = 8 * 3600

    def __init__(self, store):
        self.store = store
        with store.lock, store.db:
            store.db.execute('CREATE TABLE IF NOT EXISTS crm_auth_users (id TEXT PRIMARY KEY, login TEXT UNIQUE NOT NULL, name TEXT NOT NULL, role TEXT NOT NULL, password TEXT NOT NULL, active INTEGER NOT NULL)')
            store.db.execute('CREATE TABLE IF NOT EXISTS crm_auth_sessions (token TEXT PRIMARY KEY, user_id TEXT NOT NULL, expires REAL NOT NULL)')
            store.db.execute('CREATE TABLE IF NOT EXISTS crm_auth_attempts (key TEXT PRIMARY KEY, count INTEGER NOT NULL, until REAL NOT NULL)')
            store.db.execute('CREATE TABLE IF NOT EXISTS crm_auth_invites (token TEXT PRIMARY KEY, user_id TEXT NOT NULL, login TEXT UNIQUE NOT NULL, name TEXT NOT NULL, expires REAL NOT NULL, used INTEGER NOT NULL)')

    def configured(self):
        with self.store.lock:
            return self.store.db.execute("SELECT 1 FROM crm_auth_users WHERE id='local-owner'").fetchone() is not None

    def actor(self, cookie=''):
        with self.store.lock:
            if not self.configured(): return dict(OWNER)
            try:
                cookies = SimpleCookie(); cookies.load(cookie)
                token = cookies[COOKIE].value if COOKIE in cookies else ''
            except CookieError:
                token = ''
            if len(token) > 200: return None
            row = self.store.db.execute('SELECT u.id,u.name,u.role FROM crm_auth_users u JOIN crm_auth_sessions s ON s.user_id=u.id WHERE s.token=? AND s.expires>? AND u.active=1', (digest(token), time.time())).fetchone()
            return dict(zip(('id', 'name', 'role'), row)) if row else None

    def require(self, cookie='', owner=False):
        actor = self.actor(cookie)
        if actor is None: raise AuthError(401, 'Нужен вход')
        if owner and actor['role'] != 'owner': raise AuthError(403, 'Только владелец')
        return actor

    def session(self, cookie=''):
        configured = self.configured(); actor = self.actor(cookie)
        return {'actor': actor, 'auth_mode': ('authenticated' if actor else 'login_required') if configured else 'local_owner', 'setup_required': not configured}

    def _session(self, user_id):
        token = secrets.token_urlsafe(32)
        self.store.db.execute('DELETE FROM crm_auth_sessions WHERE expires<=?', (time.time(),))
        self.store.db.execute('INSERT INTO crm_auth_sessions VALUES (?,?,?)', (digest(token), user_id, time.time() + self.session_seconds))
        return f'{COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={self.session_seconds}'

    def setup(self, body, sync_employee):
        fields(body, ('login', 'password', 'name'))
        login = text(body['login']).casefold(); name = text(body['name'])
        hashed = password_hash(body['password'])
        with self.store.lock, self.store.db:
            if self.configured(): raise AuthError(409, 'Владелец уже настроен')
            self.store.db.execute('INSERT INTO crm_auth_users VALUES (?,?,?,?,?,1)', ('local-owner', login, name, 'owner', hashed))
            sync_employee({'id':'local-owner','name':name,'role':'owner','active':True})
            return {'actor': dict(OWNER, name=name)}, self._session('local-owner')

    def _gate(self, key):
        row = self.store.db.execute('SELECT count,until FROM crm_auth_attempts WHERE key=?', (key,)).fetchone()
        if row and row[0] >= 8 and row[1] > time.time(): raise AuthError(429, 'Слишком много попыток; повторите позже')

    def login(self, body):
        fields(body, ('login', 'password'))
        login = text(body['login']).casefold()
        if not isinstance(body['password'], str) or len(body['password']) > 256: raise ValueError('Неверный пароль')
        with self.store.lock, self.store.db:
            self._gate('login')
            row = self.store.db.execute('SELECT id,name,role,password,active FROM crm_auth_users WHERE login=?', (login,)).fetchone()
            encoded = row[3] if row else ('00' * 16 + ':' + '00' * 32)
            salt, expected = encoded.split(':')
            actual = hashlib.pbkdf2_hmac('sha256', body['password'].encode(), bytes.fromhex(salt), 240000).hex()
            if not hmac.compare_digest(actual, expected) or not row or not row[4]:
                # Commit failure counts before raising (transaction context otherwise rolls back).
                self.store.db.execute('INSERT INTO crm_auth_attempts VALUES (?,1,?) ON CONFLICT(key) DO UPDATE SET count=CASE WHEN until<? THEN 1 ELSE count+1 END, until=excluded.until', ('login', time.time()+900, time.time()))
                self.store.db.commit()
                raise AuthError(401, 'Неверный логин или пароль')
            self.store.db.execute("DELETE FROM crm_auth_attempts WHERE key='login'")
            return {'actor': dict(zip(('id', 'name', 'role'), row[:3]))}, self._session(row[0])

    def logout(self, body, cookie):
        fields(body, ())
        try:
            cookies = SimpleCookie(); cookies.load(cookie)
            token = cookies[COOKIE].value if COOKIE in cookies else ''
        except CookieError: token = ''
        with self.store.lock, self.store.db:
            self.store.db.execute('DELETE FROM crm_auth_sessions WHERE token=?', (digest(token),))
        return {'logged_out': True}, f'{COOKIE}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0'

    def invite(self, body, actor):
        fields(body, ('login', 'name'))
        if actor['role'] != 'owner': raise AuthError(403, 'Только владелец')
        if not self.configured(): raise AuthError(409, 'Сначала настройте пароль владельца')
        login = text(body['login']).casefold(); name = text(body['name'])
        with self.store.lock, self.store.db:
            if self.store.db.execute('SELECT 1 FROM crm_auth_users WHERE login=?', (login,)).fetchone():
                raise AuthError(409, 'Логин уже занят')
            self.store.db.execute('DELETE FROM crm_auth_invites WHERE login=?', (login,))
            token = secrets.token_urlsafe(32); expires = time.time() + 86400
            self.store.db.execute('INSERT INTO crm_auth_invites VALUES (?,?,?,?,?,0)',
                                  (digest(token), uuid.uuid4().hex, login, name, expires))
            return {'invite_path': '/crm#invite=' + token,
                    'expires_at': datetime.fromtimestamp(expires, timezone.utc).isoformat()}

    def accept(self, body, sync_employee):
        fields(body, ('token', 'password'))
        if not isinstance(body['token'], str) or not 20 <= len(body['token']) <= 200:
            raise ValueError('Неверное приглашение')
        with self.store.lock, self.store.db:
            self._gate('invite')
            row = self.store.db.execute('SELECT user_id,login,name,expires,used FROM crm_auth_invites WHERE token=?', (digest(body['token']),)).fetchone()
            if not row or row[3] <= time.time() or row[4]:
                self.store.db.execute('INSERT INTO crm_auth_attempts VALUES (?,1,?) ON CONFLICT(key) DO UPDATE SET count=CASE WHEN until<? THEN 1 ELSE count+1 END, until=excluded.until', ('invite', time.time()+900, time.time()))
                self.store.db.commit()
                raise AuthError(409, 'Приглашение недействительно или использовано')
            hashed = password_hash(body['password'])
            self.store.db.execute('INSERT INTO crm_auth_users VALUES (?,?,?,?,?,1)', (row[0], row[1], row[2], 'manager', hashed))
            self.store.db.execute('UPDATE crm_auth_invites SET used=1 WHERE token=?', (digest(body['token']),))
            sync_employee({'id': row[0], 'name': row[2], 'role': 'manager', 'active': True})
            self.store.db.execute("DELETE FROM crm_auth_attempts WHERE key='invite'")
            return {'actor': {'id': row[0], 'name': row[2], 'role': 'manager'}}, self._session(row[0])

    def users(self):
        with self.store.lock:
            return {'users': [dict(zip(('id','login','name','role','active'), r)) for r in self.store.db.execute('SELECT id,login,name,role,active FROM crm_auth_users ORDER BY rowid')]}

    def revoke(self, body, sync_employee):
        fields(body, ('id',)); uid = text(body['id'])
        if uid == 'local-owner': raise ValueError('Нельзя отключить владельца')
        with self.store.lock, self.store.db:
            row = self.store.db.execute('SELECT name FROM crm_auth_users WHERE id=?', (uid,)).fetchone()
            if not row: raise KeyError('Пользователь не найден')
            self.store.db.execute('UPDATE crm_auth_users SET active=0 WHERE id=?', (uid,))
            self.store.db.execute('DELETE FROM crm_auth_sessions WHERE user_id=?', (uid,))
            sync_employee({'id': uid, 'name': row[0], 'role':'manager', 'active':False})
            return {'revoked': True}
