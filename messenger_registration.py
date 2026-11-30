"""Explicit, read-only phone registration checks; never sends or imports contacts."""
import asyncio
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import sys
import copy
import math
import threading
import time
from datetime import datetime, timezone


class RegistrationService:
    """Only explicit saved business numbers; no discovery or messaging on init."""
    def __init__(self, store, adapter=None, clock=None):
        self.store = store
        self.adapter = adapter
        self.clock = clock or time.monotonic
        self.gate = threading.Lock()
        self.next_query = 0
        self.cache = {}

    def _target(self, body):
        if type(body) is not dict or body.get('provider') != 'telegram':
            raise ValueError('Доступна проверка Telegram')
        source = body.get('source')
        fields = {'source', 'key', 'provider', 'phone'}
        if source == 'job':
            fields.add('job_id')
        if set(body) != fields or source not in ('job', 'leads', 'base'):
            raise ValueError('Неверный источник номера')
        if type(body['key']) is not str or not 1 <= len(body['key']) <= 200:
            raise ValueError('Неверная карточка')
        if source == 'job':
            if type(body['job_id']) is not str or not re.fullmatch('[a-f0-9]{32}', body['job_id']):
                raise ValueError('Неверное задание')
            rows = self.store.get(body['job_id'])['results']
        elif source == 'leads':
            rows = self.store.leads()
        else:
            rows = self.store.base.snapshot()['rows']
        record = next((r for r in rows if r.get('key') == body['key']), None)
        if record is None:
            raise KeyError('Карточка не найдена')
        phone = normalize_phone(body['phone'])
        numbers = set()
        for value in record.get('phones', []):
            try:
                numbers.add(normalize_phone(value))
            except ValueError:
                pass
        if phone not in numbers:
            raise ValueError('Номер не принадлежит выбранной сохранённой карточке')
        return phone

    def check(self, body, *, timeout=None):
        """Optional caller budget bounds the worker; manual calls retain 35s."""
        phone = self._target(body)
        if timeout is not None and (not isinstance(timeout, (int, float)) or
                                    not math.isfinite(timeout) or timeout <= 0):
            return sanitize_result({'status': 'unavailable', 'reason': 'timeout'}, phone)
        if not self.gate.acquire(blocking=False):
            return sanitize_result({'status': 'unavailable', 'reason': 'rate_limited', 'retry_after': 3}, phone)
        try:
            now = self.clock()
            cached = self.cache.get(phone)
            if cached and now - cached[0] < 300:
                return copy.deepcopy(cached[1]) | {'cached': True}
            if now < self.next_query:
                return sanitize_result({'status': 'unavailable', 'reason': 'rate_limited',
                                        'retry_after': max(1, math.ceil(self.next_query - now))}, phone)
            self.next_query = now + 3
            try:
                if self.adapter:
                    raw = self.adapter('telegram', phone)
                elif timeout is None:
                    raw = _run_probe('telegram', phone)
                else:
                    raw = _run_probe('telegram', phone, timeout=timeout)
            except Exception:
                raw = {'status': 'unavailable', 'reason': 'probe_failed'}
            result = sanitize_result(raw, phone)
            if result['reason'] == 'rate_limited' and result['retry_after']:
                self.next_query = max(self.next_query, self.clock() + result['retry_after'])
            if result['status'] == 'confirmed':
                self.cache[phone] = (self.clock(), copy.deepcopy(result))
                if len(self.cache) > 500:
                    self.cache.pop(next(iter(self.cache)))
            return result
        finally:
            self.gate.release()


def sanitize_result(raw, phone):
    allowed = {'status', 'reason', 'actor_id', 'account_id', 'username', 'retry_after'}
    if type(raw) is not dict or set(raw) - allowed:
        raw = {}
    reason = raw.get('reason')
    if type(reason) is not str:
        reason = ''
    confirmed = (raw.get('status') == 'confirmed' and reason == 'resolved_phone' and
                 raw.get('actor_id') == 8894359133 and type(raw.get('account_id')) is int and
                 raw['account_id'] > 0)
    not_found = (raw.get('status') == 'not_found' and reason == 'not_resolved_or_private' and
                 raw.get('actor_id') == 8894359133)
    unavailable = {'timeout', 'rate_limited', 'identity_mismatch', 'not_authorized',
                   'session_unavailable', 'credentials_unavailable', 'network_unavailable',
                   'probe_failed', 'provider_rejected', 'invalid_phone'}
    if confirmed:
        status, reason = 'confirmed', 'resolved_phone'
    elif not_found:
        status, reason = 'not_found', 'not_resolved_or_private'
    else:
        status = 'unavailable'
        reason = reason if raw.get('status') == 'unavailable' and reason in unavailable else 'invalid_probe_response'
    username = raw.get('username') if confirmed else None
    if type(username) is not str or not re.fullmatch('[A-Za-z][A-Za-z0-9_]{4,31}', username):
        username = None
    retry = raw.get('retry_after')
    return dict(provider='telegram', phone=phone, status=status, reason=reason,
                exists=True if confirmed else None, company_identity_verified=False,
                checked_at=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                url=('https://t.me/' + username if username else 'https://t.me/+' + phone[1:]) if confirmed else None,
                outbound_allowed=False, messages_sent=0, contacts_imported=0, cached=False,
                retry_after=retry if type(retry) is int and 1 <= retry <= 2147483647 and reason == 'rate_limited' else None)


def normalize_phone(value):
    """Require an international number; do not guess country or missing digits."""
    if type(value) is not str or not re.fullmatch(r'\+[0-9 ()-]{7,40}', value):
        raise ValueError('Нужен полный международный номер с + и кодом страны')
    phone = re.sub(r'[ ()-]', '', value)
    if not re.fullmatch(r'\+[1-9][0-9]{6,14}', phone):
        raise ValueError('Некорректный международный номер')
    return phone


def _run_probe(provider, phone, *, timeout=35):
    import communications as comm
    phone = normalize_phone(phone)
    if provider != 'telegram':
        raise ValueError('Провайдер не поддерживается')
    env = {key: value for key, value in os.environ.items()
           if key.upper() not in ('PYTHONPATH', 'PYTHONSTARTUP', 'PYTHONINSPECT')}
    try:
        done = subprocess.run([str(comm._INTERPRETER), '-E', '-s', '-B', str(Path(__file__).resolve()),
                               '--registration-worker'],
                              input=json.dumps({'provider': provider, 'phone': phone}).encode(),
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=min(35, timeout), env=env, check=False)
        if done.returncode != 0 or len(done.stdout) > 8192:
            return {'status': 'unavailable', 'reason': 'probe_failed'}
        return json.loads(done.stdout)
    except subprocess.TimeoutExpired:
        return {'status': 'unavailable', 'reason': 'timeout'}
    except (OSError, ValueError, TypeError):
        return {'status': 'unavailable', 'reason': 'probe_failed'}


async def _telegram_probe(phone):
    import communications as comm
    try:
        dc, address, port, key = comm._session_state(comm._SESSION)
    except Exception:
        return {'status': 'unavailable', 'reason': 'session_unavailable'}
    try:
        api_id, api_hash = comm._credential_literals(comm._CREDENTIALS)
    except Exception:
        return {'status': 'unavailable', 'reason': 'credentials_unavailable'}
    from telethon import TelegramClient, errors, functions
    from telethon.crypto import AuthKey
    from telethon.sessions import MemorySession
    memory = MemorySession()
    memory.set_dc(dc, address, port)
    memory.auth_key = AuthKey(key)
    ipv6 = ipaddress.ip_address(address).version == 6
    local = comm._warp_address() if ipv6 else None
    client = TelegramClient(memory, api_id, api_hash, use_ipv6=ipv6, local_addr=local,
                            receive_updates=False, catch_up=False, timeout=6,
                            request_retries=0, connection_retries=0, auto_reconnect=False,
                            flood_sleep_threshold=0)
    try:
        await client.connect()
        me = await client.get_me()
        if me is None:
            return {'status': 'unavailable', 'reason': 'not_authorized'}
        if not comm._identity_matches(me):
            return {'status': 'unavailable', 'reason': 'identity_mismatch'}
        result = await client(functions.contacts.ResolvePhoneRequest(phone=phone))
        user_id = getattr(result.peer, 'user_id', None)
        user = next((u for u in result.users if u.id == user_id), None)
        if user is None or getattr(user, 'deleted', False) or getattr(user, 'bot', False):
            return {'status': 'unavailable', 'reason': 'provider_rejected'}
        returned_phone = getattr(user, 'phone', None)
        if returned_phone and normalize_phone('+' + returned_phone.lstrip('+')) != phone:
            return {'status': 'unavailable', 'reason': 'provider_rejected'}
        return {'status': 'confirmed', 'reason': 'resolved_phone', 'actor_id': me.id,
                'account_id': user.id, 'username': getattr(user, 'username', None)}
    except errors.PhoneNotOccupiedError:
        return {'status': 'not_found', 'reason': 'not_resolved_or_private', 'actor_id': comm._APPROVED_ID}
    except errors.FloodWaitError as exc:
        return {'status': 'unavailable', 'reason': 'rate_limited',
                'retry_after': max(1, int(exc.seconds))}
    except errors.PhoneNumberInvalidError:
        return {'status': 'unavailable', 'reason': 'invalid_phone'}
    except errors.UnauthorizedError:
        return {'status': 'unavailable', 'reason': 'not_authorized'}
    except errors.RPCError:
        return {'status': 'unavailable', 'reason': 'provider_rejected'}
    except (OSError, ConnectionError):
        return {'status': 'unavailable', 'reason': 'network_unavailable'}
    finally:
        try:
            await asyncio.wait_for(client.disconnect(), timeout=3)
        except Exception:
            pass


def _worker():
    logging.disable(logging.CRITICAL)
    try:
        body = json.loads(sys.stdin.buffer.read(2049))
        if type(body) is not dict or set(body) != {'provider', 'phone'} or body['provider'] != 'telegram':
            raise ValueError('Invalid request')
        phone = normalize_phone(body['phone'])
        return asyncio.run(asyncio.wait_for(_telegram_probe(phone), timeout=28))
    except (TimeoutError, subprocess.TimeoutExpired):
        return {'status': 'unavailable', 'reason': 'timeout'}
    except Exception:
        return {'status': 'unavailable', 'reason': 'probe_failed'}


if __name__ == '__main__':
    if sys.argv[1:] != ['--registration-worker']:
        raise SystemExit('Only explicit registration worker mode is supported')
    print(json.dumps(_worker(), ensure_ascii=True, allow_nan=False))
