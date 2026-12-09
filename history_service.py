"""Opt-in history candidates. Importing/GET never constructs a provider or writes.
Host must mount behind its existing guard (origin, CSRF, auth and body limit).
Only POST import writes a dedicated body-free JSON snapshot, not leads/threads.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import threading
from history_parent import APPROVED_SLOTS, HistoryImport, validate_result

SCOPE='telegram_personal_history_metadata_and_outgoing'
MAX_BYTES=524288


def safe(path):
    path=Path(path)
    for part in (path,*path.parents):
        try: attributes=getattr(os.lstat(part),'st_file_attributes',0)
        except FileNotFoundError: attributes=0
        if attributes & 0x400 or part.is_symlink() or getattr(part,'is_junction',lambda:False)():
            raise ValueError('history_path_redirected')
    return path


class HistoryCandidates:
    def __init__(self,registry,project_root,*,import_factory=HistoryImport,data_dir=None):
        # project_root is server construction authority, never an HTTP field.
        self.registry=registry
        self.path=(Path(data_dir) if data_dir is not None else Path(project_root)/'.runtime')/'telegram-history-candidates.json'
        self.import_factory=import_factory
        self._operation=threading.Lock()

    def _read(self):
        path=safe(self.path)
        try:
            with path.open('rb') as stream: raw=stream.read(MAX_BYTES+1)
        except FileNotFoundError: return {}
        if len(raw)>MAX_BYTES: raise ValueError('invalid_history_store')
        data=json.loads(raw)
        if not isinstance(data,dict) or data.get('version')!=1 or not isinstance(data.get('accounts'),dict):
            raise ValueError('invalid_history_store')
        accounts=data['accounts']
        if set(accounts)-APPROVED_SLOTS: raise ValueError('invalid_history_store')
        result={}
        for ident,value in accounts.items():
            clean=validate_result(value,account_id=ident,limit=value.get('coverage',{}).get('dialog_limit',100))
            provenance=value.get('provenance',{})
            if (provenance.get('source')!='telegram_saved_session_history' or
                provenance.get('scope')!=SCOPE or provenance.get('self_verified') is not True):
                raise ValueError('invalid_history_store')
            stamp=provenance.get('observed_at')
            date=datetime.fromisoformat(stamp)
            if date.tzinfo is None or date.utcoffset() is None: raise ValueError('invalid_history_store')
            clean['provenance']=dict(source='telegram_saved_session_history',scope=SCOPE,
                self_verified=True,observed_at=date.astimezone(timezone.utc).isoformat())
            result[ident]=clean
        return result

    def projection(self):
        accounts=self._read()
        # Metadata only; do not call snapshot/accounts() (avatars/cache writes).
        with self.registry._lock:
            registered={r['id'] for r in self.registry._rows
                if r.get('provider')=='telegram' and not r.get('deleted')}
        items=[]; coverage=[]
        for ident,value in sorted(accounts.items()):
            if ident not in registered: continue
            coverage.append(dict(account_id=ident,self_id=value['self_id'],
                provenance=value['provenance'],**value['coverage']))
            for row in value['contacts']:
                items.append(dict(row,provider='telegram',account_id=ident,
                    provenance=value['provenance'],history_only=True,outbound_allowed=False))
        return dict(items=items,total=len(items),coverage=coverage,complete=False,outbound_allowed=False)

    def import_account(self,*,account_id,approved,scope,limit=50,cancel=None):
        if approved is not True or scope!=SCOPE: raise ValueError('history_scope_required')
        if account_id not in APPROVED_SLOTS: raise ValueError('account_not_approved')
        if type(limit) is not int or not 1<=limit<=100: raise ValueError('invalid_limit')
        if not self._operation.acquire(False): raise ValueError('account_busy')
        try:
            accounts=self._read()
            previous=accounts.get(account_id)
            expected=int(previous['self_id']) if previous else None
            job=self.import_factory(self.registry,account_id=account_id,expected_self_id=expected)
            result=job.run(approved=True,limit=limit,cancel=cancel)
            clean=validate_result(result,account_id=account_id,expected_self_id=expected,limit=limit)
            if cancel is not None and cancel.is_set(): raise ValueError('cancelled')
            clean['provenance']=dict(source='telegram_saved_session_history',scope=SCOPE,
                self_verified=True,observed_at=datetime.now(timezone.utc).isoformat())
            accounts[account_id]=clean  # Replace bounded snapshot; never imply full coverage/append leads.
            payload=json.dumps(dict(version=1,accounts=accounts),ensure_ascii=True).encode('utf-8')
            if len(payload)>MAX_BYTES: raise ValueError('invalid_history_store')
            target=safe(self.path); safe(target.parent)
            target.parent.mkdir(parents=True,exist_ok=True)
            fd,name=tempfile.mkstemp(prefix='history-',suffix='.tmp',dir=target.parent)
            try:
                with os.fdopen(fd,'wb') as stream:
                    stream.write(payload); stream.flush(); os.fsync(stream.fileno())
                safe(target); os.replace(name,target)
            finally:
                if os.path.exists(name): os.unlink(name)
            return self.projection()
        finally: self._operation.release()


class HistoryAPI:
    def __init__(self,service): self.service=service

    def handle(self,method,path,body=None,*,authenticated=False):
        # False by default: host must explicitly attest its guard already succeeded.
        if authenticated is not True: return 403,dict(error='authentication_required',outbound_allowed=False)
        if path not in ('/api/messages/history','/api/messages/history/import'):
            return 404,dict(error='not_found')
        try:
            if path=='/api/messages/history':
                if method!='GET': return 405,dict(error='method_not_allowed')
                return 200,self.service.projection()
            if method!='POST': return 405,dict(error='method_not_allowed')
            if not isinstance(body,dict) or set(body)!={'account_id','approved','scope','limit'}:
                raise ValueError('invalid_request')
            return 200,self.service.import_account(**body)
        except ValueError as error:
            code=str(error)
            if code in ('account_busy','flood_wait','cancelled'):
                return 409,dict(error=code,outbound_allowed=False)
            if code in ('deadline','history_import_unavailable','saved_session_unavailable','self_identity_changed'):
                return 503,dict(error=code,outbound_allowed=False)
            return 400,dict(error='invalid_history_request',outbound_allowed=False)
        except (OSError,TypeError,KeyError,AttributeError):
            return 503,dict(error='history_unavailable',outbound_allowed=False)


def overlay_contact_history(history,projection):
    """Join only exact public provider endpoints; never join numeric peers globally.
    Host ContactHistory.project must include telegram_history_outgoing_records in
    its positive outgoing predicate (see INTEGRATION.md). No fabricated threads.
    """
    from messages_contact_history import canonical_endpoint
    history.coverage['telegram_history']=projection['coverage']
    for row in projection['items']:
        if not row['endpoint']: continue
        endpoint=canonical_endpoint('telegram',row['endpoint'])
        if not endpoint: continue
        record=history.record(('telegram',endpoint))
        record['sources'].add('telegram_history_candidate')
        record.setdefault('telegram_history_outgoing_records',0)
        record.setdefault('telegram_history_evidence',[])
        evidence=dict(account_id=row['account_id'],self_id=row['self_id'],user_id=row['user_id'],
            peer_id=row['peer_id'],endpoint=row['endpoint'],outgoing_evidence=row['outgoing_evidence'],
            outgoing=row['outgoing'],provenance=row['provenance'])
        if evidence not in record['telegram_history_evidence']:
            record['telegram_history_evidence'].append(evidence)
            if row['outgoing_evidence']=='observed':
                record['telegram_history_outgoing_records']+=1
                stamp=row['outgoing']['date']
                history.observe_account(record,row['account_id'],'telegram_history_outgoing_records',stamp,evidence)
                if not record['last_outgoing'] or datetime.fromisoformat(stamp)>datetime.fromisoformat(record['last_outgoing']):
                    record['last_outgoing']=stamp


def numeric_history_rows(projection):
    """Opaque users remain visible as read-only metadata, never public URLs."""
    for row in projection['items']:
        if row['endpoint'] is not None: continue
        ident='history:telegram:'+row['account_id']+':'+row['self_id']+':'+row['user_id']
        contacted=True if row['outgoing_evidence']=='observed' else None
        state='outgoing_observed' if contacted else 'unknown'
        yield dict(id=ident,key=ident,source='telegram_history',provider='telegram',
            account_id=row['account_id'],peer_id=row['peer_id'],self_id=row['self_id'],user_id=row['user_id'],
            history_only=True,imported=False,needs_import=False,job_id=None,occurrences=[],threads=[],
            status='new',priority=0,outbound_allowed=False,search_date=None,
            facts={'name':'Telegram user '+row['user_id'],'telegram':[]},channels={'telegram':[]},
            contacted=contacted,history_state=state,contact_history=dict(state=state,contacted=contacted,
                evidence=[row],coverage=projection['coverage'],delivery_confirmed=False,
                absence_means='not_proven',match_scope='exact_account_self_user'))
