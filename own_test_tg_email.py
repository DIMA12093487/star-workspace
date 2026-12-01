"""Explicit own-test sends only. Parent owns durable claims and quarantine.

No login, retries, delivery claims or provider flags. Availability is passive.
Failures (including ambiguous acceptance) must never be retried automatically.
"""
from contextlib import contextmanager, ExitStack
from pathlib import Path
from types import MappingProxyType

from account_cache import safe_path
from account_registry import DEFAULT_IDS
from account_credentials import CredentialStore
from mailing_campaigns import required_email_subject, outbound_text, OutboundFailure

_BUSY={'starting','checking','qr_ready','password_required','browser_open','authorizing','waiting','verifying'}

class OwnTestAdapterError(ValueError):
    def __init__(self,code):
        super().__init__(code); self.code=code

class TelegramEmailTestAdapters:
    def __init__(self,registry,allowed_endpoints):
        if not isinstance(allowed_endpoints,dict) or any(k not in ('telegram','email') for k in allowed_endpoints):
            raise ValueError('Invalid approved endpoints')
        from lead_telegram_read_worker import public_username
        from lead_email_reader import email_address
        for channel,endpoint in allowed_endpoints.items():
            if channel=='telegram': public_username(endpoint)
            else: email_address(endpoint)
        self.registry=registry
        self.allowed_endpoints=MappingProxyType(dict(allowed_endpoints))

    @contextmanager
    def _account(self,channel,account_id,*,lock_timeout=0):
        if channel not in self.allowed_endpoints: raise OwnTestAdapterError('channel_not_approved')
        self.registry._validate(channel,account_id)
        with ExitStack() as stack:
            def lock(value):
                if not value.acquire(timeout=lock_timeout): raise OwnTestAdapterError('account_busy')
                stack.callback(value.release)
            lock(self.registry._lock)
            service=self.registry.service(channel,account_id)
            backend=getattr(service,'_backend',service)
            lock(backend._lock)
            for owner in (backend,getattr(backend,'_manual',None),getattr(backend,'_oauth',None)):
                if owner is None: continue
                if owner is not backend: lock(owner._lock)
                thread=getattr(owner,'_thread',None)
                if thread is not None and thread.is_alive(): raise OwnTestAdapterError('account_busy')
            status=service.status()
            proc=getattr(backend,'_proc',None)
            if status.get('phase') in _BUSY or (proc is not None and proc.poll() is None): raise OwnTestAdapterError('account_busy')
            slot=self.registry.root/channel/account_id
            if channel=='telegram':
                if account_id==DEFAULT_IDS['telegram']:
                    slot=Path(__file__).parent/'.private'/'account-telegram'
                if not safe_path(slot/'panel.session').is_file(): raise OwnTestAdapterError('saved_session_unavailable')
            else:
                if status.get('method')!='manual': raise OwnTestAdapterError('manual_mailbox_credentials_required')
                if not CredentialStore(slot).exists(): raise OwnTestAdapterError('saved_credentials_unavailable')
            field='user_id' if channel=='telegram' else 'email'
            if status.get('phase')=='disconnected':
                record=self.registry._cache(channel,account_id).record
                if (not isinstance(record,dict) or any(type(record.get(k)) not in (int,float) or not 0<record[k]<1e12
                        for k in ('last_verified','last_observed'))
                        or (status.get(field) is not None and status[field]!=record.get(field))):
                    raise OwnTestAdapterError('saved_sender_identity_required')
                # Expected local identity, never fresh provider verification.
                status=dict(status,**{field:record.get(field)})
            elif status.get('phase')!='connected' or status.get('identity_verified') is not True:
                raise OwnTestAdapterError('saved_sender_identity_required')
            if channel=='telegram':
                if type(status.get('user_id')) is not int or status['user_id']<=0:
                    raise OwnTestAdapterError('saved_sender_identity_required')
            else:
                from lead_email_reader import email_address
                try: email_address(status.get('email'))
                except ValueError: raise OwnTestAdapterError('saved_sender_identity_required') from None
                status=dict(status,_expected_email=status['email'])
            yield slot,status

    def available(self,channel,account_id):
        try:
            with self._account(channel,account_id,lock_timeout=0.5): pass
            return dict(ready=True,reason='ready')
        except OwnTestAdapterError as error: return dict(ready=False,reason=error.code)
        except Exception: return dict(ready=False,reason='account_unavailable')

    def send(self,channel,account_id,endpoint,text,*,subject=''):
        required_email_subject(channel,subject)
        outbound_text(channel,text)
        if channel not in self.allowed_endpoints or endpoint!=self.allowed_endpoints[channel]:
            raise OwnTestAdapterError('endpoint_not_approved')
        if not isinstance(text,str) or not text.strip() or len(text)>4096 or '\x00' in text:
            raise OwnTestAdapterError('invalid_text')
        evidence=dict(stage='preflight',error_code='preflight_failed',send_invoked=False)
        try:
            with self._account(channel,account_id) as (slot,status):
                receipt=self._email(slot,status,endpoint,text,subject=subject) if channel=='email' else self._telegram(slot,status,endpoint,text)
                evidence.update(stage='provider_receipt',error_code='adapter_failed',send_invoked=True,provider_accepted=True)
                return receipt
        except OutboundFailure: raise
        except Exception:
            raise OutboundFailure(evidence) from None

    def _telegram(self,slot,status,endpoint,text):
        import json
        import os
        import re
        import subprocess
        from account_telegram import _INTERPRETER
        payload=dict(session_dir=str(slot.absolute()),endpoint=endpoint,text=text,expected_self_id=status['user_id'])
        try:
            return self._telegram_dispatch(slot,status,endpoint,text,payload,_INTERPRETER)
        except Exception:
            # Worker may have called Send before timeout/invalid response; do not guess.
            raise OutboundFailure(dict(stage='provider_dispatch',error_code='provider_send_failed',send_invoked=None)) from None

    def _telegram_dispatch(self,slot,status,endpoint,text,payload,interpreter):
        import json, os, re, subprocess
        response=subprocess.run([str(interpreter),'-I','-B','-X','utf8',str(Path(__file__).with_name('own_test_telegram_worker.py'))],
            input=json.dumps(payload,ensure_ascii=False)+'\n',stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            text=True,encoding='utf-8',timeout=45,
            env={k:v for k,v in os.environ.items() if k.upper() not in ('PYTHONPATH','PYTHONSTARTUP','PYTHONINSPECT')},
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if response.returncode or len(response.stdout)>4096: raise OwnTestAdapterError('telegram_send_failed')
        result=json.loads(response.stdout)
        if (not isinstance(result,dict) or result.get('status')!='accepted' or result.get('self_id')!=str(status['user_id'])
                or not isinstance(result.get('provider_message_id'),str) or not re.fullmatch('[1-9][0-9]{0,19}',result['provider_message_id'])):
            raise OwnTestAdapterError('telegram_send_failed')
        return dict(status='accepted',provider_message_id=result['provider_message_id'])

    def _email(self,slot,status,endpoint,text,*,subject=''):
        import ssl
        import time
        from email.message import EmailMessage
        from email.utils import make_msgid
        from account_email import validate_config
        from account_email_transport import PinnedSMTPSSL, PinnedSMTP
        from lead_email_reader import email_address
        config=CredentialStore(slot).load()
        checked={}; smtp=None
        evidence=dict(stage='preflight',error_code='preflight_failed',send_invoked=False)
        deadline=time.monotonic()+40
        def check():
            if time.monotonic()>=deadline: raise OwnTestAdapterError('send_timeout')
        try:
            checked=validate_config(config)
            own=email_address(checked['email'])
            if checked['email']!=status.get('_expected_email'):
                raise OwnTestAdapterError('saved_sender_identity_required')
            message=EmailMessage()
            message['From']=own; message['To']=endpoint
            message['Subject']=subject
            message['Message-ID']=make_msgid(domain=own.rsplit('@',1)[1])
            message.set_content(text)
            tls=ssl.create_default_context(); check()
            if checked['smtp_port']==465:
                smtp=PinnedSMTPSSL(checked['smtp_host'],465,context=tls,timeout=8)
            else:
                smtp=PinnedSMTP(checked['smtp_host'],587,timeout=8)
                check(); smtp.ehlo(); check(); smtp.starttls(context=tls)
            check(); smtp.ehlo(); check()
            smtp.login(checked['email'],checked['password']); check()
            evidence.update(stage='provider_send',error_code='provider_send_failed',send_invoked=True)
            refused=smtp.send_message(message,from_addr=own,to_addrs=[endpoint])
            evidence.update(stage='provider_receipt',error_code='provider_receipt_unconfirmed')
            if type(refused) is not dict or refused: raise OwnTestAdapterError('smtp_acceptance_unknown')
            self._copy_to_sent(checked,message)
            # SMTP DATA acceptance is not delivery; never query the inbox.
            return dict(status='accepted',provider_message_id=str(message['Message-ID']))
        except Exception:
            raise OutboundFailure(evidence) from None
        finally:
            config.clear(); checked.clear()
            if smtp is not None:
                try: smtp.close()
                except Exception: pass

    def _copy_to_sent(self,checked,message):
        # SMTP-сервер сам не кладёт письмо в «Отправленные» — это делает почтовый клиент
        # (IMAP APPEND). Best effort: доставка уже состоялась, копия не может её отменить.
        import imaplib
        try:
            imap=imaplib.IMAP4_SSL(checked['imap_host'],checked['imap_port'],timeout=6)
            try:
                imap.login(checked['email'],checked['password'])
                folder=self._sent_folder(imap)
                if folder is None: return
                imap.append(folder,'\\Seen',None,message.as_bytes())
            finally:
                try: imap.logout()
                except Exception: pass
        except Exception: pass

    @staticmethod
    def _sent_folder(imap):
        import re
        try: typ,boxes=imap.list()
        except Exception: return None
        for line in boxes or []:
            raw=line if isinstance(line,bytes) else str(line).encode('utf-8','replace')
            if b'\\Sent' in raw:
                m=re.search(rb'"([^"]+)"\s*$',raw) or re.search(rb'\s([^"\s]+)\s*$',raw)
                return m.group(1) if m else None
        for candidate in (b'Sent',b'INBOX.Sent',b'&BB4EQgQ4BDQENw=='):
            try:
                typ,_=imap.select(candidate,readonly=True)
                if typ=='OK': return candidate
            except Exception: continue
        return None
