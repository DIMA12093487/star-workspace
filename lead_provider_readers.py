"""Server-only read adapters for saved selected-lead endpoints.

Contract: resolve(provider, account_id, endpoint) -> provider/account_id/endpoint/
peer_id/self_id. Caller MUST check endpoint is on the saved lead BEFORE resolve,
require explicit scoped approval and persist peer_id + endpoint in ThreadStore.
read(binding) accepts that SERVER-LOADED binding, never raw HTTP peer input, and
returns {messages, coverage}. Peer IDs embed self identity; both are rechecked.
No background jobs, sends or WhatsApp capability. Bounded email remains partial.

All operations hold registry and provider ownership locks, reject running auth,
and Telegram additionally uses the auth worker's cross-process login.lock.
This deliberately serializes account registry operations during bounded reads.
"""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import subprocess
import threading
import time
from account_registry import DEFAULT_IDS
from account_cache import safe_path
from lead_email_reader import email_address, read_email
from lead_telegram_read_worker import public_username

_GUARD=threading.Lock()
_SLOTS={}
_COOLDOWNS={}

class ProviderReadError(ValueError):
    def __init__(self,code,retry_after=None):
        super().__init__(code); self.code=code; self.retry_after=retry_after

class LeadProviderReaders:
    def __init__(self,registry,*,runner=None,imap_factory=None):
        self.registry=registry; self.runner=runner or subprocess.run; self.imap_factory=imap_factory

    def resolve(self,provider,account_id,endpoint):
        result=self._perform(provider,account_id,endpoint,None)
        # Persist exactly the approved published endpoint. Canonicalization is
        # internal to each RPC, not a replacement for the saved lead membership.
        result['endpoint']=endpoint
        return result

    def read(self,binding):
        result=self._perform(binding['provider'],binding['account_id'],binding['endpoint'],binding['peer_id'])
        return dict(messages=result['messages'],coverage=result['coverage'])

    def _perform(self,provider,ident,endpoint,expected):
        if provider not in ('telegram','email'): raise ProviderReadError('provider_read_unavailable')
        self.registry._validate(provider,ident)
        endpoint='https://t.me/'+public_username(endpoint) if provider=='telegram' else email_address(endpoint)
        key=(str(self.registry.root.absolute()),provider,ident)
        with _GUARD: lock=_SLOTS.setdefault(key,threading.Lock())
        if not lock.acquire(blocking=False): raise ProviderReadError('account_busy')
        try:
            retry=_COOLDOWNS.get(key,0)-time.monotonic()
            if retry>0: raise ProviderReadError('flood_wait',int(retry)+1)
            with ExitStack() as stack:
                stack.enter_context(self.registry._lock)
                service=self.registry.service(provider,ident)
                backend=getattr(service,'_backend',service)
                stack.enter_context(backend._lock)
                status=service.status()
                if status.get('phase') in ('starting','checking','qr_ready','password_required','browser_open','authorizing'): raise ProviderReadError('account_busy')
                proc=getattr(backend,'_proc',None)
                if proc is not None and proc.poll() is None: raise ProviderReadError('account_busy')
                manual=getattr(backend,'_manual',None)
                if manual is not None:
                    stack.enter_context(manual._lock)
                    thread=getattr(manual,'_thread',None)
                    if thread is not None and thread.is_alive(): raise ProviderReadError('account_busy')
                slot=self.registry.root/provider/ident
                if provider=='telegram':
                    if ident==DEFAULT_IDS['telegram']:
                        slot=Path(__file__).parent/'.private'/'account-telegram'
                    safe_path(slot/'panel.session')
                    if not (slot/'panel.session').is_file(): raise ProviderReadError('saved_session_unavailable')
                    payload=dict(action='read' if expected else 'resolve',endpoint=endpoint,session_dir=str(slot))
                    if expected: payload['peer_id']=expected
                    from account_telegram import _INTERPRETER
                    response=self.runner([str(_INTERPRETER),'-I','-B',str(Path(__file__).with_name('lead_telegram_read_worker.py'))],input=json.dumps(payload)+'\n',stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding='utf-8',timeout=45,env={k:v for k,v in os.environ.items() if k.upper() not in ('PYTHONPATH','PYTHONSTARTUP','PYTHONINSPECT')},creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                    if response.returncode or len(response.stdout)>8000000: raise ProviderReadError('telegram_read_unavailable')
                    result=json.loads(response.stdout)
                    if result.get('error'):
                        if result['error']=='flood_wait' and type(result.get('retry_after')) is int:
                            seconds=max(1,result['retry_after']); _COOLDOWNS[key]=time.monotonic()+seconds
                            raise ProviderReadError('flood_wait',seconds)
                        raise ProviderReadError('telegram_read_unavailable')
                    if result.get('endpoint')!=endpoint or not result.get('peer_id','').startswith('telegram:'+str(result.get('self_id'))+':'): raise ProviderReadError('binding_identity_changed')
                else:
                    if status.get('method')!='manual': raise ProviderReadError('manual_mailbox_credentials_required')
                    from account_credentials import CredentialStore
                    config=CredentialStore(slot).load()
                    try:
                        own=email_address(config['email']); peer=f'email:{own}:{endpoint}'
                        if status.get('identity_verified') is True and email_address(status.get('email'))!=own:
                            raise ProviderReadError('binding_identity_changed')
                        if expected and peer!=expected: raise ProviderReadError('binding_identity_changed')
                        result=read_email(config,endpoint,imap_factory=self.imap_factory,verify_only=not bool(expected))
                        result.update(peer_id=peer,self_id=own,endpoint=endpoint)
                    finally: config.clear()
                if expected and result.get('peer_id')!=expected: raise ProviderReadError('binding_identity_changed')
                result.update(provider=provider,account_id=ident)
                return result
        except ProviderReadError: raise
        except Exception: raise ProviderReadError('selected_read_unavailable') from None
        finally: lock.release()
