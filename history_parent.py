"""STAGED ONLY. Server-owned account selector, no browser path/peer authority.
Integrate on a dedicated job thread, never the browser provider's owning thread.
This module does not import or instantiate live project services at import time.
"""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import subprocess
import threading
import time
from types import SimpleNamespace

APPROVED_SLOTS=frozenset(('59d835413c4547a2b5f53700164db114',
                          'cd10b5ea6cd34703abce3873075e6e96'))

def validate_result(result,*,account_id,expected_self_id=None,limit=100):
    """Whitelist at the child/storage boundary; never forward arbitrary JSON fields."""
    import re
    from datetime import datetime, timezone
    def invalid(): raise ValueError('invalid_history_result')
    if type(limit) is not int or not 1<=limit<=100: invalid()
    if account_id not in APPROVED_SLOTS or not isinstance(result,dict) or result.get('error'): invalid()
    self_id=result.get('self_id')
    if not isinstance(self_id,str) or not re.fullmatch('[1-9][0-9]{0,19}',self_id): invalid()
    if expected_self_id is not None and self_id!=str(expected_self_id): invalid()
    contacts=result.get('contacts'); coverage=result.get('coverage')
    if not isinstance(contacts,list) or len(contacts)>limit or not isinstance(coverage,dict): invalid()
    if coverage.get('complete') is not False or coverage.get('history_complete') is not False: invalid()
    scanned=coverage.get('dialogs_scanned',len(contacts)); requests=coverage.get('history_requests',0)
    if type(scanned) is not int or not len(contacts)<=scanned<=limit: invalid()
    if type(requests) is not int or not 0<=requests<=25: invalid()
    rows=[]; ids=set(); observed=0
    for row in contacts:
        if not isinstance(row,dict): invalid()
        ident=row.get('user_id'); username=row.get('username')
        if (not isinstance(ident,str) or not re.fullmatch('[1-9][0-9]{0,19}',ident)
            or ident==self_id or ident in ids or row.get('self_id')!=self_id
            or row.get('peer_id')!=f'telegram:{self_id}:user:{ident}'
            or (username is not None and (not isinstance(username,str) or not re.fullmatch('[A-Za-z][A-Za-z0-9_]{3,31}',username)))
            or row.get('endpoint')!=('https://t.me/'+username if username else None)
            or row.get('readable_by_selected_reader') is not bool(username)):
            invalid()
        state=row.get('outgoing_evidence'); outgoing=row.get('outgoing')
        if state=='observed':
            if not isinstance(outgoing,dict) or type(outgoing.get('message_id')) is not int or outgoing['message_id']<=0: invalid()
            if outgoing.get('source')!='messages.search.from_self': invalid()
            try: date=datetime.fromisoformat(outgoing['date'])
            except (KeyError,ValueError,TypeError): invalid()
            if date.tzinfo is None or date.utcoffset() is None or date>datetime.now(timezone.utc): invalid()
            outgoing=dict(message_id=outgoing['message_id'],date=date.astimezone(timezone.utc).isoformat(),source='messages.search.from_self')
            observed+=1
        elif state!='unknown' or outgoing is not None: invalid()
        rows.append(dict(peer_id=row['peer_id'],self_id=self_id,user_id=ident,username=username,
            endpoint=row['endpoint'],readable_by_selected_reader=bool(username),
            outgoing_evidence=state,outgoing=outgoing))
        ids.add(ident)
    if observed>requests: invalid()
    stop=coverage.get('stop_reason','bounded_scan')
    if stop not in ('bounded_scan','deadline'): invalid()
    return dict(provider='telegram',account_id=account_id,self_id=self_id,contacts=rows,outbound_allowed=False,
        coverage=dict(scope='bounded_personal_dialogs_and_outgoing',dialog_limit=limit,dialogs_scanned=scanned,
            history_request_limit=25,history_requests=requests,stop_reason=stop,budget_reached=scanned==limit,
            history_complete=False,complete=False,outgoing_evidence='positive_only',
            archived_scope='provider_default_all_folders'))


class HistoryImport:
    def __init__(self,registry,*,account_id,expected_self_id=None):
        if account_id not in APPROVED_SLOTS: raise ValueError('account_not_approved')
        if expected_self_id is not None and (type(expected_self_id) is not int or expected_self_id<=0):
            raise ValueError('invalid_expected_self')
        self.registry=registry; self.account_id=account_id; self.expected_self_id=expected_self_id

    def fixed_slot(self):
        if not any(r.get('provider')=='telegram' and r.get('id')==self.account_id
                   and not r.get('deleted') for r in self.registry._rows):
            raise ValueError('account_not_registered')
        # These two approved slots are non-legacy. No path from the request body.
        return self.registry.root/'telegram'/self.account_id

    def run(self,*,approved=False,limit=50,cancel=None,runtime=None):
        """Blocking bounded job; no DB writes, binding, sends or selected-reader expansion.
        expected_self_id, if supplied, is server-owned, NEVER HTTP input. If absent,
        same-operation self-only get_me verifies/binds this exact saved slot.
        Cancel kills only this child; OS releases its cross-process login.lock.
        """
        if approved is not True: raise ValueError('history_scope_required')
        if type(limit) is not int or not 1<=limit<=100: raise ValueError('invalid_limit')
        cancel=cancel or threading.Event()
        if cancel.is_set(): raise ValueError('cancelled')
        if runtime is None:
            import lead_provider_readers as ownership
            from account_cache import safe_path
            from account_telegram import _INTERPRETER
            runtime=SimpleNamespace(ownership=ownership,safe_path=safe_path,
                                    interpreter=_INTERPRETER,popen=subprocess.Popen)
        ownership=runtime.ownership
        key=(str(self.registry.root.absolute()),'telegram',self.account_id)
        with ownership._GUARD:
            lock=ownership._SLOTS.setdefault(key,threading.Lock())
        if not lock.acquire(blocking=False): raise ValueError('account_busy')
        try:
            if ownership._COOLDOWNS.get(key,0)>time.monotonic(): raise ValueError('flood_wait')
            with ExitStack() as stack:
                def take(owner):
                    if not owner.acquire(blocking=False): raise ValueError('account_busy')
                    stack.callback(owner.release)
                take(self.registry._lock)
                slot=self.fixed_slot()
                service=self.registry.service('telegram',self.account_id)
                backend=getattr(service,'_backend',service)
                take(backend._lock)
                status=service.status()
                if status.get('phase') in ('starting','checking','qr_ready','password_required','browser_open','authorizing'):
                    raise ValueError('account_busy')
                proc=getattr(backend,'_proc',None)
                thread=getattr(backend,'_thread',None)
                if (proc is not None and proc.poll() is None) or (thread is not None and thread.is_alive()):
                    raise ValueError('account_busy')
                manual=getattr(backend,'_manual',None)
                if manual is not None:
                    take(manual._lock)
                    owner=getattr(manual,'_thread',None)
                    if owner is not None and owner.is_alive(): raise ValueError('account_busy')
                if not runtime.safe_path(slot/'panel.session').is_file():
                    raise ValueError('saved_session_unavailable')
                expected=self.expected_self_id
                if status.get('identity_verified') is True:
                    verified=status.get('user_id')
                    if type(verified) is not int or verified<=0: raise ValueError('invalid_expected_self')
                    if expected is not None and expected!=verified: raise ValueError('self_identity_changed')
                    expected=verified
                payload=dict(session_dir=str(slot),expected_self_id=expected,limit=limit)
                child=runtime.popen([str(runtime.interpreter),'-I','-B',str(Path(__file__).with_name('history_worker.py'))],
                    stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                    text=True,encoding='utf-8',env={k:v for k,v in os.environ.items()
                    if k.upper() not in ('PYTHONPATH','PYTHONSTARTUP','PYTHONINSPECT')},
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                deadline=time.monotonic()+38
                data=json.dumps(payload)+'\n'
                try:
                    while True:
                        if cancel.is_set(): raise ValueError('cancelled')
                        if time.monotonic()>=deadline: raise ValueError('deadline')
                        try:
                            output,_=child.communicate(input=data,timeout=min(.1,deadline-time.monotonic()))
                            break
                        except subprocess.TimeoutExpired:
                            data=None
                    if child.returncode or len(output)>262144: raise ValueError('history_import_unavailable')
                    result=json.loads(output)
                    if result.get('error')=='flood_wait':
                        wait=result.get('retry_after')
                        if type(wait) is int and wait>0:
                            ownership._COOLDOWNS[key]=time.monotonic()+wait
                        raise ValueError('flood_wait')
                    return validate_result(result,account_id=self.account_id,expected_self_id=expected,limit=limit)
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.communicate(timeout=3)
        finally: lock.release()
