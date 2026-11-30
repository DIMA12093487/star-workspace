"""Locked own-account test conversation: @repustar -> @nemgmt only.

Server-side pinned recipients (never client-supplied). Every actual read or send
re-verifies the acting account AND the recipient against pinned username+ID and
rejects bots, self-addressing and any change. General customer messaging stays
forbidden: no lead/Google/phone/arbitrary handle can become a recipient here.
Each live operation is one bounded subprocess (fixed Telethon interpreter) that
disconnects afterwards; no daemon, no chat enumeration, no read receipts, no
notification acknowledgement and no automatic resend. Telethon is imported only
inside that worker, which prints a sanitized envelope without phones, auth keys,
session data or provider error text.
"""
import asyncio
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import communications as comm

ACTOR = {'id': 8894359133, 'username': 'repustar'}
RECIPIENT = {'id': 7713568726, 'username': 'nemgmt'}
MAX_MESSAGES = 30
MAX_TEXT = 1000
_OPERATION_LIMIT = 500
_TIMEOUT_SECONDS = 45
_WORKER_SECONDS = 25
_SCRIPT = str(Path(__file__).resolve())
_WORKER_ACTIONS = ('send', 'refresh')
_BLOCKED_REASONS = ('actor_identity_unverified', 'recipient_identity_unverified',
                    'flood_wait', 'transport_unavailable', 'recipient_not_pinned', 'provider_rejected')
_UNKNOWN_REASONS = ('timeout', 'unconfirmed', 'invalid_transport_response', 'duplicate_random_id',
                    'internal_error')
_REFRESH_REASONS = ('window_opened', 'refreshed')
_SEND_KEYS = frozenset(('state', 'reason', 'actor_id', 'recipient_id', 'recipient_bot',
                        'message_id', 'text', 'baseline', 'sent_at', 'retry_after', 'error_name', 'stage'))
_REFRESH_KEYS = frozenset(('state', 'reason', 'actor_id', 'recipient_id', 'recipient_bot',
                           'baseline', 'window_marker', 'messages', 'retry_after', 'error_name'))
_MESSAGE_KEYS = frozenset(('id', 'date', 'direction', 'text'))
_STAGES = ('request_build', 'request_send', 'id_extract', 'readback', 'worker',
           'id_missing', 'readback_missing', 'readback_mismatch', 'readback_timeout')
_ERROR_NAME = re.compile(r'^[A-Za-z][A-Za-z0-9]{2,40}Error$')


def _stamp():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _iso(value):
    return value.astimezone(timezone.utc).isoformat(timespec='seconds')


class TestChat:
    """Persisted, idempotent test-conversation state on the panel's own database."""

    def __init__(self, store, adapter=None):
        self.store = store
        self.adapter = adapter
        self.gate = threading.Lock()
        with store.lock, store.db:
            store.db.execute('CREATE TABLE IF NOT EXISTS test_chat_state '
                             '(id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL)')
            if not store.db.execute('SELECT 1 FROM test_chat_state').fetchone():
                self._save(self._blank())
            else:
                self._recover()

    def _recover(self):
        """A crash mid-operation is an uncertain outcome, never a resend licence."""
        state = self._read()
        changed = False
        for operation in state['operations']:
            if operation['state'] == 'sending':
                operation.update(state='unknown', reason='interrupted_operation', message_id=None)
                changed = True
        if changed or state['state'] == 'sending':
            state.update(state='unknown', reason='interrupted_operation')
            self._save(state)

    @staticmethod
    def _blank():
        return dict(state='not_checked', reason='not_checked', started_at=_stamp(), baseline=None,
                    window_marker=None, checked_at=None, messages=[], operations=[])

    def _save(self, value):
        self.store.db.execute('INSERT OR REPLACE INTO test_chat_state VALUES (1,?)',
                              (json.dumps(value, ensure_ascii=False, allow_nan=False),))

    def _read(self):
        return json.loads(self.store.db.execute('SELECT data FROM test_chat_state WHERE id=1').fetchone()[0])

    def snapshot(self):
        with self.store.lock:
            value = self._read()
        return value | dict(actor=ACTOR.copy(), recipient=RECIPIENT.copy(),
                            customer_messaging_allowed=False, whatsapp_implemented=False)

    # ---- transport boundary -------------------------------------------------

    def _transport(self, action, payload):
        env = {k: v for k, v in os.environ.items()
               if k.upper() not in ('PYTHONPATH', 'PYTHONSTARTUP', 'PYTHONINSPECT')}
        try:
            done = subprocess.run([str(comm._INTERPRETER), '-B', '-E', '-s', _SCRIPT,
                                   '--test-chat', action], input=json.dumps(payload).encode(),
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  timeout=_TIMEOUT_SECONDS, env=env, check=False)
            if done.returncode != 0 or len(done.stdout) > 262144:
                return {'state': 'unknown', 'reason': 'transport_unavailable'}
            return json.loads(done.stdout)
        except subprocess.TimeoutExpired:
            return {'state': 'unknown', 'reason': 'timeout'}
        except (OSError, ValueError):
            return {'state': 'unknown', 'reason': 'transport_unavailable'}

    def _call(self, action, payload, expected_text=None):
        """One bounded transport call; the TESTONLY adapter may substitute it."""
        try:
            raw = self.adapter(payload) if self.adapter else self._transport(action, payload)
        except Exception:
            raw = None
        return self._sanitize_result(action, raw, expected_text)

    # ---- sanitized result ---------------------------------------------------

    def _sanitize_result(self, action, raw, expected_text=None):
        """Reconstruct only allowlisted fields; unknown keys/claims fail closed."""
        closed = dict(state='unknown', reason='invalid_transport_response', retry_after=None,
                      message_id=None, text=None, sent_at=None, baseline=None,
                      window_marker=None, messages=[], error_name=None, stage=None)
        if action not in _WORKER_ACTIONS or type(raw) is not dict:
            return closed
        if raw.get('actor_id') != ACTOR['id']:
            closed['state'] = 'blocked'
            closed['reason'] = 'actor_identity_unverified'
            return closed
        allowed = _SEND_KEYS if action == 'send' else _REFRESH_KEYS
        if set(raw) - allowed:
            return closed
        if raw.get('recipient_id') != RECIPIENT['id'] or raw.get('recipient_bot') is True:
            closed['state'] = 'blocked'
            closed['reason'] = 'recipient_identity_unverified'
            return closed
        retry = raw.get('retry_after')
        closed['retry_after'] = retry if type(retry) is int and 1 <= retry <= 86400 else None
        name = raw.get('error_name')
        closed['error_name'] = name if type(name) is str and _ERROR_NAME.fullmatch(name) else None
        stage = raw.get('stage')
        closed['stage'] = stage if stage in _STAGES else None
        state, reason = raw.get('state'), raw.get('reason')
        if state == 'blocked':
            closed['state'] = 'blocked'
            closed['reason'] = reason if reason in _BLOCKED_REASONS else 'transport_unavailable'
            return closed
        if action == 'send':
            if state == 'sent-on-server' and reason == 'verified_readback' and \
               type(raw.get('message_id')) is int and raw['message_id'] > 0 and \
               type(raw.get('text')) is str and raw['text'] == expected_text and \
               type(raw.get('sent_at')) is str and 0 < len(raw['sent_at']) <= 64:
                closed.update(state='sent-on-server', reason='verified_readback',
                              message_id=raw['message_id'], text=raw['text'], sent_at=raw['sent_at'])
                return closed
            closed['state'] = 'unknown'
            closed['reason'] = reason if (state == 'unknown' and reason in _UNKNOWN_REASONS) else 'unconfirmed'
            return closed
        if state == 'refreshed':
            baseline = raw.get('baseline')
            if type(baseline) is not int or baseline <= 0:
                return closed
            closed.update(state='refreshed', reason=reason if reason in _REFRESH_REASONS else 'refreshed',
                          baseline=baseline)
            marker = raw.get('window_marker')
            closed['window_marker'] = marker if type(marker) is int and marker >= 0 else None
            rows = raw.get('messages')
            if rows is not None and type(rows) is not list:
                return dict(closed, state='unknown', reason='invalid_transport_response')
            closed['messages'] = self._sanitize_window(rows, baseline)
        return closed

    @staticmethod
    def _sanitize_window(rows, baseline):
        """Text-only, newest-bounded window strictly above the recorded start marker."""
        safe = []
        for row in rows if isinstance(rows, list) else []:
            if type(row) is not dict or set(row) != _MESSAGE_KEYS:
                continue
            if type(row.get('id')) is not int or row['id'] <= baseline:
                continue
            if row.get('direction') not in ('in', 'out'):
                continue
            if type(row.get('text')) is not str or not row['text'] or type(row.get('date')) is not str:
                continue
            safe.append(dict(id=row['id'], date=row['date'][:64], direction=row['direction'],
                             text=row['text'][:MAX_TEXT]))
        safe.sort(key=lambda item: item['id'])
        return safe[-MAX_MESSAGES:]

    # ---- operations ---------------------------------------------------------

    def send(self, body):
        from server import Conflict
        if type(body) is not dict or set(body) != {'text', 'operation_key'}:
            raise ValueError('Разрешены только текст и ключ операции')
        text, key = body['text'], body['operation_key']
        if type(text) is not str or not text.strip() or len(text) > MAX_TEXT or \
           any(ord(c) < 32 and c not in '\n\t' for c in text):
            raise ValueError('Текст должен содержать от 1 до %d символов' % MAX_TEXT)
        if type(key) is not str or str(uuid.UUID(key)) != key:
            raise ValueError('Ключ операции должен быть UUID')
        with self.store.lock:
            state = self._read()
            prior = next((op for op in state['operations'] if op['operation_key'] == key), None)
            if prior:
                if prior['text'] != text:
                    raise Conflict('Ключ операции уже связан с другим текстом; повтор отклонён')
                return self.snapshot()
        if not self.gate.acquire(False):
            raise Conflict('Тестовая операция уже выполняется')
        try:
            with self.store.lock, self.store.db:
                state = self._read()
                uncertain = next((op for op in state['operations'] if op['state'] in ('sending', 'unknown')), None)
                if uncertain:
                    raise Conflict('Отправка с неизвестным результатом (%s). Проверьте Telegram вручную; '
                                   'автоматический повтор запрещён' % uncertain['created_at'][:19])
                if len(state['operations']) >= _OPERATION_LIMIT:
                    raise Conflict('Достигнут лимит тестовых операций')
                random_id = secrets.randbelow(2 ** 63 - 1) + 1
                state['operations'].append(dict(operation_key=key, text=text, state='sending',
                                                reason='in_progress', created_at=_stamp(),
                                                message_id=None, random_id=random_id))
                state.update(state='sending', reason='in_progress')
                self._save(state)
                payload = dict(action='send', text=text, random_id=random_id,
                               baseline=state['baseline'], started_at=state['started_at'])
            result = self._call('send', payload, text)
            with self.store.lock, self.store.db:
                state = self._read()
                operation = next(op for op in state['operations'] if op['operation_key'] == key)
                operation.update(state='unknown' if result['state'] == 'sending' else result['state'],
                                 reason='unconfirmed' if result['state'] == 'sending' else result['reason'],
                                 message_id=result['message_id'], sent_at=result['sent_at'],
                                 error_name=result['error_name'], stage=result['stage'])
                state.update(state=operation['state'], reason=operation['reason'], checked_at=_stamp())
                if type(result['baseline']) is int and result['baseline'] > 0:
                    state['baseline'] = result['baseline']
                self._save(state)
            return self.snapshot()
        finally:
            self.gate.release()

    def refresh(self, body):
        """Explicit bounded re-read of the local test window; no history marking."""
        from server import Conflict
        if type(body) is not dict or body != {}:
            raise ValueError('Для обновления нужен пустой объект')
        if not self.gate.acquire(False):
            raise Conflict('Тестовая операция уже выполняется')
        try:
            with self.store.lock:
                state = self._read()
            result = self._call('refresh', dict(action='refresh', baseline=state['baseline'],
                                                started_at=state['started_at']))
            with self.store.lock, self.store.db:
                state = self._read()
                if result['state'] == 'refreshed':
                    state.update(baseline=result['baseline'], window_marker=result['window_marker'],
                                 messages=result['messages'])
                    self._reconcile(state)
                    uncertain = any(op['state'] == 'unknown' for op in state['operations'])
                    state.update(state='unknown' if uncertain else 'refreshed', reason=result['reason'])
                else:
                    state.update(state=result['state'], reason=result['reason'])
                state['checked_at'] = _stamp()
                self._save(state)
            return self.snapshot()
        finally:
            self.gate.release()

    @staticmethod
    def _reconcile(state):
        """Server evidence may resolve an uncertain send; never resend or guess."""
        for operation in state['operations']:
            if operation['state'] != 'unknown':
                continue
            matches = [m for m in state['messages']
                       if m['direction'] == 'out' and m['text'] == operation['text']
                       and m['date'] >= operation['created_at'][:19]]
            if len(matches) == 1:
                operation.update(state='sent-on-server', reason='reconciled_readback',
                                 message_id=matches[0]['id'], sent_at=matches[0]['date'])


# ---- worker (fixed interpreter only; Telethon never enters the panel process) ----

def _telethon_symbols():
    """Every Telethon symbol the worker needs, resolved in ONE tested place.

    Telethon 1.44 names the RPC base error ``RPCError`` inside
    ``telethon.errors.rpcbaseerrors``; older releases exposed ``RpcError`` from
    ``telethon.errors``. A wrong name here silently turns a real provider answer
    into an "unknown" outcome, so the symbol set is covered by a subprocess test.
    """
    import telethon.errors as errors
    from telethon.tl.functions.contacts import ResolveUsernameRequest
    from telethon.tl.functions.messages import GetHistoryRequest, SendMessageRequest
    from telethon.tl.types import (InputPeerUser, Message, UpdateMessageID,
                                   UpdateShortSentMessage, User)
    rpc = None
    for module_name, attribute in (('telethon.errors.rpcbaseerrors', 'RPCError'),
                                   ('telethon.errors', 'RpcError')):
        try:
            module = __import__(module_name, fromlist=[attribute])
        except ImportError:
            continue
        rpc = getattr(module, attribute, None)
        if rpc is not None:
            break
    if rpc is None or not issubclass(errors.FloodWaitError, rpc):
        raise ImportError('RPC base error class unavailable')
    return SimpleNamespace(rpc=rpc, flood=errors.FloodWaitError, send=SendMessageRequest,
                           history=GetHistoryRequest, resolve=ResolveUsernameRequest,
                           user=User, message=Message, update_id=UpdateMessageID,
                           short_sent=UpdateShortSentMessage, peer=InputPeerUser)


def _safe_error_name(exc):
    name = type(exc).__name__
    return name if _ERROR_NAME.fullmatch(name) else 'InternalError'


def _rpc_outcome(exc):
    """Provider RPC failure = the message was NOT accepted: fail closed, no resend.

    Only the sanitized error class name leaves the worker; message text and any
    provider detail stay inside Telegram's error object.
    """
    name = type(exc).__name__
    hint = ('%s %s' % (name, getattr(exc, 'message', '') or '')).upper()
    safe = name if _ERROR_NAME.fullmatch(name) else 'RpcError'
    if 'DUPLICATE' in hint or 'RANDOM_ID' in hint:
        return dict(state='unknown', reason='duplicate_random_id', error_name=safe)
    return dict(state='blocked', reason='provider_rejected', error_name=safe)


def _envelope(action, reason, state, **extra):
    return dict(state=state, reason=reason, actor_id=ACTOR['id'], recipient_id=RECIPIENT['id'],
                recipient_bot=False, **extra)


def _valid_payload(action, payload):
    if type(payload) is not dict or payload.get('action') != action or action not in _WORKER_ACTIONS:
        return False
    if type(payload.get('started_at')) is not str:
        return False
    baseline = payload.get('baseline')
    if baseline is not None and (type(baseline) is not int or baseline <= 0):
        return False
    if action == 'send':
        text, random_id = payload.get('text'), payload.get('random_id')
        return (set(payload) == {'action', 'text', 'random_id', 'baseline', 'started_at'} and
                type(text) is str and 0 < len(text) <= MAX_TEXT and
                type(random_id) is int and 0 < random_id < 2 ** 63)
    return set(payload) == {'action', 'baseline', 'started_at'}


async def _connect():
    import ipaddress
    from telethon import TelegramClient
    from telethon.crypto import AuthKey
    from telethon.sessions import MemorySession
    dc, address, port, key = comm._session_state(comm._SESSION)
    api_id, api_hash = comm._credential_literals(comm._CREDENTIALS)
    memory = MemorySession()
    memory.set_dc(dc, address, port)  # Persisted DC preserved; never migrate or relogin.
    memory.auth_key = AuthKey(key)
    ipv6 = ipaddress.ip_address(address).version == 6
    local = comm._warp_address() if ipv6 else None
    client = TelegramClient(memory, api_id, api_hash, use_ipv6=ipv6, local_addr=local,
                            receive_updates=False, catch_up=False, timeout=5, request_retries=0,
                            connection_retries=0, retry_delay=0, auto_reconnect=False,
                            flood_sleep_threshold=0)
    try:
        await client.connect()
    except Exception:
        await asyncio.wait_for(client.disconnect(), timeout=3)
        raise
    return client


async def _pinned_peers(client):
    """Fresh resolution of actor and pinned recipient on every operation."""
    symbols = _telethon_symbols()
    me = await client.get_me()
    if me is None or not comm._identity_matches(me):
        return None, None, _envelope('send', 'actor_identity_unverified', 'blocked')
    try:
        resolved = await client(symbols.resolve(username=RECIPIENT['username']))
    except Exception:
        return None, None, _envelope('send', 'recipient_identity_unverified', 'blocked')
    users = [u for u in getattr(resolved, 'users', []) if isinstance(u, symbols.user)]
    match = [u for u in users if u.id == RECIPIENT['id'] and
             (u.username or '').lower() == RECIPIENT['username']]
    if len(match) != 1:
        return None, None, _envelope('send', 'recipient_identity_unverified', 'blocked')
    user = match[0]
    if user.bot or user.id == me.id or not user.access_hash:
        return None, None, _envelope('send', 'recipient_identity_unverified', 'blocked',
                                     recipient_bot=bool(user.bot))
    peer = symbols.peer(user.id, user.access_hash)
    if int(peer.user_id) != RECIPIENT['id']:
        return None, None, _envelope('send', 'recipient_not_pinned', 'blocked')
    return me, peer, None


async def _do_send(client, peer, payload):
    symbols = _telethon_symbols()
    try:
        request = symbols.send(peer=peer, message=payload['text'], random_id=payload['random_id'],
                               no_webpage=True, entities=[], reply_to=None)
    except Exception as exc:
        return dict(state='unknown', reason='internal_error', stage='request_build',
                    error_name=_safe_error_name(exc))
    try:
        result = await client(request)
    except symbols.flood as exc:
        return dict(state='blocked', reason='flood_wait', retry_after=min(int(exc.seconds), 86400))
    except (TimeoutError, asyncio.TimeoutError, ConnectionError, OSError):
        return dict(state='unknown', reason='timeout', stage='request_send')
    except symbols.rpc as exc:
        return _rpc_outcome(exc)
    except Exception as exc:
        return dict(state='unknown', reason='internal_error', stage='request_send',
                    error_name=_safe_error_name(exc))
    sent_id = result.id if isinstance(result, symbols.short_sent) else None
    try:
        updates = getattr(result, 'updates', None)
        if updates is None:
            updates = [result.update] if hasattr(result, 'update') else []
        for update in updates:
            if isinstance(update, symbols.update_id) and update.random_id == payload['random_id']:
                sent_id = update.id
                break
    except Exception as exc:
        return dict(state='unknown', reason='internal_error', stage='id_extract',
                    error_name=_safe_error_name(exc))
    if type(sent_id) is not int or sent_id <= 0:
        return dict(state='unknown', reason='unconfirmed', stage='id_missing')
    try:
        readback = await client.get_messages(peer, ids=sent_id)
    except Exception:
        return dict(state='unknown', reason='timeout', stage='readback_timeout')
    if readback is None or readback.id != sent_id or not readback.out or \
       readback.message != payload['text'] or not readback.date:
        return dict(state='unknown', reason='unconfirmed', stage='readback_mismatch')
    return dict(state='sent-on-server', reason='verified_readback', message_id=sent_id,
                text=readback.message, sent_at=_iso(readback.date))


async def _do_refresh(client, peer, payload):
    symbols = _telethon_symbols()
    try:
        history = await client(symbols.history(peer=peer, offset_id=0, offset_date=None,
                                               add_offset=0, limit=MAX_MESSAGES, max_id=0,
                                               min_id=0, hash=0))
    except symbols.flood as exc:
        return dict(state='blocked', reason='flood_wait', retry_after=min(int(exc.seconds), 86400))
    except Exception:
        return dict(state='unknown', reason='timeout')
    rows = [m for m in getattr(history, 'messages', []) if isinstance(m, symbols.message)]
    marker = max((m.id for m in rows), default=0)
    baseline = payload['baseline']
    if baseline is None:
        return dict(state='refreshed', reason='window_opened', baseline=marker or 1,
                    window_marker=marker, messages=[])
    messages = []
    for m in rows:
        if m.id <= baseline or not isinstance(m.message, str) or not m.message.strip() or not m.date:
            continue
        messages.append(dict(id=m.id, date=_iso(m.date),
                             direction='out' if m.out else 'in', text=m.message[:MAX_TEXT]))
    return dict(state='refreshed', reason='refreshed', baseline=baseline, window_marker=marker,
                messages=messages)


async def _worker(action, payload):
    if not _valid_payload(action, payload):
        return dict(state='unknown', reason='invalid_transport_response')
    try:
        client = await _connect()
    except Exception:
        return _envelope(action, 'transport_unavailable', 'blocked')
    try:
        me, peer, failed = await _pinned_peers(client)
        if failed:
            return failed
        raw = await (_do_send(client, peer, payload) if action == 'send'
                     else _do_refresh(client, peer, payload))
    except Exception as exc:
        raw = dict(state='unknown', reason='internal_error', stage='worker',
                   error_name=_safe_error_name(exc))
    finally:
        try:
            await asyncio.wait_for(client.disconnect(), timeout=3)
        except Exception:
            pass
    return _envelope(action, raw['reason'], raw['state'],
                     **{k: v for k, v in raw.items() if k not in ('state', 'reason')})


def main(argv):
    if len(argv) != 3 or argv[1] != '--test-chat' or argv[2] not in _WORKER_ACTIONS:
        raise SystemExit('Only the fixed pinned test conversation is supported')
    try:
        payload = json.loads(sys.stdin.buffer.read(8192).decode('utf-8'))
    except Exception:
        payload = None
    try:
        result = asyncio.run(asyncio.wait_for(_worker(argv[2], payload), timeout=_WORKER_SECONDS))
    except Exception:
        result = dict(state='unknown', reason='timeout')
    print(json.dumps(result, ensure_ascii=True))


if __name__ == '__main__':
    main(sys.argv)
