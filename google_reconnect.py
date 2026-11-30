"""One-off Google reconnect: original scopes, loopback callback, no secrets in logs."""
import json
import logging
import os
from pathlib import Path
import tempfile
from urllib.parse import quote
from urllib.request import Request, urlopen

HOME = Path('C:/Users/coolf/AppData/Local/hermes')
ROOT = Path(__file__).resolve().parent
STATUS = ROOT / 'evidence/google-reconnect-status.json'
SHEET_ID = '1I4oH--n_9C-cmNB6JjOnvFwc6ViutCV6NDfk330eS6U'


def status(phase, **fields):
    STATUS.parent.mkdir(parents=True, exist_ok=True)
    STATUS.write_text(json.dumps({'phase':phase, **fields}, ensure_ascii=False, indent=2), encoding='utf-8')
    print('GOOGLE_RECONNECT ' + phase, flush=True)


def verify(creds):
    query = quote("'Заказчики'!A1:N1", safe='')
    url = 'https://sheets.googleapis.com/v4/spreadsheets/' + SHEET_ID + '/values/' + query
    request = Request(url, headers={'Authorization':'Bearer '+creds.token})
    with urlopen(request, timeout=20) as response:
        rows = json.load(response).get('values', [])
    if not rows or 'Название' not in rows[0]:
        raise RuntimeError('Expected lead-sheet headers unavailable')
    return True


def seal_backup(raw, path):
    import ctypes
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_ubyte))]
    buffer = ctypes.create_string_buffer(raw)
    source = Blob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    target = Blob()
    crypt = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    crypt.CryptProtectData.argtypes = [ctypes.POINTER(Blob), wintypes.LPCWSTR, ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    crypt.CryptProtectData.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if not crypt.CryptProtectData(ctypes.byref(source), 'Google reconnect rollback', None, None, None, 1, ctypes.byref(target)):
        raise OSError('DPAPI backup failed')
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(ctypes.string_at(target.data, target.size))
    finally:
        kernel.LocalFree(ctypes.cast(target.data, ctypes.c_void_p))


def reconnect(home=HOME, flow_factory=None, verifier=verify, sealer=seal_backup):
    from google_auth_oauthlib.flow import InstalledAppFlow
    token = Path(home) / 'google_token.json'
    client = Path(home) / 'google_client_secret.json'
    old_raw = token.read_bytes()
    old = json.loads(old_raw)
    config = json.loads(client.read_text(encoding='utf-8'))
    if 'installed' not in config or config['installed'].get('client_id') != old.get('client_id'):
        raise ValueError('Original installed OAuth client required')
    scopes = old.get('scopes') or old.get('scope')
    if isinstance(scopes, str):
        scopes = scopes.split()
    if not isinstance(scopes, list) or not scopes:
        raise ValueError('Original scopes missing; no permission expansion')
    factory = flow_factory or InstalledAppFlow.from_client_config
    flow = factory(config, scopes=list(scopes), autogenerate_code_verifier=True)
    logging.disable(logging.CRITICAL)
    original_authorization_url = flow.authorization_url
    def capture_authorization_url(**kwargs):
        url, state = original_authorization_url(**kwargs)
        target = ROOT / '.private/google-auth-url.txt'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(url, encoding='utf-8')
        return url, state
    flow.authorization_url = capture_authorization_url
    status('waiting_for_user')
    creds = flow.run_local_server(host='127.0.0.1', bind_addr='127.0.0.1', port=0,
        authorization_prompt_message=None, open_browser=True, timeout_seconds=600,
        success_message='Confirmation received. You can close this window. Hermes is verifying spreadsheet access.',
        prompt='consent', access_type='offline')
    status('verifying_sheet')
    verifier(creds)
    if not creds.refresh_token:
        raise RuntimeError('Persistent authorization not granted')
    backup = ROOT / '.private/google-token-before-reconnect.dpapi'
    sealer(old_raw, backup)
    new = json.loads(creds.to_json())
    new['type'] = 'authorized_user'
    new['scopes'] = scopes
    fd, temporary = tempfile.mkstemp(prefix='google-token-', suffix='.tmp', dir=home)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as output:
            json.dump(new, output, indent=2)
        os.replace(temporary, token)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    status('ready', sheet_verified=True, scope_expansion=False)


if __name__ == '__main__':
    try:
        reconnect()
    except Exception as error:
        status('failed', error_class=type(error).__name__)
        raise SystemExit(1)
