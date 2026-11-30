"""Isolated, opt-in connection probes; no messaging or HTTP routes.

Integration: connection_status() is passive and returns an in-memory snapshot.
check_connections(provider='all', timeout_seconds=40) explicitly probes own-account
status. Wrap it in the panel's existing same-origin/CSRF protected explicit POST,
not an automatic GET/page-load check. No path/command/credential input is accepted.
No installed dependencies in the host process; only the fixed existing Telegram
interpreter imports Telethon. WhatsApp is never launched or navigated. A reachable
CDP endpoint alone does NOT establish account identity or readiness.
"""
import ast
import asyncio
import copy
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import threading
import time
from datetime import datetime, timezone
from contextlib import closing
from urllib.request import ProxyHandler, build_opener

_BASE = Path('C:/Users/coolf/tguserbot')
_SESSION = _BASE / 'repustar_sales_retry.session'
_CREDENTIALS = _BASE / 'tt_check.py'
_INTERPRETER = _BASE / '.venv144/Scripts/python.exe'
_WA_PROFILE = 'C:/Users/coolf/AppData/Local/repustar-whatsapp-browser'
_APPROVED_ID = 8894359133
_APPROVED_USERNAME = 'repustar'
# Private comparison only; never included in responses, exceptions, or logs.
_APPROVED_PHONE = '79951540146'
_PROVIDERS = ('telegram', 'whatsapp')
_REASONS = frozenset(('not_checked', 'identity_verified', 'identity_mismatch',
    'not_authorized', 'session_unavailable', 'credentials_unavailable',
    'network_unavailable', 'browser_not_running', 'debugging_unavailable',
    'identity_unavailable', 'timeout', 'probe_failed', 'invalid_probe_response'))
_lock = threading.Lock()
_cache_lock = threading.Lock()


def _stamp():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _result(provider, reason, checked_at=None):
    if provider not in _PROVIDERS or reason not in _REASONS:
        raise ValueError('Invalid status')
    return dict(provider=provider, state='verified' if reason == 'identity_verified' else
                ('unchecked' if reason == 'not_checked' else 'blocked'),
                reason=reason, identity_verified=reason == 'identity_verified',
                checked_at=checked_at, outbound_allowed=False,
                conversations_allowed=False)


_cache = {p: _result(p, 'not_checked') for p in _PROVIDERS}


def connection_status():
    """Pure snapshot: no files, network, account imports, or subprocesses."""
    with _cache_lock:
        return dict(mode='status_only', outbound_allowed=False,
                    conversations_allowed=False, providers=copy.deepcopy(_cache))


def _validate(provider, timeout_seconds):
    if type(provider) is not str or provider not in (*_PROVIDERS, 'all'):
        raise ValueError('Unsupported provider')
    if type(timeout_seconds) is not int or not 5 <= timeout_seconds <= 60:
        raise ValueError('timeout_seconds must be an integer from 5 to 60')


def _sanitize(provider, raw):
    # Reconstruct, never forward worker fields (including paths, phones, errors).
    if type(raw) is not dict or raw.get('provider') != provider:
        return _result(provider, 'invalid_probe_response', _stamp())
    reason = raw.get('reason')
    if type(reason) is not str or reason not in _REASONS or reason == 'not_checked':
        reason = 'invalid_probe_response'
    if provider != 'telegram' and reason == 'identity_verified':
        reason = 'invalid_probe_response'
    return _result(provider, reason, _stamp())


def _run_probe(provider, seconds):
    interpreter = str(_INTERPRETER) if provider == 'telegram' else os.sys.executable
    env = {k: v for k, v in os.environ.items()
           if k.upper() not in ('PYTHONPATH', 'PYTHONSTARTUP', 'PYTHONINSPECT')}
    try:
        done = subprocess.run([interpreter, '-I', '-B', str(Path(__file__).resolve()),
                               '--probe', provider], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=seconds, env=env, check=False)
        if done.returncode != 0 or len(done.stdout) > 4096:
            return _result(provider, 'probe_failed', _stamp())
        return _sanitize(provider, json.loads(done.stdout))
    except subprocess.TimeoutExpired:
        return _result(provider, 'timeout', _stamp())
    except (OSError, ValueError, TypeError):
        return _result(provider, 'probe_failed', _stamp())


def check_connections(provider='all', timeout_seconds=40):
    """Explicit bounded own-status check. No background worker or persisted state.

    Total subprocess wait budget is shared by selected providers (max 60 s).
    Concurrent checks fail with RuntimeError rather than duplicate account use.
    Returns the same sanitized shape as connection_status().
    """
    _validate(provider, timeout_seconds)
    if not _lock.acquire(blocking=False):
        raise RuntimeError('Connection check already running')
    try:
        deadline = time.monotonic() + timeout_seconds
        for name in _PROVIDERS if provider == 'all' else (provider,):
            remaining = deadline - time.monotonic()
            value = (_run_probe(name, remaining) if remaining > 0 else
                     _result(name, 'timeout', _stamp()))
            with _cache_lock:
                _cache[name] = value
        return connection_status()
    finally:
        _lock.release()


def require_messaging_permission(*args, **kwargs):
    """Fail closed regardless of identity, peer, allowlist, or caller flags."""
    raise PermissionError('Messaging and conversation access are not authorized')


def _credential_literals(path):
    # Do not execute/import the existing helper: it may perform unrelated actions.
    if path.stat().st_size > 262144:
        raise ValueError('Invalid credential source')
    tree = ast.parse(path.read_text(encoding='utf-8-sig'))
    values = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in ('API_ID', 'API_HASH'):
                    values[target.id] = node.value.value
    if type(values.get('API_ID')) is not int or values['API_ID'] <= 0 or \
       type(values.get('API_HASH')) is not str or not re.fullmatch(r'[a-fA-F0-9]{32}', values['API_HASH']):
        raise ValueError('Invalid credential source')
    return values['API_ID'], values['API_HASH']


def _session_state(path):
    # mode=ro forbids writes and creation; no SQLiteSession or entity-table reads.
    with sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=2) as db:
        db.execute('PRAGMA query_only=ON')
        rows = db.execute('SELECT dc_id,server_address,port,auth_key FROM sessions LIMIT 2').fetchall()
    if len(rows) != 1:
        raise ValueError('Invalid session')
    dc, address, port, key = rows[0]
    if type(dc) is not int or not 1 <= dc <= 5 or type(port) is not int or port != 443 or \
       type(address) is not str or type(key) is not bytes or len(key) != 256:
        raise ValueError('Invalid session')
    ipaddress.ip_address(address)
    return dc, address, port, key


def _powershell(script):
    done = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script],
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=7, check=False)
    if done.returncode != 0 or len(done.stdout) > 65536:
        raise ValueError('Discovery unavailable')
    return json.loads(done.stdout.decode('utf-8-sig').strip() or '[]')


def _warp_address():
    rows = _powershell('Get-NetIPAddress -AddressFamily IPv6 -ErrorAction Stop | '
        'Where-Object { $_.IPAddress -like "2606:4700:*" -and $_.AddressState -eq "Preferred" } | '
        'Select-Object -ExpandProperty IPAddress | ConvertTo-Json -Compress')
    for value in rows if isinstance(rows, list) else [rows]:
        if isinstance(value, str) and ipaddress.ip_address(value).version == 6 and value.startswith('2606:4700:'):
            return value
    return None


def _identity_matches(me):
    return bool(me is not None and getattr(me, 'id', None) == _APPROVED_ID and
                getattr(me, 'username', None) == _APPROVED_USERNAME and
                getattr(me, 'phone', None) == _APPROVED_PHONE and
                not getattr(me, 'bot', True))


async def _telegram_check():
    try:
        state = _session_state(_SESSION)
    except Exception:
        return 'session_unavailable'
    try:
        api_id, api_hash = _credential_literals(_CREDENTIALS)
    except Exception:
        return 'credentials_unavailable'
    from telethon import TelegramClient
    from telethon.crypto import AuthKey
    from telethon.sessions import MemorySession
    dc, address, port, key = state
    memory = MemorySession()
    memory.set_dc(dc, address, port)  # Preserve persisted DC/address, never force migration.
    memory.auth_key = AuthKey(key)
    ipv6 = ipaddress.ip_address(address).version == 6
    local = _warp_address() if ipv6 else None
    client = TelegramClient(memory, api_id, api_hash, use_ipv6=ipv6, local_addr=local,
                            receive_updates=False, catch_up=False, timeout=5,
                            request_retries=0, connection_retries=0, retry_delay=0,
                            auto_reconnect=False, flood_sleep_threshold=0)
    try:
        await client.connect()  # Never start(), sign_in(), QR, dialogs, or history.
        me = await client.get_me()
        if me is None:
            return 'not_authorized'
        return 'identity_verified' if _identity_matches(me) else 'identity_mismatch'
    finally:
        await asyncio.wait_for(client.disconnect(), timeout=3)


def _wa_process_ports():
    # Inspect only processes using this exact profile. Never launch/attach a generic browser.
    profile = _WA_PROFILE.replace('/', '\\').lower()
    script = ('Get-CimInstance Win32_Process -Filter "name = \'chrome.exe\' OR name = \'msedge.exe\'" | '
              'Select-Object CommandLine | ConvertTo-Json -Compress')
    rows = _powershell(script)
    rows = rows if isinstance(rows, list) else [rows]
    found, ports = False, set()
    for row in rows:
        cmd = row.get('CommandLine') if isinstance(row, dict) else None
        if not isinstance(cmd, str):
            continue
        # Parse exact --user-data-dir argument, not a substring in some unrelated flag.
        match = re.search(r'--user-data-dir(?:=|\s+)(?:"([^"]+)"|([^\s"]+))', cmd)
        if not match or (match.group(1) or match.group(2)).replace('/', '\\').rstrip('\\').lower() != profile:
            continue
        found = True
        match = re.search(r'--remote-debugging-port(?:=|\s+)(\d+)(?:\s|$)', cmd)
        if match and 1 <= int(match.group(1)) <= 65535:
            ports.add(int(match.group(1)))
    return found, sorted(ports)[:4]


def _whatsapp_check():
    found, ports = _wa_process_ports()
    if not found:
        return 'browser_not_running'
    if not ports:
        return 'debugging_unavailable'
    opener = build_opener(ProxyHandler({}))
    # Never fetch a target list, chat DOM, title, storage, cookies, or QR.
    # CDP metadata cannot prove own-account status: fail closed even when reachable.
    for port in ports:
        try:
            with opener.open('http://127.0.0.1:%d/json/version' % port, timeout=2) as response:
                if response.status == 200 and len(response.read(8193)) <= 8192:
                    return 'identity_unavailable'
        except Exception:
            pass
    return 'debugging_unavailable'


def _worker(provider):
    logging.disable(logging.CRITICAL)
    try:
        if provider == 'telegram':
            reason = asyncio.run(asyncio.wait_for(_telegram_check(), timeout=25))
        else:
            reason = _whatsapp_check()
    except (TimeoutError, subprocess.TimeoutExpired):
        reason = 'timeout'
    except Exception:
        reason = 'probe_failed'
    return _result(provider, reason)


if __name__ == '__main__':
    if len(os.sys.argv) == 3 and os.sys.argv[1] == '--probe' and os.sys.argv[2] in _PROVIDERS:
        print(json.dumps(_worker(os.sys.argv[2]), ensure_ascii=True))
    else:
        raise SystemExit('Only fixed status probes are supported')
