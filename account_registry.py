"""Persistent account slots. Metadata only; never starts providers on discovery."""
import json
import os
from pathlib import Path
import re
import threading
import uuid

PROVIDERS = ('telegram', 'whatsapp', 'email', 'vk')
DEFAULT_IDS = {p: uuid.uuid5(uuid.NAMESPACE_URL, 'repustar:legacy:'+p).hex for p in PROVIDERS}

class AccountRevisionConflict(ValueError):
    pass

class AccountRegistry:
    def __init__(self, root=None, *, factory=None, include_legacy=True):
        self.root = Path(root or Path(__file__).resolve().parent / '.private' / 'account-connections')
        self._factory = factory or self._make
        self._lock = threading.RLock()
        self._services = {}
        self._caches = {}
        self._rows = []
        from account_cache import safe_path
        path = safe_path(self.root / 'accounts.json')
        if path.exists():
            rows = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(rows, list): raise ValueError('Invalid account metadata')
            seen = set()
            for row in rows:
                self._validate(row['provider'], row['id'])
                key = (row['provider'],row['id'])
                if key in seen: raise ValueError('Duplicate account')
                seen.add(key)
                record=dict(provider=row['provider'],id=row['id'],label=self._label(row.get('label','')))
                revision=row.get('revision',0)
                if type(revision) is not int or revision<0: raise ValueError('Invalid revision')
                if revision: record['revision']=revision
                if row.get('deleted') is True: record['deleted']=True
                self._rows.append(record)
        if include_legacy:
            for provider in PROVIDERS:
                if provider == 'vk':
                    continue  # No implicit account or browser profile on GET.
                if not any(r['provider']==provider and r['id']==DEFAULT_IDS[provider] for r in self._rows):
                    self._rows.insert(0, dict(provider=provider,id=DEFAULT_IDS[provider],label=''))

    @staticmethod
    def _validate(provider, ident=None):
        if provider not in PROVIDERS: raise ValueError('Unknown provider')
        if ident is not None and (not isinstance(ident,str) or not re.fullmatch('[a-f0-9]{32}',ident)):
            raise ValueError('Invalid account id')

    @staticmethod
    def _label(value):
        if not isinstance(value,str) or len(value)>100 or any(ord(c)<32 for c in value): raise ValueError('Invalid label')
        return value

    def _make(self, provider, ident, path):
        if provider == 'vk':
            from account_vk import VKConnector
            return VKConnector(path)
        if ident == DEFAULT_IDS[provider] and provider != 'email':
            return __import__('account_'+provider)
        if provider == 'telegram':
            from account_telegram import AccountTelegram
            return AccountTelegram(session_dir=path)
        if provider == 'whatsapp':
            from account_whatsapp import WhatsAppConnector
            return WhatsAppConnector(profile=path)
        from account_email_connection import EmailConnectionConnector
        return EmailConnectionConnector(path)

    def service(self, provider, ident):
        self._validate(provider, ident)
        with self._lock:
            if not any(r['provider']==provider and r['id']==ident and not r.get('deleted') for r in self._rows): raise KeyError(ident)
            key=(provider,ident)
            if key not in self._services:
                from account_cache import safe_path
                slot=safe_path(self.root/provider/ident)
                self._services[key]=self._factory(provider,ident,slot)
            return self._services[key]

    def snapshot(self, provider, ident):
        with self._lock:
            state=dict(self.service(provider,ident).status())
            row=next(r for r in self._rows if r['provider']==provider and r['id']==ident)
            state.update(id=ident,provider=provider,label=row['label'],revision=row.get('revision',0),outbound_allowed=False)
            avatar=getattr(self.service(provider,ident),'avatar',None)
            image=avatar() if callable(avatar) else None
            return self._cache(provider,ident).decorate(state,image)

    def _cache(self, provider, ident):
        from account_cache import OwnProfileCache
        key=(provider,ident)
        if key not in self._caches:
            self._caches[key]=OwnProfileCache(self.root/provider/ident)
        return self._caches[key]

    def avatar(self, provider, ident):
        with self._lock:
            self.snapshot(provider,ident)
            return self._cache(provider,ident).avatar()

    def accounts(self, provider):
        self._validate(provider)
        with self._lock:
            return [self.snapshot(provider,r['id']) for r in self._rows if r['provider']==provider and not r.get('deleted')]

    def create(self, provider, label=''):
        self._validate(provider)
        label=self._label(label)
        with self._lock:
            if len(self._rows)>=300: raise ValueError('Account slot limit reached')
            row=dict(provider=provider,id=uuid.uuid4().hex,label=label)
            self._rows.append(row)
            try:
                self._save()
            except BaseException:
                self._rows.remove(row)
                raise
            return self.snapshot(provider,row['id'])

    def _save(self):
        from account_cache import atomic_write
        atomic_write(self.root/'accounts.json',json.dumps(self._rows,ensure_ascii=True).encode('utf-8'))

    def update_label(self, provider, ident, label, *, expected_revision):
        self._validate(provider,ident)
        label=self._label(label)
        if type(expected_revision) is not int or expected_revision<0: raise ValueError('Invalid revision')
        with self._lock:
            self.service(provider,ident)
            row=next(r for r in self._rows if r['provider']==provider and r['id']==ident)
            if row.get('revision',0)!=expected_revision: raise AccountRevisionConflict('Account revision conflict')
            old=dict(row)
            row.update(label=label,revision=expected_revision+1)
            try: self._save()
            except BaseException:
                row.clear(); row.update(old)
                raise
            return self.snapshot(provider,ident)

    def delete(self, provider, ident):
        """Forget one slot, archive its fixed local directory; never remote logout.

        Tombstones intentionally survive reload so implicit legacy slots stay gone.
        A busy browser must release its profile before any archive move is allowed.
        No filesystem path is accepted from HTTP or account metadata.
        """
        self._validate(provider,ident)
        with self._lock:
            service=self.service(provider,ident)
            service.cancel()
            wait=getattr(service,'wait_closed',None)
            if callable(wait) and wait(5) is False:
                raise ValueError('Подключение ещё останавливается. Повторите удаление через несколько секунд.')
            source=self.root/provider/ident
            if ident==DEFAULT_IDS[provider] and self._factory==self._make:
                if provider=='telegram': source=Path(__file__).resolve().parent/'.private'/'account-telegram'
                elif provider=='whatsapp':
                    from account_whatsapp import _PROFILE
                    source=Path(_PROFILE)
            # Refuse symlinks/junctions (including ancestor redirection), never
            # follow user-created links into an unrelated session directory.
            def safe(path):
                for part in (path,*path.parents):
                    try: attributes=getattr(os.lstat(part),'st_file_attributes',0)
                    except FileNotFoundError: attributes=0
                    if attributes & 0x400 or part.is_symlink() or getattr(part,'is_junction',lambda:False)():
                        raise ValueError('Session archive path is redirected')
            safe(source); safe(self.root/'archive')
            target=self.root/'archive'/(provider+'-'+ident+'-'+uuid.uuid4().hex)
            moved=False
            if source.exists():
                target.parent.mkdir(parents=True,exist_ok=True)
                source.rename(target); moved=True
            row=next(r for r in self._rows if r['provider']==provider and r['id']==ident)
            row['deleted']=True
            try: self._save()
            except BaseException:
                row.pop('deleted',None)
                if moved: target.rename(source)
                raise
            self._services.pop((provider,ident),None)
            return dict(id=ident,provider=provider,deleted=True,outbound_allowed=False)

    def cancel(self):
        with self._lock:
            services=list(self._services.values())
        for service in services: service.cancel()

    def close(self, timeout=90):
        """Cancel all first, then await new VK native workers outside our lock."""
        import time
        with self._lock:
            services=list(self._services.items())
        incomplete=False
        for (provider,_),service in services:
            try:service.cancel()
            except Exception:
                if provider=='vk':incomplete=True
        deadline=time.monotonic()+timeout
        for (provider,_),service in services:
            if provider!='vk':continue
            try:
                if not service.wait_closed(max(0,deadline-time.monotonic())):incomplete=True
            except Exception:incomplete=True
        if incomplete:raise RuntimeError('VK browser cleanup incomplete')
