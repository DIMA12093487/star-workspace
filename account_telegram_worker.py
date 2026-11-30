"""Private bounded authorization worker, launched only by explicit local POST.

No dialogs, history, messages, bot tokens or update subscriptions. With
receive_updates=False QRLogin.wait() cannot receive UpdateLoginToken: poll ONLY
ExportLoginToken instead and perform its documented migration/import handshake.
Never log exceptions, QR URLs, passwords, session paths or credential values.
"""
import asyncio
import base64
from contextlib import contextmanager
import importlib.util
import io
import ipaddress
import json
import logging
import os
from pathlib import Path
import queue
import sys
import threading
import time

_PROJECT = Path(__file__).resolve().parent
_PRIVATE = _PROJECT / '.private' / 'account-telegram'
_SESSION = _PRIVATE / 'panel.session'
_CREDENTIALS = Path('C:/Users/coolf/tguserbot/tt_check.py')


def emit(event):
    # Only this protocol reaches stdout; the parent reconstructs public fields.
    print(json.dumps(event, ensure_ascii=True), flush=True)


async def bounded(awaitable, seconds=20):
    return await asyncio.wait_for(awaitable, timeout=seconds)


async def close_client(client):
    try:
        await bounded(client.disconnect(), 3)
    finally:
        close = getattr(client.session, 'close', None)
        if close:
            close()


def own_identity(me):
    if me is None or getattr(me, 'bot', True) or type(getattr(me, 'id', None)) is not int or me.id <= 0:
        raise ValueError('Authorization unavailable')
    return me.id


async def run_flow(factory, publish, read_password, errors, encode_qr, poll,
                   clock=time.time, sleep=asyncio.sleep):
    """Injected dependencies keep tests offline. No credential or password storage."""
    client = factory()
    try:
        await bounded(client.connect())
        me = await bounded(client.get_me())
        needs_login = me is None
        if needs_login:
            deadline = clock() + 480
            try:
                qr = await bounded(client.qr_login())
                me = await bounded(poll(client, qr))
                while me is None and clock() < deadline:
                    expiry = min(qr.expires.timestamp(), deadline)
                    publish(dict(phase='qr_ready', expires_at=expiry,
                                 png=base64.b64encode(encode_qr(qr.url)).decode('ascii')))
                    while clock() < expiry:
                        result = await bounded(poll(client, qr), min(20, max(0.1, deadline-clock())))
                        if result is not None:
                            me = result
                            break
                        await sleep(min(1.5, max(0, expiry-clock())))
                    if me is not None or clock() >= deadline:
                        break
                    await bounded(qr.recreate())
                    # recreate may return an already accepted token, not a QR.
                    result = await bounded(poll(client, qr))
                    if result is not None:
                        me = result
                        break
                if me is None:
                    publish(dict(phase='expired'))
                    return
            except errors.SessionPasswordNeededError:
                # Keep this very same (possibly migrated) client for 2FA.
                deadline = clock() + 300
                while clock() < deadline:
                    publish(dict(phase='password_required', expires_at=deadline))
                    value = await bounded(read_password(), max(0.1, deadline-clock()))
                    try:
                        await bounded(client.sign_in(password=value), min(30, max(0.1, deadline-clock())))
                        break
                    except errors.PasswordHashInvalidError:
                        continue
                    finally:
                        value = None
                else:
                    publish(dict(phase='expired'))
                    return
        publish(dict(phase='checking'))
        me = await bounded(client.get_me()) if needs_login else me
        uid = own_identity(me)
        client.session.save()
    finally:
        await close_client(client)

    # A successful scan/sign_in is insufficient: reopen this saved session.
    reopened = factory()
    try:
        await bounded(reopened.connect())
        verified = await bounded(reopened.get_me())
        if own_identity(verified) != uid:
            raise ValueError('Identity changed')
        fields = dict(name=' '.join(str(getattr(verified, part, '') or '') for part in ('first_name','last_name')).strip()[:200],
                      phone=getattr(verified, 'phone', None))
        # Only the verified self user, never dialog entities or arbitrary URLs.
        download = getattr(reopened, 'download_profile_photo', None)
        if download:
            try:
                image = await bounded(download(verified, file=bytes, download_big=False), 8)
                if isinstance(image,bytes) and len(image)<=262144:
                    if not image.startswith(b'\x89PNG\r\n\x1a\n'):
                        from PIL import Image
                        output=io.BytesIO()
                        with Image.open(io.BytesIO(image)) as picture:
                            picture.thumbnail((256,256))
                            picture.convert('RGB').save(output,format='PNG')
                        image=output.getvalue()
                    if len(image)<=262144: fields['avatar_png']=base64.b64encode(image).decode('ascii')
            except Exception:
                pass  # Avatar is optional, auth success does not require it.
        publish(dict(phase='connected', verified=True, reopened=True,
                     user_id=uid, username=getattr(verified, 'username', None), **fields))
    finally:
        await close_client(reopened)


def encode_qr(url):
    import qrcode
    output = io.BytesIO()
    qrcode.make(url, box_size=8, border=4).save(output, format='PNG')
    return output.getvalue()


async def poll_login(client, qr):
    """Auth-only polling; mirrors QRLogin.wait's migration, without updates."""
    from telethon import functions, types
    response = getattr(qr, '_resp', None)
    if not isinstance(response, (types.auth.LoginTokenMigrateTo, types.auth.LoginTokenSuccess)):
        response = await client(qr._request)
    if isinstance(response, types.auth.LoginTokenMigrateTo):
        await client._switch_dc(response.dc_id)
        response = await client(functions.auth.ImportLoginTokenRequest(response.token))
    if isinstance(response, types.auth.LoginTokenSuccess):
        user = response.authorization.user
        await client._on_login(user)
        return user
    if not isinstance(response, types.auth.LoginToken):
        raise ValueError('Unexpected authorization response')
    return None


def load_communications():
    # -I deliberately excludes cwd; import only this exact project helper.
    spec = importlib.util.spec_from_file_location('_panel_communications', _PROJECT / 'communications.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def client_factory(api_id, api_hash, local):
    from telethon import TelegramClient
    from telethon.sessions import SQLiteSession

    class AuthorizationOnlyClient(TelegramClient):
        async def _on_login(self, user):
            # Telethon 1.44 base implementation fetches GetDifference even with
            # receive_updates=False. Do NOT fetch message updates during login.
            self._mb_entity_cache.set_self_user(user.id, user.bot, user.access_hash)
            self._authorized = True
            return user

    def create():
        fresh = not _SESSION.exists()
        session = SQLiteSession(str(_SESSION))
        try:
            if fresh:
                session.set_dc(2, '2001:67c:4e8:f002::a', 443)
            # Preserve existing and migrated DC/address without resetting them.
            ipv6 = ipaddress.ip_address(session.server_address).version == 6
            return AuthorizationOnlyClient(session, api_id, api_hash, use_ipv6=ipv6,
                local_addr=local if ipv6 else None, receive_updates=False,
                catch_up=False, timeout=5, request_retries=0, connection_retries=0,
                retry_delay=0, auto_reconnect=False, flood_sleep_threshold=0)
        except BaseException:
            session.close()
            raise
    return create


@contextmanager
def exclusive_session():
    _PRIVATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle = (_PRIVATE / 'login.lock').open('a+b')
    try:
        handle.seek(0, 2)
        if not handle.tell():
            handle.write(b'0')
            handle.flush()
        handle.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        # OS releases locks on process termination, including parent's cancel.
        handle.close()


class PasswordPipe:
    def __init__(self):
        self.values = queue.Queue(maxsize=1)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            while True:
                line = sys.stdin.readline(16385)
                if not line or len(line) > 16384 or not line.endswith('\n'):
                    self.values.put(None)
                    return
                try:
                    value = json.loads(line).get('password')
                    line = None
                    if isinstance(value, str) and 0 < len(value) <= 1024:
                        self.values.put(value)
                        value = None
                except (ValueError, AttributeError):
                    continue
        except (OSError, ValueError):
            self.values.put(None)

    async def read(self):
        # Do not use to_thread: interpreter shutdown would wait on a blocked get.
        while True:
            try:
                value = self.values.get_nowait()
                if value is None:
                    raise EOFError()
                return value
            except queue.Empty:
                await asyncio.sleep(0.1)


def main():
    global _PRIVATE, _SESSION
    logging.disable(logging.CRITICAL)
    try:
        if len(sys.argv)>1:
            if len(sys.argv)!=3 or sys.argv[1]!='--session-dir': raise ValueError('Invalid arguments')
            _PRIVATE=Path(sys.argv[2]).resolve()
            _SESSION=_PRIVATE/'panel.session'
        # Fail closed, never install anything or fall back to another interpreter.
        from telethon import errors
        import qrcode
        import PIL.Image
        communications = load_communications()
        api_id, api_hash = communications._credential_literals(_CREDENTIALS)
        local = communications._warp_address()
        with exclusive_session():
            pipe = PasswordPipe()
            asyncio.run(run_flow(client_factory(api_id, api_hash, local), emit,
                                 pipe.read, errors, encode_qr, poll_login))
    except (TimeoutError, asyncio.TimeoutError):
        emit(dict(phase='expired'))
    except BaseException:
        emit(dict(phase='error'))


if __name__ == '__main__':
    main()
