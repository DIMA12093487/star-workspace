"""Explicit bounded refresh of saved physical identities, isolated from search state."""
from copy import deepcopy
from contextlib import closing
from pathlib import Path
import json
import sqlite3
import threading
import uuid
import maps_reader as m

class ContactRefresh:
    def __init__(self, manager, fetch=None):
        self.manager=manager
        self.path=manager.store.path/'contact-refresh.sqlite3'
        self.fetch=fetch
        self.thread=None
        self.threads={}
        if self.path.exists():
            with closing(sqlite3.connect(self.path)) as db, db:
                rows=db.execute('SELECT id,data FROM operations').fetchall()
                for ident,raw in rows:
                    op=json.loads(raw)
                    if op['status'] in ('queued','running'):
                        op.update(status='interrupted',error='Обновление прервано перезапуском')
                        db.execute('UPDATE operations SET data=? WHERE id=?',(json.dumps(op,ensure_ascii=False),ident))
    def latest(self,kind=None):
        if kind is not None and (type(kind) is not str or kind not in ('maps','google_maps','dgis')):
            raise ValueError('Неверный источник')
        idle=dict(status='idle',total=0,processed=0,percent=0)
        if not self.path.exists():return idle
        with closing(sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
            for row in db.execute('SELECT data FROM operations ORDER BY rowid DESC'):
                op=json.loads(row[0])
                if kind is None or op.get('kind')==kind:return op
        return idle
    def busy(self,kind=None):
        with self.manager.lock:
            kinds=('maps','google_maps','dgis') if kind is None else (kind,)
            return any(bool(self.threads.get(source) and self.threads[source].is_alive()) or self.latest(source)['status'] in ('queued','running') for source in kinds)
    def join(self):
        with self.manager.lock:threads=list(self.threads.values())
        for thread in threads:
            if thread is not threading.current_thread():thread.join()
    def _save(self,op):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('INSERT OR REPLACE INTO operations(id,data) VALUES(?,?)',(op['id'],json.dumps(op,ensure_ascii=False)))
    def start(self,body):
        from server import Conflict
        with self.manager.lock,self.manager.store.lock:
            if self.manager._closed:raise Conflict('Менеджер поиска закрыт')
            if not isinstance(body,dict) or set(body)!={'kind','keys'} or body['kind'] not in ('maps','google_maps','dgis'):
                raise ValueError('Неверный источник')
            keys=body['keys']
            if not isinstance(keys,list) or not 1<=len(keys)<=1000 or any(type(k) is not str or not k or len(k)>500 or k.strip()!=k for k in keys) or len(set(keys))!=len(keys):
                raise ValueError('Неверный выбор компаний')
            available={}
            for job in self.manager.store.jobs():
                if job.get('kind','maps')==body['kind']:
                    for row in job.get('results',[]):
                        available.setdefault(row.get('key'),row)
            if any(k not in available for k in keys):raise ValueError('Компания отсутствует в источнике')
            if self.busy(body['kind']) or self.manager.search_busy(body['kind']):raise Conflict('Уже выполняется поиск или обновление контактов')
            if body['kind']=='dgis':self.manager.require_dgis_profile()
            ident=uuid.uuid4().hex
            # SQLite backup API includes committed WAL pages, unlike copying files.
            snapshot=self.manager.store.path/'snapshots'/('contact-refresh-'+ident)
            snapshot.mkdir(parents=True)
            for source in self.manager.store.path.glob('*.sqlite3'):
                with closing(sqlite3.connect(source.resolve().as_uri()+'?mode=ro',uri=True)) as src, closing(sqlite3.connect(snapshot/source.name)) as dest:
                    src.backup(dest)
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute('CREATE TABLE IF NOT EXISTS operations(id TEXT PRIMARY KEY,data TEXT NOT NULL)')
                db.execute('CREATE TABLE IF NOT EXISTS company_patches(key TEXT PRIMARY KEY,data TEXT NOT NULL)')
            op=dict(id=ident,status='queued',kind=body['kind'],total=len(keys),processed=0,percent=0,updated=0,unavailable=0)
            self._save(op)
            rows=[deepcopy(available[k]) for k in keys]
            self.thread=threading.Thread(target=self._run,args=(op,rows),name='selected-contact-refresh')
            self.threads[body['kind']]=self.thread
            self.thread.start()
            return deepcopy(op)
    def _run(self,op,rows):
        from contact_preparation import drain_contacts
        from social_contact_overlay import apply_saved_social_contacts, ARRAY_FIELDS
        try:
            op['status']='running';self._save(op)
            fetch=self.fetch if self.fetch is not None else m.SafeHTTP().get
            from saved_card_transport import detail_transport
            with detail_transport(self.manager,op,fetch=self.fetch) as detail_fetch:
                for original in rows:
                    op['processed']+=1
                    op['percent']=round(100*op['processed']/op['total'],2)
                    row=apply_saved_social_contacts(original,self.manager.store.path)
                    from selected_card_refresh import refresh, SCALAR_FIELDS, DEPENDENT_FIELDS
                    try:
                        detail=refresh(row,op['kind'],detail_fetch)
                    except (m.p.Unavailable,m.p.Blocked,OSError,ValueError) as exc:
                        detail=dict(status='unavailable',reason=type(exc).__name__,fields=[])
                    op.setdefault('card_details',{})[original['key']]=detail
                    for field in ('contact_preparation','preparation_status','preparation_error'):
                        row.pop(field,None)
                    before_contacts=deepcopy(row)
                    try:
                        drain_contacts(row,fetch=fetch)
                    except (m.p.Unavailable,m.p.Blocked,OSError,ValueError):
                        row=before_contacts
                        op['unavailable']+=1
                    else:
                        state=row.get('contact_preparation',{})
                        if not state.get('complete'):op['unavailable']+=1
                    patch={k:row[k] for k in (*ARRAY_FIELDS,'social_contact_types',*SCALAR_FIELDS,*DEPENDENT_FIELDS) if k in row}
                    patch['_source_kind']=op['kind']
                    with closing(sqlite3.connect(self.path)) as db, db:
                        db.execute('INSERT OR REPLACE INTO company_patches VALUES(?,?)',(op['kind']+':'+original['key'],json.dumps(patch,ensure_ascii=False)))
                    empty_defaults={k:[] for k in (*ARRAY_FIELDS,'site_candidates','branch_evidence')}
                    empty_defaults.update(social_contact_types={},network_count_evidence={})
                    op['updated']+=int(any(row.get(k,empty_defaults.get(k))!=original.get(k,empty_defaults.get(k)) for k in patch if k!='_source_kind'))
                    self._save(op)
            op['status']='completed'
        except Exception:
            import logging
            logging.exception('Selected contact refresh failed')
            op.update(status='failed',error='Не удалось обновить карточки')
        finally:self._save(op)


def company_patch(facts,path):
    path=Path(path)
    if not path.is_file() or not isinstance(facts.get('key'),str):return None
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        kind={'google':'google_maps','2gis':'dgis','yandex':'maps'}.get(facts.get('source'),facts.get('kind',facts.get('source','maps')))
        row=db.execute('SELECT data FROM company_patches WHERE key=?',(kind+':'+facts['key'],)).fetchone()
        if not row:row=db.execute('SELECT data FROM company_patches WHERE key=?',(facts['key'],)).fetchone()
        patch=json.loads(row[0]) if row else None
        import re
        legacy_kind=next((source for prefix,source in (('google','google_maps'),('2gis','dgis'),('org','maps')) if re.fullmatch(prefix+r':[0-9]+',facts['key'])),None)
        return patch if patch and patch.get('_source_kind',legacy_kind)==kind else None
