"""Explicit OAuth or manual authentication; passive status never opens mail.

OAuth identity receipts remain owned by EmailOAuthConnector. Manual credentials
are passed directly to EmailConnector; optional remember uses Windows DPAPI.
"""
import threading
import json
from pathlib import Path
from account_cache import safe_path, atomic_write

from account_email import EmailConnector, validate_config as validate_manual_config
from account_email_oauth import EmailOAuthConnector, validate_config as validate_oauth_config


def validate_config(value):
    """Require an explicit manual method; preserve the existing OAuth payload."""
    if isinstance(value, dict) and value.get('method') == 'manual':
        config = dict(value)
        config.pop('method')
        return dict(validate_manual_config(config), method='manual')
    return validate_oauth_config(value)


class EmailConnectionConnector:
    def __init__(self, slot, *, oauth=None, manual=None):
        self._oauth = oauth if oauth is not None else EmailOAuthConnector(slot)
        from account_credentials import CredentialStore
        self._manual = manual if manual is not None else EmailConnector(credential_store=CredentialStore(slot))
        self._method_path = Path(slot)/'connection-method.json'
        self._method = 'manual' if self._manual.status().get('configured') is True else 'oauth'
        # Method choice is metadata, not a credential or an auth receipt.
        try:
            path = safe_path(self._method_path)
            if path.stat().st_size <= 128:
                value = json.loads(path.read_text(encoding='utf-8'))
                if value == {'method':'manual'} and self._method != 'manual':
                    # A valid OAuth receipt takes precedence over ambiguous old metadata.
                    if self._oauth.status().get('configured') is not True: self._method = 'manual'
        except (OSError, ValueError, TypeError): pass
        self._lock = threading.RLock()

    def _decorate(self, snapshot):
        return dict(snapshot, method=self._method, manual_supported=True,
                    oauth_providers=self._oauth.status().get('oauth_providers', []),
                    outbound_allowed=False, conversations_allowed=False)

    def status(self):
        with self._lock:
            service = self._manual if self._method == 'manual' else self._oauth
            return self._decorate(service.status())

    def start(self, value):
        config = validate_config(value)
        method = config.pop('method', 'oauth')
        with self._lock:
            current = self._manual if self._method == 'manual' else self._oauth
            other = self._oauth if method == 'manual' else self._manual
            # A new slot is required to replace a connected identity. OAuth
            # cancel deliberately preserves its receipt; it is not a logout.
            if ((method != self._method and (current.status().get('phase') == 'connected' or current.status().get('configured') is True))
                    or other.status().get('phase') == 'connected' or other.status().get('configured') is True):
                raise ValueError('Для другого способа подключения создайте новый аккаунт.')
            other.cancel()
            # Completion may have raced with cancellation in the OAuth worker.
            if other.status().get('phase') == 'connected':
                raise ValueError('Для другого способа подключения создайте новый аккаунт.')
            atomic_write(self._method_path, json.dumps({'method':method}).encode('utf-8'))
            self._method = method
            service = self._manual if method == 'manual' else self._oauth
            return self._decorate(service.start(config))

    def cancel(self):
        with self._lock:
            try:
                self._manual.cancel()
            finally:
                self._oauth.cancel()
            return self.status()

    def recheck(self):
        with self._lock:
            if self._method!='manual': raise ValueError('OAuth identity receipt is not mailbox authorization')
            return self._decorate(self._manual.recheck())

    def qr_png(self):
        return None

    def avatar(self):
        return None
