"""Manual loopback-only Maps parser and local staging workspace."""
import json
import sqlite3
import threading
import uuid
from pathlib import Path
import maps_reader as m
from local_identity_index import LocalIdentityIndex, identities as local_identities
from google_export import GoogleExportService,GoogleExportError

class Conflict(RuntimeError): pass

class DgisSettingsError(ValueError): pass

def validate_dgis_settings(settings):
    settings=m.validate_settings(settings)
    if m.p.norm(settings['city'])!='москва' or settings['include_moscow_region']:
        raise DgisSettingsError('2ГИС: пока поддерживается только Москва без области')
    if settings['hide_networks'] or (settings['branches_enabled'] and (settings['branches_min']>1 or settings['branches_max'] is not None)):
        raise DgisSettingsError('2ГИС: точное число филиалов в городе не подтверждено; отключите фильтр сетей и диапазон филиалов')
    from dgis_reader import search_urls
    try:search_urls(settings)
    except ValueError as exc:raise DgisSettingsError('2ГИС: выбранная ниша или география пока не поддерживается') from exc
    return settings

def clone(value): return json.loads(json.dumps(value,ensure_ascii=False,allow_nan=False))

def public_job_projection(job, data_dir):
    """HTTP/export-only copy. Never feed this projection to Store persistence."""
    from social_contact_overlay import apply_saved_social_contacts
    projected = clone(job)
    if isinstance(projected.get('results'), list):
        projected['results'] = [apply_saved_social_contacts(facts, data_dir) for facts in projected['results']]
    return projected


class Store:
    def __init__(self,path):
        self.path=Path(path).resolve(); self.path.mkdir(parents=True,exist_ok=True)
        self.lock=threading.RLock()
        self.lease=(self.path/'workspace.lock').open('a+b')
        try:
            import os
            self.lease.seek(0)
            if os.name=='nt':
                import msvcrt
                if self.lease.read(1)==b'': self.lease.write(b'0'); self.lease.flush()
                self.lease.seek(0); msvcrt.locking(self.lease.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(self.lease.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc:
            self.lease.close(); raise Conflict('Локальная рабочая область уже открыта другим процессом') from exc
        self.db=sqlite3.connect(self.path/'workspace.sqlite3',check_same_thread=False)
        self.db.execute('CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, data TEXT NOT NULL)')
        self.db.execute('CREATE TABLE IF NOT EXISTS leads (id TEXT PRIMARY KEY, data TEXT NOT NULL)')
        self.db.execute('CREATE TABLE IF NOT EXISTS reader_checkpoints (job_id TEXT PRIMARY KEY, data TEXT NOT NULL)')
        self.db.commit()
        try:
            self.identity_index=LocalIdentityIndex(self.db,m.p.identity)
            # Migrate inline draft checkpoints once, without exposing them in API jobs.
            with self.db:
                inline=[json.loads(row[0]) for row in self.db.execute('SELECT data FROM jobs')]
                for job in inline:
                    if 'checkpoint' in job:self._save(job)
            self.recover()
        except Exception:
            self.db.close(); self.lease.close(); raise
        from google_base import Mirror
        self.base=Mirror(self.path)
        from telegram_test_chat import TestChat
        self.test_chat=TestChat(self)
        from messenger_registration import RegistrationService
        self.registration=RegistrationService(self)
        self.google_exports=GoogleExportService(self)
    def close(self):
        with self.lock:
            try: self.db.close()
            finally: self.lease.close()
    def _save(self,job):
        job=dict(job)
        if 'checkpoint' in job:
            checkpoint=job.pop('checkpoint')
            if checkpoint is None:self.db.execute('DELETE FROM reader_checkpoints WHERE job_id=?',(job['id'],))
            else:self.db.execute('INSERT OR REPLACE INTO reader_checkpoints VALUES (?,?)',(job['id'],json.dumps(checkpoint,ensure_ascii=False,allow_nan=False)))
        self.db.execute('INSERT OR REPLACE INTO jobs VALUES (?,?)',(job['id'],json.dumps(job,ensure_ascii=False,allow_nan=False)))
        self.identity_index.replace(job['id'],job)
    def get_checkpoint(self,jid):
        with self.lock:
            row=self.db.execute('SELECT data FROM reader_checkpoints WHERE job_id=?',(jid,)).fetchone()
            return json.loads(row[0]) if row else None
    def get(self,jid):
        with self.lock:
            row=self.db.execute('SELECT data FROM jobs WHERE id=?',(jid,)).fetchone()
            if not row: raise KeyError('Задание не найдено')
            job=json.loads(row[0]);job.pop('checkpoint',None);return job
    def jobs(self):
        with self.lock:
            jobs=[json.loads(r[0]) for r in self.db.execute('SELECT data FROM jobs')]
            for job in jobs:job.pop('checkpoint',None)
            return sorted(jobs,key=lambda j:j['created_at'],reverse=True)
    def recover(self):
        with self.lock,self.db:
            for j in self.jobs():
                if j['status'] in ('running','stopping'):
                    j.update(status='interrupted',finished_at=m.p.stamp()); j['summary']['reason']='process_restart'; j['progress']['stage']='interrupted'; self._save(j)
    def create(self,body,*,plan=None):
        if not isinstance(body,dict) or set(body)!={'kind','settings'} or body['kind'] not in ('maps','google_maps','dgis'): raise ValueError('Разрешены только источники maps, google_maps и dgis')
        settings=validate_dgis_settings(body['settings']) if body['kind']=='dgis' else m.validate_settings(body['settings'])
        with self.lock,self.db:
            if any(j.get('kind','maps')==body['kind'] and j['status'] in ('queued','running','stopping') for j in self.jobs()): raise Conflict('Уже выполняется поиск этого источника')
            # Selection and private checkpoint insertion share this guarded
            # transaction. A planning exception cannot leave a running orphan.
            checkpoint,reuse=plan(settings,self.jobs(),self.get_checkpoint) if plan and body['kind']=='maps' else (None,None)
            j=dict(id=uuid.uuid4().hex,kind=body['kind'],settings=settings,status='running',created_at=m.p.stamp(),finished_at=None,progress=dict(stage='queued',fetched=0,candidates=0,accepted=0,rejected=0),summary=dict(reason='running',accepted=0,requested=settings['limit'],shortfall=settings['limit'],limitations=[]),results=[],errors=[])
            if reuse is not None:j['summary']['discovery_reuse']=reuse
            if checkpoint is not None:j['checkpoint']=checkpoint
            self._save(j);j.pop('checkpoint',None); return clone(j)
    def update(self,jid,changes):
        with self.lock,self.db:
            j=self.get(jid)
            # A late cancellation must not reopen a job that just finished.
            if changes.get('status')=='stopping' and j['status'] not in ('running','stopping'): return clone(j)
            # A cancellation request must remain visible during incremental updates.
            if j['status']=='stopping' and changes.get('status')=='running': changes=changes|{'status':'stopping'}
            if 'summary' in changes and 'discovery_reuse' in j.get('summary',{}):
                changes=dict(changes,summary=clone(changes['summary'])|{'discovery_reuse':clone(j['summary']['discovery_reuse'])})
            j.update(clone({k:v for k,v in changes.items() if k!='checkpoint'}))
            if 'checkpoint' in changes:j['checkpoint']=changes['checkpoint']
            if 'results' in changes:
                j['summary'].update(accepted=len(j['results']),shortfall=max(0,j['settings']['limit']-len(j['results'])))
            self._save(j);j.pop('checkpoint',None); return clone(j)

    def leads(self):
        with self.lock:
            return sorted((json.loads(r[0]) for r in self.db.execute('SELECT data FROM leads')),key=lambda c:c['imported_at'],reverse=True)
    def save_draft(self,body):
        if not isinstance(body,dict) or set(body)!={'key','revision','channel','recipient','text'}: raise ValueError('Неверные поля черновика')
        if type(body['revision']) is not int or body['revision']<0 or type(body['key']) is not str: raise ValueError('Неверная версия карточки')
        if body['channel'] not in ('telegram','whatsapp') or not m.safe_link(body['recipient']): raise ValueError('Неверный канал или публичный контакт')
        if not isinstance(body['text'],str) or not body['text'].strip() or len(body['text'])>4000 or any(ord(c)<32 and c not in '\n\t' for c in body['text']): raise ValueError('Черновик должен содержать от 1 до 4000 символов')
        with self.lock,self.db:
            found=next(((rid,json.loads(data)) for rid,data in self.db.execute('SELECT id,data FROM leads') if json.loads(data)['key']==body['key']),None)
            if found is None: raise KeyError('Лид не найден')
            rid,lead=found
            if body['recipient'] not in lead.get(body['channel'],[]): raise ValueError('Контакт не подтверждён сохранённым публичным источником')
            if lead.get('revision',0)!=body['revision']: raise Conflict('Карточка изменена; обновите список')
            history=lead.get('history',[])
            if len(history)>=500: raise Conflict('Достигнут лимит локальной истории карточки')
            draft=dict(channel=body['channel'],recipient=body['recipient'],text=body['text'].strip(),state='local_only',sent=False,updated_at=m.p.stamp())
            event=dict(id=uuid.uuid4().hex,type='draft_saved',created_at=draft['updated_at'],note='Сохранён локальный черновик '+body['channel']+'; не отправлен',changes={})
            lead.update(draft=draft,revision=body['revision']+1,history=history+[event])
            self.db.execute('UPDATE leads SET data=? WHERE id=?',(json.dumps(lead,ensure_ascii=False,allow_nan=False),rid))
            return clone(lead)

    def qualify(self, body):
        fields={'key','revision','stage','priority','contact_role','next_action','note'}
        if not isinstance(body,dict) or set(body)!=fields: raise ValueError('Неверные поля квалификации')
        if type(body['revision']) is not int or body['revision']<0: raise ValueError('Неверная версия карточки')
        if body['stage'] not in ('new','qualified','hold','excluded') or body['priority'] not in ('normal','high','low'): raise ValueError('Неверный этап или приоритет')
        for key,cap in (('key',200),('contact_role',200),('next_action',500),('note',2000)):
            value=body[key]
            if not isinstance(value,str) or len(value)>cap or any(ord(c)<32 and c not in '\n\t' for c in value): raise ValueError('Неверный текст карточки')
        with self.lock,self.db:
            found=next(((rid,json.loads(data)) for rid,data in self.db.execute('SELECT id,data FROM leads') if json.loads(data)['key']==body['key']),None)
            if found is None: raise KeyError('Лид не найден')
            rid,lead=found
            if lead.get('revision',0)!=body['revision']: raise Conflict('Карточка изменена; обновите список перед сохранением')
            history=lead.get('history',[])
            if len(history)>=500: raise Conflict('Достигнут лимит локальной истории карточки')
            changes={k:body[k].strip() for k in ('stage','priority','contact_role','next_action')}
            event=dict(id=uuid.uuid4().hex,type='qualification',created_at=m.p.stamp(),note=body['note'].strip(),changes=changes)
            lead.update(changes,revision=body['revision']+1,history=history+[event])
            self.db.execute('UPDATE leads SET data=? WHERE id=?',(json.dumps(lead,ensure_ascii=False,allow_nan=False),rid))
            return clone(lead)

    def import_base(self,body):
        if not isinstance(body,dict) or set(body)!={'keys'} or not isinstance(body['keys'],list) or not 1<=len(body['keys'])<=100 or any(type(k) is not str for k in body['keys']): raise ValueError('Неверный выбор базы')
        with self.base.lock,self.lock,self.db:
            snapshot=self.base.snapshot(); records={r['key']:r for r in snapshot['rows']}; selected=list(dict.fromkeys(body['keys']))
            if not snapshot['refreshed_at'] or any(k not in records for k in selected): raise ValueError('Неизвестные строки; импорт отменён')
            known={v for lead in self.leads() for v in m.p.identity(lead)}; added=[]; duplicates=0
            for key in selected:
                source=records[key]; identities=m.p.identity(source)
                if identities&known: duplicates+=1; continue
                lead=clone(source)|dict(imported_at=m.p.stamp(),stage='hold',priority='normal',revision=0,history=[],origin_job_id=None,source_refreshed_at=snapshot['refreshed_at'],source_snapshot_stale=snapshot['stale'],new_customer=False)
                self.db.execute('INSERT INTO leads VALUES (?,?)',(uuid.uuid4().hex,json.dumps(lead,ensure_ascii=False,allow_nan=False)))
                known.update(identities); added.append(lead)
            return dict(imported=len(added),duplicates=duplicates,leads=added)

    def import_leads(self,body):
        if not isinstance(body,dict) or set(body)!={'job_id','keys'} or not isinstance(body['job_id'],str) or not isinstance(body['keys'],list) or not 1<=len(body['keys'])<=100 or any(not isinstance(k,str) for k in body['keys']): raise ValueError('Некорректный выбор импорта')
        with self.lock,self.db:
            j=self.get(body['job_id']); selected=list(dict.fromkeys(body['keys'])); records={c['key']:c for c in j['results']}
            if any(k not in records for k in selected): raise ValueError('Выбор содержит неизвестные ключи; ничего не импортировано')
            existing=self.leads(); known=set()
            def ids(c): return {v for v in m.p.identity(c) if not v.startswith('name:')}
            for c in existing: known.update(ids(c))
            added=[]; duplicates=0
            for k in selected:
                c=records[k]
                if ids(c)&known: duplicates+=1; continue
                lead=clone(c)|dict(imported_at=m.p.stamp(),stage='new',origin_job_id=j['id'])
                self.db.execute('INSERT INTO leads VALUES (?,?)',(uuid.uuid4().hex,json.dumps(lead,ensure_ascii=False,allow_nan=False)))
                known.update(ids(c)); added.append(lead)
            return dict(imported=len(added),duplicates=duplicates,leads=added)

_PRODUCTION_GATE_LOCK=threading.Lock()

def production_maps_gate():
    """Install approved process-wide cap2 once; never clear a source block.

    Called only by the default factory, not module import or custom factories.
    Refuse to replace an occupied legacy gate or a mismatched prototype.
    """
    from parallel_prefetch import PrototypeMapsPacing
    with _PRODUCTION_GATE_LOCK:
        previous=m._MAPS_PACING
        if isinstance(previous,PrototypeMapsPacing):
            if previous.workers!=2:raise ValueError('Production Maps capacity must be two')
            return previous
        if not previous.lock.acquire(blocking=False):
            raise m.p.Unavailable('Cannot replace an active Maps gate')
        try:
            gate=PrototypeMapsPacing(workers=2)
            for field in ('minimum','delay','last_finished','failures','blocked','retry_after','retry_until'):
                setattr(gate,field,getattr(previous,field))
            # Preserve any existing post-response pause during installation.
            gate.last_started=previous.last_finished
            gate.last_request_started=previous.last_finished
            m._MAPS_PACING=gate
            return gate
        finally:previous.lock.release()

def dgis_manual_fingerprint(job, checkpoint):
    """Bind a human check to this exact saved job and private frontier."""
    import hashlib
    return hashlib.sha256(json.dumps({'job':job,'checkpoint':checkpoint},sort_keys=True,
        ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf8')).hexdigest()

class Manager:
    def __init__(self,store,reader_factory=None,*,enable_frontier_reuse=False,google_reader_factory=None,dgis_reader_factory=None,dgis_profile_busy=None):
        # Experimental URL continuation did not prove a live speed gain.
        # Keep it available to isolated tests, never enabled by the HTTP app.
        self.enable_frontier_reuse=enable_frontier_reuse
        self.store=store; self.reader_factory=reader_factory if reader_factory is not None else self._production_reader; self.lock=threading.RLock(); self.thread=None; self.cancel_event=None; self.active_id=None
        # Legacy last-launched attributes remain diagnostic only. Ownership and
        # cancellation always come from this job registry, never those aliases.
        self._workers={};self._closed=False
        from contact_refresh import ContactRefresh
        self.contact_refresh=ContactRefresh(self)
        self.google_reader_factory=google_reader_factory if google_reader_factory is not None else self._production_google_reader
        self.dgis_reader_factory=dgis_reader_factory if dgis_reader_factory is not None else self._production_dgis_reader
        self.dgis_profile_dir=store.path/'2gis-public-profile'
        self.dgis_manual=None  # Lazy: passive status must not construct a browser.
        if dgis_profile_busy is None and __import__('os').name=='nt':
            from google_maps_native_windows import WindowsNative
            dgis_profile_busy=WindowsNative().profile_busy
        self.dgis_profile_busy=dgis_profile_busy or (lambda path:False)
        from google_maps_auth import GoogleMapsAuthService
        self.google_maps_auth=GoogleMapsAuthService(store.path,coordination_lock=self.lock,search_busy=lambda:self.search_busy('google_maps') or self.contact_refresh.busy('google_maps'))
    def search_busy(self,kind=None):
        with self.lock:
            # Keep the slot until is_alive() is false, including reader.close()
            # and the final instructions after terminal status persistence.
            self._workers={jid:w for jid,w in self._workers.items() if w['thread'].is_alive()}
            return (any(kind is None or w['kind']==kind for w in self._workers.values())
                    or any((kind is None or j.get('kind','maps')==kind) and j['status'] in ('queued','running','stopping') for j in self.store.jobs()))
    def _require_slot(self,kind):
        if self._closed:raise Conflict('Менеджер поиска закрыт')
        if self.contact_refresh.busy(kind):raise Conflict('Выполняется обновление контактов')
        if self.search_busy(kind):raise Conflict('Уже выполняется поиск этого источника')
    def _launch(self,job,name):
        """Called with lock held after preflight; publish before Thread.start."""
        event=threading.Event();thread=None
        try:
            thread=threading.Thread(target=self._run,args=(job,event),name=name)
            self._workers[job['id']]=dict(kind=job['kind'],event=event,thread=thread)
            self.thread=thread;self.cancel_event=event;self.active_id=job['id']
            thread.start()
        except Exception:
            self._workers.pop(job['id'],None)
            if self.thread is thread:self.thread=None;self.active_id=None;self.cancel_event=None
            self.store.update(job['id'],dict(status='interrupted',finished_at=m.p.stamp(),summary=job['summary']|{'reason':'process_restart'}))
            raise
    def require_google_maps_auth(self):
        from google_maps_auth import GoogleMapsAuthBusy
        try:return self.google_maps_auth.require_connected()
        except GoogleMapsAuthBusy as exc:raise Conflict(str(exc)) from exc
    def _production_google_reader(self,path):
        from google_maps_reader import Reader
        path=Path(path)
        # Ordinary headed Chrome, with only its owned Windows UI hidden.
        # Interactive login remains explicit and visible.
        # Preserve the same owned profile and all source/session guards.
        headless=False
        return Reader(evidence_dir=path,local_known=lambda:self.search_known(path.name),profile_dir=self.google_maps_auth.profile_dir,
                      headless=headless,hide_owned_window=True,enable_public_batch=True,session_health_callback=self.google_maps_auth.record_session_health)
    def _production_reader(self,path):
        from parallel_prefetch import PrototypeTransport
        production_maps_gate()
        path=Path(path)
        transport=PrototypeTransport(evidence_dir=path,workers=2)
        return m.Reader(fetch=transport.get,evidence_dir=path,sheets=lambda:set(),
                        local_known=lambda:self.search_known(path.name),prototype_workers=2,
                        contact_workers=2,contact_fetch_factory=lambda:m.SafeHTTP(evidence_dir=path).get)
    def _production_dgis_reader(self,path):
        # Called exclusively inside _run: Playwright creation/use/close stay
        # on one worker thread; no browser launch during HTTP preflight.
        from dgis_reader import Reader
        from dgis_transport import PublicBrowserTransport
        path=Path(path)
        with self.lock:
            worker=self._workers.get(path.name)
            if worker is None or worker['kind']!='dgis' or worker['thread'] is not threading.current_thread():
                raise RuntimeError('2GIS worker ownership unavailable')
            event=worker['event']
        # Keep ordinary headed 2GIS compatibility; hide only this dedicated
        # collection profile. Explicit manual challenge windows remain visible.
        transport=PublicBrowserTransport(profile_dir=self.dgis_profile_dir,evidence_dir=path,cancel=event,headless=False,hide_owned_window=True)
        try:
            reader=Reader(fetch=transport.get,website_fetch=m.SafeHTTP().get,evidence_dir=path,
                          local_known=lambda:self.search_known(path.name))
            reader.close=transport.close
            return reader
        except Exception:
            transport.close();raise
    def require_dgis_profile(self):
        if self.dgis_manual is not None and self.dgis_manual.status().get('busy'):
            raise Conflict('Сначала завершите ручную проверку 2ГИС')
        if self.dgis_profile_busy(self.dgis_profile_dir):
            raise Conflict('Профиль 2ГИС занят: закройте ручное окно 2ГИС перед поиском')
    def dgis_manual_status(self):
        raw=self.dgis_manual.status() if self.dgis_manual is not None else {'phase':'idle','busy':False}
        messages={
            'idle':'Ручная проверка 2ГИС не запущена',
            'opening':'Открываем окно 2ГИС',
            'waiting':'Пройдите проверку в окне 2ГИС, затем нажмите «Проверка пройдена»',
            'checking':'Проверяем доступ к публичному каталогу 2ГИС',
            'available':'Каталог доступен. Для продолжения выбранного поиска нажмите «Продолжить»',
            'blocked':'2ГИС снова запросил проверку. Повторите ручную проверку',
            'failed':'Доступ к каталогу 2ГИС не подтверждён. Это не пустая выдача',
            'closing':'Закрываем только окно ручной проверки 2ГИС',
        }
        phase=raw.get('phase') if raw.get('phase') in messages else 'failed'
        jid=raw.get('job_id');checked=raw.get('checked_at')
        return dict(phase=phase,busy=raw.get('busy') is not False,
            job_id=jid if isinstance(jid,str) and re.fullmatch(r'[0-9a-f]{32}',jid) else None,
            checked_at=checked if type(checked) in (int,float) and __import__('math').isfinite(checked) else None,
            message=messages[phase])
    def dgis_manual_start(self,job_id):
        with self.lock:
            job=self.store.get(job_id)
            if job['kind']!='dgis':raise Conflict('Ручная проверка доступна только для поиска 2ГИС')
            if job['status'] in ('running','queued','stopping'):raise Conflict('Сначала остановите поиск 2ГИС')
            if job.get('summary',{}).get('reason') not in ('source_blocked','source_unavailable'):
                raise Conflict('Для этого поиска ручная проверка не требуется')
            if self.search_busy('dgis') or self.contact_refresh.busy('dgis'):raise Conflict('Сначала дождитесь завершения поиска или обновления 2ГИС')
            fingerprint=dgis_manual_fingerprint(job,self.store.get_checkpoint(job_id))
            if self.dgis_manual is None:
                from dgis_manual import ManualChallengeService
                self.dgis_manual=ManualChallengeService(self.store.path,coordination_lock=self.lock,
                    search_busy=lambda:self.search_busy('dgis') or self.contact_refresh.busy('dgis'),profile_busy=self.dgis_profile_busy)
            try:self.dgis_manual.start(job_id,fingerprint)
            except RuntimeError:raise Conflict('Окно или профиль 2ГИС занят; завершите текущую проверку') from None
            return self.dgis_manual_status()
    def dgis_manual_action(self,action):
        with self.lock:
            if self.dgis_manual is None:raise Conflict('Ручная проверка 2ГИС не запущена')
            try:getattr(self.dgis_manual,action)()
            except RuntimeError:raise Conflict('Сейчас это действие ручной проверки недоступно') from None
            return self.dgis_manual_status()
    def search_known(self,current_job_id):
        # Accepted search results are known even if never imported into staging.
        # Never let incremental results make the active job deduplicate itself.
        try:
            with self.store.lock:
                known=self.store.identity_index.known(current_job_id)
                for record in self.store.leads():
                    known.update(local_identities(record,m.p.identity))
                return known
        except (sqlite3.Error,ValueError,TypeError,KeyError,AttributeError) as exc:
            raise m.p.Unavailable('История локальных поисков недоступна; дедуп не подтверждён') from exc
    def start(self,body):
        with self.lock:
            self._require_slot(body.get('kind') if isinstance(body,dict) else None)
            if isinstance(body,dict) and body.get('kind')=='google_maps':self.require_google_maps_auth()
            if isinstance(body,dict) and body.get('kind')=='dgis':
                validate_dgis_settings(body.get('settings'));self.require_dgis_profile()
            plan=None
            if self.enable_frontier_reuse:
                from frontier_reuse import plan_frontier
                plan=plan_frontier
            j=self.store.create(body,plan=plan)
            self._launch(j,'bounded-'+j['kind']+'-job')
            return j
    def repair_contacts(self,jid,payload,*,fetch=None):
        """Foreground, exact-current-ten repair using the existing maps slot.

        Separate additive preparation state: original private discovery checkpoint,
        settings, manual overlays, counters and errors are not rewritten.
        No browser/profile is opened; production fetch is the guarded SafeHTTP.
        """
        from contact_preparation import prepare_contacts
        if (not isinstance(payload,dict) or set(payload)!={'expected_keys','expected_sha256','retry_unavailable'}
                or type(payload['retry_unavailable']) is not bool
                or not isinstance(payload['expected_keys'],list)
                or len(payload['expected_keys'])!=10 or len(set(payload['expected_keys']))!=10
                or any(type(k) is not str for k in payload['expected_keys'])
                or not isinstance(payload['expected_sha256'],str)):
            raise ValueError('Нужны точные десять ключей, fingerprint и явный retry_unavailable')
        event=threading.Event()
        with self.lock,self.store.lock:
            self._require_slot('maps')
            job=self.store.get(jid)
            if (job.get('kind','maps')!='maps' or len(job['results'])!=10
                    or [r['key'] for r in job['results']]!=payload['expected_keys']
                    or dgis_manual_fingerprint(public_job_projection(job,self.store.path),None)!=payload['expected_sha256']):
                raise Conflict('Снимок или десять компаний изменились; повторите проверку')
            recovery=clone(job.get('contact_recovery',{}))
            recovery.setdefault('original_status',job['status'])
            recovery.setdefault('original_summary',clone(job['summary']))
            recovery.setdefault('original_finished_at',job.get('finished_at'))
            recovery.update(status='running',started_at=m.p.stamp(),processed=0,complete=0)
            self._workers[jid]=dict(kind='maps',event=event,thread=threading.current_thread())
            self.store.update(jid,dict(status='running',contact_recovery=recovery))
        rows=clone(job['results'])
        def publish():
            recovery['complete']=sum(r.get('contact_preparation',{}).get('complete') is True for r in rows)
            self.store.update(jid,dict(results=rows,contact_recovery=recovery))
        def check():
            if event.is_set():raise m.p.Stopped('cancelled')
        try:
            # Per-company slices, not one shared deadline that starves later rows.
            guarded=fetch if fetch is not None else m.SafeHTTP(evidence_dir=self.store.path/'evidence'/jid/'contact-recovery').get
            for row in rows:
                check()
                try:
                    prepare_contacts(row,fetch=guarded,check=check,retry_unavailable=payload['retry_unavailable'],persist=publish)
                except (m.p.Unavailable,ValueError) as exc:
                    # Expected document/saved-schema failure belongs to this row;
                    # cancellation and unexpected programming errors still escape.
                    state=row.setdefault('contact_preparation',{})
                    state.update(complete=False,error=str(exc)[:400],checked_at=m.p.stamp())
                else:
                    row.get('contact_preparation',{}).pop('error',None)
                finally:publish()
                recovery['processed']+=1
            recovery['status']='completed' if recovery['complete']==10 else 'incomplete'
        except m.p.Stopped:
            recovery['status']='cancelled'
        except Exception as exc:
            recovery.update(status='incomplete',error=str(exc)[:400])
            raise
        finally:
            if recovery['status']=='running':recovery['status']='incomplete'
            recovery['finished_at']=m.p.stamp()
            publish()
            completed=recovery['status']=='completed'
            self.store.update(jid,dict(status='completed' if completed else 'cancelled' if recovery['status']=='cancelled' else 'partial',
                finished_at=m.p.stamp(),summary=job['summary']|{'reason':'contact_preparation_complete' if completed else 'preparation_incomplete'},contact_recovery=recovery))
            with self.lock:self._workers.pop(jid,None)
        return self.store.get(jid)

    def resume(self,jid):
        """Continue this saved job, never create a second ten-result search."""
        if type(jid) is not str or not __import__('re').fullmatch('[a-f0-9]{32}',jid):
            raise ValueError('Неверное задание')
        with self.lock,self.store.lock:
            job=self.store.get(jid)
            if job.get('contact_recovery'):
                raise Conflict('Используйте возобновляемую доподготовку контактов; очередь поиска сохранена отдельно')
            self._require_slot(job['kind'])
            if job.get('kind')=='google_maps':self.require_google_maps_auth()
            # This narrowly identified local preflight failure made no source
            # request. Retry its private, validated checkpoint, not a new job.
            local_preflight_failure=(job['status']=='failed'
                and job.get('summary',{}).get('reason')=='source_unavailable'
                and job.get('progress',{}).get('fetched')==0
                and job.get('results')==[]
                and job.get('errors')==[{'error':'История локальных поисков недоступна; дедуп не подтверждён'}])
            saved_checkpoint=self.store.get_checkpoint(jid)
            if job.get('kind')=='dgis':
                return self._resume_dgis(job,saved_checkpoint)
            # Only classified transient Google failures with a durable unfinished
            # queue are resumable. Public flags alone never authorize recovery.
            source_retryable=(job.get('kind')=='google_maps'
                and job.get('summary',{}).get('reason')=='source_unavailable'
                and job.get('summary',{}).get('source_retryable') is True
                and isinstance(saved_checkpoint,dict)
                and saved_checkpoint.get('source')=='google'
                and saved_checkpoint.get('reason')=='source_unavailable'
                and saved_checkpoint.get('source_retryable') is True
                and saved_checkpoint.get('settings')==job.get('settings')
                and saved_checkpoint.get('results')==job.get('results')
                and isinstance(saved_checkpoint.get('pending'),list)
                and isinstance(saved_checkpoint.get('seeds'),list)
                and bool(saved_checkpoint['pending'] or saved_checkpoint['seeds']))
            if job['status'] not in ('partial','cancelled','interrupted') and not local_preflight_failure and not (job['status']=='failed' and source_retryable):
                raise Conflict('Этот поиск нельзя продолжить')
            if not local_preflight_failure and not source_retryable and job.get('summary',{}).get('reason') not in ('collection_budget','deadline','budget_expired','discovery_cap','process_restart','cancelled','preparation_budget','preparation_incomplete'):
                raise Conflict('Продолжение недоступно: выдача исчерпана или источник требует проверки')
            settings=m.validate_settings(job['settings'])
            if not settings['ranges_mode'] or not settings['until_target']:
                raise Conflict('Продолжение доступно только для современного поиска до цели')
            from contact_preparation import preparation_remaining
            preparation_pending=sum(preparation_remaining(r)>0 for r in job['results'])
            google_preparation=(job.get('kind')=='google_maps'
                and isinstance(saved_checkpoint,dict)
                and saved_checkpoint.get('source')=='google'
                and saved_checkpoint.get('contact_preparation_mode')=='shortlist-then-public-v1'
                and saved_checkpoint.get('settings')==settings
                and saved_checkpoint.get('results')==job['results'])
            preparation_only=((job.get('kind','maps')=='maps' or google_preparation) and len(job['results'])>=settings['limit'] and preparation_pending>0)
            if len(job['results'])>=settings['limit'] and not preparation_only:raise Conflict('Нужное количество уже собрано')
            if not local_preflight_failure and job.get('kind')!='google_maps':
                settings['finish_target']=True
                if settings['contact_filters_version']==0:
                    # Only legacy modern jobs treated these old flags as optional.
                    settings.update(phone_required=False,telegram_required=False,
                                    whatsapp_required=False,email_required=False,site_enabled=False,site_mode='any')
            elif not settings['finish_target']:
                raise Conflict('Продолжение доступно только для современного поиска до цели')
            resumed=clone(job);resumed['settings']=settings
            if local_preflight_failure:
                if saved_checkpoint is None:raise Conflict('Отсутствует сохранённая очередь поиска')
                # Verify dedup has really recovered before changing status/errors.
                self.search_known(jid)
            if saved_checkpoint is not None:resumed['checkpoint']=saved_checkpoint
            if job.get('kind')=='google_maps':
                if (not isinstance(saved_checkpoint,dict) or saved_checkpoint.get('source')!='google'
                        or saved_checkpoint.get('settings')!=settings):
                    raise Conflict('Отсутствует совместимая сохранённая очередь Google Карт')
                checkpoint=clone(saved_checkpoint)
            else:
                from search_checkpoint import bootstrap_reader_resume
                checkpoint=bootstrap_reader_resume(resumed,self.store.path/'evidence'/jid)
            elapsed=job.get('progress',{}).get('elapsed_seconds',0)
            if type(elapsed) not in (int,float) or not m.math.isfinite(elapsed) or elapsed<0:
                raise ValueError('Повреждён таймер сохранённого поиска')
            summary=clone(job.get('summary',{}));summary['reason']='running'
            progress=clone(job.get('progress',{}));progress.update(stage='preparing' if preparation_only else 'collecting',accepted=len(job['results']),shortlisted=len(job['results']))
            resumed=self.store.update(jid,dict(status='running',finished_at=None,settings=settings,
                                     checkpoint=checkpoint,resumed_at=m.p.stamp(),elapsed_before_resume=elapsed,
                                     progress=progress,summary=summary,errors=[]))
            self._launch(resumed,'maps-target-continuation')
            return resumed
    def _resume_dgis(self,job,checkpoint):
        from dgis_reader import Reader,search_urls
        settings=validate_dgis_settings(job['settings'])
        reason=job.get('summary',{}).get('reason')
        fingerprint=dgis_manual_fingerprint(job,checkpoint)
        manual=(reason in ('source_blocked','source_unavailable') and self.dgis_manual is not None
                and self.dgis_manual.valid_grant(job['id'],fingerprint))
        if (job['status'] not in ('partial','cancelled','interrupted','failed','blocked')
                or (job['status']=='blocked' and not manual)
                or not settings['ranges_mode'] or not settings['until_target'] or not settings['finish_target']):raise Conflict('Этот поиск 2ГИС нельзя продолжить')
        try:
            if manual:
                if not isinstance(checkpoint,dict) or checkpoint.get('reason')!=reason:raise ValueError()
                if (type(checkpoint.get('source_retryable')) is not bool
                        or (reason=='source_blocked' and checkpoint['source_retryable'] is not False)):raise ValueError()
                # Only a fresh, explicit, single-use human check may release a
                # protection stop. Validate the WHOLE original frontier below;
                # never reset seen, results, dedup, filters or discovery roots.
                checkpoint=clone(checkpoint)|{'reason':'process_restart','source_retryable':False}
            Reader._validate_resume(checkpoint,settings,search_urls(settings))
            preparation_pending=('contact_prepared' in checkpoint
                and len(checkpoint['contact_prepared']) < len(checkpoint['results']))
            preparation_only=len(job['results'])>=settings['limit'] and preparation_pending
            if len(job['results'])>=settings['limit'] and not preparation_only:raise ValueError()
            if checkpoint['results']!=job['results'] or not (preparation_pending or checkpoint['pending'] or checkpoint['seeds']):raise ValueError()
            if manual:pass
            elif reason=='source_unavailable':
                if checkpoint['reason']!=reason or checkpoint.get('source_retryable') is not True or job['summary'].get('source_retryable') is not True:raise ValueError()
            elif reason not in ('cancelled','process_restart','deadline','collection_budget') or job['status']=='failed':raise ValueError()
        except (ValueError,TypeError,KeyError,AttributeError):
            raise Conflict('Отсутствует совместимая незавершённая очередь 2ГИС; блокировку продолжать нельзя') from None
        self.require_dgis_profile()
        if manual and self.dgis_manual.consume_grant(job['id'],fingerprint) is not True:
            raise Conflict('Ручная проверка 2ГИС истекла; повторите проверку')
        change=dict(status='running',finished_at=None,resumed_at=m.p.stamp(),errors=[],summary=job['summary']|{'reason':'running'})
        if preparation_only:
            change['progress']=job['progress']|dict(stage='preparing',
                preparation_processed=len(checkpoint['contact_prepared']), preparation_total=len(job['results']))
        if manual:change['checkpoint']=checkpoint
        resumed=self.store.update(job['id'],change)
        self._launch(resumed|{'checkpoint':checkpoint},'dgis-target-continuation')
        return resumed
    def _run(self,j,event):
        import time
        started=time.monotonic()
        reader=None
        try:
            factory=self.dgis_reader_factory if j.get('kind')=='dgis' else self.google_reader_factory if j.get('kind')=='google_maps' else self.reader_factory
            reader=factory(self.store.path/'evidence'/j['id'])
            checkpoint=j.get('checkpoint')
            if checkpoint is None and j['settings'].get('finish_target'):
                checkpoint=self.store.get_checkpoint(j['id'])
            if checkpoint is not None:
                result=reader.run(j['settings'],lambda change:self.store.update(j['id'],change),event,resume=checkpoint)
            else:
                result=reader.run(j['settings'],lambda change:self.store.update(j['id'],change),event)
            reader_finished=time.monotonic()
            if isinstance(result.get('summary',{}).get('collection'),dict):
                # Public contacts are prepared by Reader. Messenger-account
                # lookups are no longer part of collection: the user removed
                # this noisy, rate-limited step from the working parser.
                self.store.update(j['id'],{k:v for k,v in result.items() if k not in ('status','finished_at')})
                prior=j.get('elapsed_before_resume',0)
                reader_elapsed=result.get('progress',{}).get('elapsed_seconds',0)
                elapsed=round(max(0,prior+time.monotonic()-started,
                                  reader_elapsed+time.monotonic()-reader_finished),3)
                result.setdefault('progress',{})['elapsed_seconds']=elapsed
                reviewed=result['progress'].get('reviewed')
                if type(reviewed) is int:
                    result['progress']['candidates_per_second']=round(reviewed/elapsed,4) if elapsed else 0
                result['progress']['stage']='finished'
                if event.is_set():
                    result['status']='cancelled'
                    result['summary']['reason']='cancelled'
            result['summary']=result.get('summary',{})|{'dedup':{'mode':'local','google_checked':False}}
            self.store.update(j['id'],result|{'finished_at':m.p.stamp()})
        except Exception:
            # Never expose request bodies, subprocess stderr, auth material or stacks.
            self.store.update(j['id'],dict(status='failed',finished_at=m.p.stamp(),errors=[{'error':'Внутренняя ошибка поиска; задание остановлено'}],summary=self.store.get(j['id'])['summary']|{'reason':'internal_error'}))
        finally:
            if j.get('kind')=='dgis' and reader is not None and callable(getattr(reader,'close',None)):
                try:reader.close()
                except Exception:
                    saved=self.store.get(j['id'])
                    self.store.update(j['id'],dict(errors=saved.get('errors',[])+[{'error':'2ГИС: закрытие профиля не подтверждено; проверьте ручное окно перед следующим запуском'}]))
    def cancel(self,jid):
        with self.lock:
            j=self.store.get(jid)
            worker=self._workers.get(jid)
            if worker is not None and worker['thread'].is_alive() and j['status'] in ('queued','running','stopping'):
                worker['event'].set()
                return self.store.update(jid,dict(status='stopping'))
            return j
    def join(self):
        import time
        with self.lock:threads=[w['thread'] for w in self._workers.values()]
        deadline=time.monotonic()+55
        for thread in threads:thread.join(max(0,deadline-time.monotonic()))
        if any(thread.is_alive() for thread in threads):raise RuntimeError('HTTP boundary did not stop in time')
    def close(self):
        with self.lock:
            self._closed=True
            for worker in self._workers.values():worker['event'].set()
        self.join()
        self.contact_refresh.join()
        if self.dgis_manual is not None:self.dgis_manual.close()

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import re
import argparse
from crm_auth import AuthError

class RequestError(Exception):
    def __init__(self,status,message): self.status=status; self.message=message

def google_maps_auth_response(value):
    messages={
        'disconnected':'Google Карты не подключены',
        'starting':'Открываем вход в Google Карты',
        'waiting':'Завершите вход в открытом окне Google Карт. После подтверждения окно закроется автоматически',
        'connected':'Google Карты подключены',
        'failed':'Сохранённый вход не подтверждён или окно ещё закрывается. Повторите вход после закрытия окна.',
        'closing':'Закрываем окно входа',
    }
    phase=value.get('phase') if isinstance(value,dict) else 'failed'
    if phase not in messages:phase='failed'
    if phase=='connected' and value.get('connected') is not True:phase='failed'
    result=dict(phase=phase,connected=phase=='connected',message=messages[phase])
    checked=value.get('checked_at') if isinstance(value,dict) else None
    if type(checked) in (int,float) and m.math.isfinite(checked) and 0<=checked<10**12:result['checked_at']=checked
    health=value.get('health') if isinstance(value,dict) else None
    if health in ('unknown','verified','stale','unconfirmed'):result['health']=health
    if isinstance(value,dict) and value.get('source_client') in ('visible','headless'):
        result['source_client']=value['source_client']
    if isinstance(value,dict) and value.get('source_access') in ('checking','available','limited','needs_login','unavailable'):
        result['source_access']=value['source_access']
        stamp=value.get('source_checked_at')
        if type(stamp) in (int,float) and m.math.isfinite(stamp) and 0<=stamp<10**12:result['source_checked_at']=stamp
        if isinstance(value.get('source_notice'),str):result['source_notice']=value['source_notice'][:1200]
        if isinstance(value.get('source_notice_url'),str) and re.match(r'^https://support\.google\.com/maps/',value['source_notice_url']):result['source_notice_url']=value['source_notice_url'][:2000]
        result['source_sign_in_requested']=value.get('source_sign_in_requested') is True
        if result['source_access']=='limited':result['message']='Вход подтверждён, но Google ограничивает выдачу' if result['connected'] else 'Google показывает ограниченную выдачу; требуется вход'
    return result


def google_auth_response(value,include_authorization=False):
    """Public account state only: never forward service diagnostics or secrets."""
    labels={'disconnected':'Войдите в Google для выгрузки',
            'needs_login':'Войдите в Google для выгрузки',
            'waiting':'Завершите вход в Google',
            'verifying':'Проверяем подключение Google',
            'connected':'Google подключён',
            'failed':'Не удалось войти. Повторите вход',
            'client_missing':'Не найден OAuth-клиент Google'}
    phase=value.get('phase') if isinstance(value,dict) else None
    if phase not in labels or phase=='connected' and value.get('connected') is not True:
        phase='disconnected'
    result={'phase':phase,'connected':phase=='connected','message':labels[phase]}
    if include_authorization and phase=='waiting' and value.get('authorization_url'):
        from urllib.parse import urlsplit
        url=value['authorization_url']
        if not isinstance(url,str) or len(url)>16000 or re.search(r'[\s\\\x00-\x1f\x7f]',url):
            raise ValueError('Invalid Google authorization URL')
        parsed=urlsplit(url)
        if parsed.scheme!='https' or parsed.netloc!='accounts.google.com' or parsed.fragment or parsed.path not in ('/o/oauth2/auth','/o/oauth2/v2/auth'):
            raise ValueError('Invalid Google authorization origin')
        result['authorization_url']=url
    return result

def account_connection_response(provider, snapshot, account_id=None):
    if not isinstance(snapshot,dict): raise ValueError('Invalid connection response')
    phase=snapshot.get('phase','error')
    if phase not in ('disconnected','starting','qr_ready','password_required','checking','connected','expired','error','waiting','verifying'): phase='error'
    result={'provider':provider,'phase':phase,'message':str(snapshot.get('message',''))[:600],'outbound_allowed':False}
    verified=phase=='connected' and snapshot.get('identity_verified') is True and provider not in ('whatsapp','vk')
    observed=provider in ('whatsapp','vk') and phase=='connected' and snapshot.get('profile_observed') is True
    last_observed=snapshot.get('last_observed')
    cached=(phase!='connected' and snapshot.get('stale') is True and snapshot.get('configured') is True
            and type(last_observed) in (int,float) and m.math.isfinite(last_observed) and 0<last_observed<10**12)
    result.update(identity_verified=verified,conversations_allowed=False)
    if provider in ('whatsapp','vk'): result['profile_observed']=observed
    if account_id is not None:
        if not re.fullmatch(r'[a-f0-9]{32}',account_id): raise ValueError('Invalid account id')
        result['id']=account_id
        label=snapshot.get('label','')
        if isinstance(label,str): result['label']=label[:100]
        if snapshot.get('avatar_available') is True and (verified or observed or cached):
            result['avatar_url']='/api/account-connections/'+provider+'/accounts/'+account_id+'/avatar'
    if verified or observed or cached:
        for key,limit in ((('name',200),('phone',30),('email',254)) if verified or cached else (('name',200),('phone',30))):
            value=snapshot.get(key)
            if isinstance(value,str) and not any(ord(c)<32 or ord(c)==127 for c in value): result[key]=value[:limit]
        uid=snapshot.get('user_id')
        if verified and type(uid) is int and uid>0: result['user_id']=uid
    if type(snapshot.get('session_detected')) is bool: result['session_detected']=snapshot['session_detected']
    username=snapshot.get('username')
    username_pattern=r'[A-Za-z0-9_][A-Za-z0-9_.]{0,63}' if provider=='whatsapp' else r'[A-Za-z0-9_]{1,64}'
    if (verified or observed or cached) and isinstance(username,str) and re.fullmatch(username_pattern,username):result['username']=username
    for key in ('configured','session_saved','restored','stale','avatar_available','mailbox_read_available'):
        if type(snapshot.get(key)) is bool:result[key]=snapshot[key]
    for key in ('last_verified','last_observed'):
        value=snapshot.get(key)
        if type(value) in (int,float) and m.math.isfinite(value) and 0<value<10**12:result[key]=value
    if type(snapshot.get('revision')) is int and 0<=snapshot['revision']<10**12:result['revision']=snapshot['revision']
    if snapshot.get('avatar_kind') in ('provider_photo','initials','none'):result['avatar_kind']=snapshot['avatar_kind']
    avatar_revision=snapshot.get('avatar_revision')
    if isinstance(avatar_revision,str) and re.fullmatch(r'[a-f0-9]{64}',avatar_revision):result['avatar_revision']=avatar_revision
    if snapshot.get('error_stage') in ('imap_connect','imap_auth','smtp_connect','smtp_tls','smtp_auth','credential_store'):result['error_stage']=snapshot['error_stage']
    expiry=snapshot.get('expires_at')
    if type(expiry) in (int,float) and 0<expiry<10**12:result['expires_at']=expiry
    revision=snapshot.get('qr_revision')
    if type(revision) is int and 0<=revision<10**12:result['qr_revision']=revision
    if provider=='email':
        result['manual_supported']=snapshot.get('manual_supported') is True
        if snapshot.get('method') in ('manual','oauth'): result['method']=snapshot['method']
        choices=snapshot.get('oauth_providers',[])
        result['oauth_providers']=[dict(id=c['id'],name=str(c.get('name',''))[:80],available=c.get('available') is True,reason=str(c.get('reason',''))[:300]) for c in choices if isinstance(c,dict) and c.get('id') in ('google','yandex','mailru')]
    return result

# Exact shell allowlist; never turn unknown paths into an SPA fallback.
WORKSPACE_PAGE_ROUTES=tuple(
    base+suffix
    for base in ('/yandex-maps-parser','/google-maps-parser','/2gis-parser','/avito-parser','/telegram-parser','/web-yandex-parser','/web-google-parser')
    for suffix in ('','/history','/console')
)+('/connections/telegram','/connections/whatsapp','/connections/email','/connections/vk','/connections/ai','/mailings','/messages','/leads','/templates','/settings','/ai','/personalization')

STATIC_ROUTES={
    **{path:('simple-parser.html','text/html; charset=utf-8') for path in WORKSPACE_PAGE_ROUTES},
    '/favicon.svg':('favicon.svg','image/svg+xml'),
    '/favicon.ico':('favicon.ico','image/x-icon'),
    '/brand-yandex.svg':('brand-yandex.svg','image/svg+xml'),
    '/brand-google.ico':('brand-google.ico','image/x-icon'),
    '/brand-2gis.png':('brand-2gis.png','image/png'),
    '/brand-avito.ico':('brand-avito.ico','image/x-icon'),
    '/brand-telegram.svg':('brand-telegram.svg','image/svg+xml'),
    '/brand-whatsapp.svg':('brand-whatsapp.svg','image/svg+xml'),
    '/account-workspace.js':('account-workspace.js','text/javascript; charset=utf-8'),
    '/account-workspace.css':('account-workspace.css','text/css; charset=utf-8'),
    '/leads-workspace.js':('leads-workspace.js','text/javascript; charset=utf-8'),
    '/leads-workspace.css':('leads-workspace.css','text/css; charset=utf-8'),
    '/messages-workspace.js':('messages-workspace.js','text/javascript; charset=utf-8'),
    '/messages-workspace.css':('messages-workspace.css','text/css; charset=utf-8'),
    '/lead-catalog.js':('lead-catalog.js','text/javascript; charset=utf-8'),
    '/lead-catalog.css':('lead-catalog.css','text/css; charset=utf-8'),
    '/':('simple-parser.html','text/html; charset=utf-8'),
    '/simple-parser.js':('simple-parser.js','text/javascript; charset=utf-8'),
    '/simple-parser.css':('simple-parser.css','text/css; charset=utf-8'),
    '/mailing-settings.js':('mailing-settings.js','text/javascript; charset=utf-8'),
 '/owner-profile.js':('owner-profile.js','text/javascript; charset=utf-8'),
 '/ai-workspace.js':('ai-workspace.js','text/javascript; charset=utf-8'),
    '/workspace':('index.html','text/html; charset=utf-8'),
    '/search':('index.html','text/html; charset=utf-8'),
    '/app.js':('app.js','text/javascript; charset=utf-8'),
    '/style.css':('style.css','text/css; charset=utf-8'),
    '/crm':('crm.html','text/html; charset=utf-8'),
    '/crm.html':('crm.html','text/html; charset=utf-8'),
    '/crm-app.js':('crm-app.js','text/javascript; charset=utf-8'),
    '/crm.css':('crm.css','text/css; charset=utf-8'),
}

class Handler(BaseHTTPRequestHandler):
    server_version='RepustarLocal/1'
    def setup(self):
        super().setup(); self.connection.settimeout(5)
    def log_message(self,*args): pass
    def send_error(self,code,message=None,explain=None):
        self.reply(code,{'error':'Недопустимый HTTP запрос'})
    def reply(self,status,value,content_type='application/json; charset=utf-8',headers=None):
        body=value if isinstance(value,bytes) else json.dumps(value,ensure_ascii=False,allow_nan=False).encode('utf-8')
        self.send_response(status); self.send_header('Content-Type',content_type); self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Referrer-Policy','no-referrer')
        ancestor="'self'" if self.path=='/search' else "'none'"
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data: blob:; object-src 'none'; frame-ancestors "+ancestor+"; base-uri 'none'")
        for key,value in (headers or {}).items(): self.send_header(key,value)
        self.send_header('Connection','close'); self.end_headers(); self.close_connection=True
        try: self.wfile.write(body)
        except (BrokenPipeError,ConnectionResetError): pass
    def guard(self,write=False):
        def deny(reason):
            print('GUARD 403:',reason,'| client=',self.client_address,'| Host=',self.headers.get_all('Host'),'| Origin=',self.headers.get('Origin'),'| SecFetchSite=',self.headers.get('Sec-Fetch-Site'),flush=True)
            raise RequestError(403,reason)
        if self.client_address[0]!='127.0.0.1': deny('Только локальное подключение')
        allowed={'127.0.0.1:'+str(self.server.server_port),'localhost:'+str(self.server.server_port),'panel.repustar.pro:'+str(self.server.server_port),'panel.repustar.pro'}
        origin_allowed={'http://'+a for a in allowed} | {'https://panel.repustar.pro'}
        host=self.headers.get_all('Host') or []
        if any(h not in allowed for h in host): deny('Host не разрешён')
        origin=self.headers.get('Origin')
        fetch_site=self.headers.get('Sec-Fetch-Site')
        # Origin «null» (его иногда скрывают расширения приватности) доверяем только
        # когда сам браузер подтверждает same-origin через Sec-Fetch-Site.
        trusted = origin is None or origin in origin_allowed or (origin=='null' and fetch_site=='same-origin')
        if not trusted: deny('Origin не разрешён')
        if write:
            origin_all=self.headers.get_all('Origin') or []
            write_origin_ok = origin in origin_allowed or (origin=='null' and fetch_site=='same-origin')
            if not write_origin_ok or self.headers.get_all('X-Repustar-Request')!=['1']: deny('Нужен same-origin запрос панели')
            if self.headers.get('Content-Type','').split(';')[0].strip().lower()!='application/json': deny('Нужен application/json')
    def body(self):
        if self.headers.get('Transfer-Encoding') is not None or len(self.headers.get_all('Content-Length') or [])!=1: raise RequestError(400,'Некорректная длина тела')
        size=self.headers.get('Content-Length','')
        if not size.isdigit(): raise RequestError(400,'Некорректная длина тела')
        size=int(size)
        limit=4_000_000 if self.path in ('/api/exports/selected','/api/exports/leads') else 1048576 if self.path=='/api/crm/reports/import' else 65536
        if size>limit: raise RequestError(413,'Тело запроса превышает допустимый размер')
        def pairs(items):
            d={}
            for k,v in items:
                if k in d: raise ValueError('Повторный JSON ключ')
                d[k]=v
            return d
        def invalid(value): raise ValueError('Недопустимое JSON число')
        try:
            raw=self.rfile.read(size)
            if len(raw)!=size: raise ValueError('Неполное тело')
            value=json.loads(raw.decode('utf-8'),object_pairs_hook=pairs,parse_constant=invalid)
            if not isinstance(value,dict): raise ValueError('Нужен JSON объект')
            return value
        except (ValueError,UnicodeError,RecursionError,TimeoutError) as exc: raise RequestError(400,'Некорректный JSON') from exc
    def do_GET(self): self.dispatch(False)
    def do_POST(self): self.dispatch(True)
    def do_PATCH(self): self.dispatch(True)
    def do_OPTIONS(self): self.reply(405,{'error':'Метод не разрешён'})
    def do_PUT(self): self.reply(405,{'error':'Метод не разрешён'})
    def do_DELETE(self): self.reply(405,{'error':'Метод не разрешён'})
    def dispatch(self,write):
        try:
            self.guard(write)
            manager=self.server.manager; store=manager.store
            if self.path=='/api/contact-refresh' or self.path.startswith('/api/contact-refresh?'):
                if self.command not in ('GET','POST') or write and self.path!='/api/contact-refresh':raise RequestError(405,'Метод не разрешён')
                kind=None
                if '?' in self.path:
                    from urllib.parse import parse_qs
                    query=parse_qs(self.path.split('?',1)[1],keep_blank_values=True)
                    if set(query)!={'kind'} or len(query['kind'])!=1 or query['kind'][0] not in ('maps','google_maps','dgis'):
                        raise ValueError('Неверный источник')
                    kind=query['kind'][0]
                op=manager.contact_refresh.start(self.body()) if write else manager.contact_refresh.latest(kind)
                # Public progress only; per-card diagnostics remain internal.
                return self.reply(202 if write else 200,{k:v for k,v in op.items() if k!='card_details'})
            if self.path.startswith('/api/mailings/'):
                if self.headers.get('Sec-Fetch-Site') not in (None,'same-origin','none'):raise RequestError(403,'Только страница парсера')
                payload=self.body() if write else None
                if self.path=='/api/mailings/vk-test':
                    from vk_panel_test import handle
                    status,data=handle(self.command,payload,store.path,self.server.account_registry)
                    return self.reply(status,data)
                if self.path=='/api/mailings/vk-send' or self.path.startswith('/api/mailings/vk-send/'):
                    from vk_mailing_send import handle
                    status,data=handle(self.command,self.path,payload,store.path,self.server.account_registry,store.get,self.server.mailing_lead_metadata,contact_facts=self.server.mailing_contact_facts)
                    return self.reply(status,data)
                if self.path=='/api/mailings/personalize':
                    from mailing_personalize_api import handle as _personalize
                    status,data=_personalize(self.command,self.path,payload,resolver=store.get,settings_path=store.path/'ai-settings.json')
                    return self.reply(status,data)
                if self.path in ('/api/mailings/ai-settings','/api/mailings/ai-test','/api/mailings/owner-profile'):
                    from ai_settings_api import handle as _ai_settings
                    status,data=_ai_settings(self.command,self.path,payload,settings_path=store.path/'ai-settings.json')
                    return self.reply(status,data)
                if self.path=='/api/mailings/settings':
                    from mailing_settings_api import handle as _mailing_settings
                    status,data=_mailing_settings(self.command,self.path,payload,settings_path=store.path/'mailing-settings.json')
                    return self.reply(status,data)
                if self.path=='/api/mailings/apply-template':
                    from offer_apply_api import handle as _offer_apply
                    status,data=_offer_apply(self.command,self.path,payload,resolver=store.get,settings_path=store.path/'mailing-settings.json',lead_db=store.path/'lead-workspace.sqlite3',contact_facts=self.server.mailing_contact_facts)
                    return self.reply(status,data)
                status,data=self.server.mailings_api.handle(self.command,self.path,payload)
                return self.reply(status,data)
            if self.path in ('/api/messages/history','/api/messages/history/import'):
                if self.headers.get('Sec-Fetch-Site') not in (None,'same-origin','none'):raise RequestError(403,'Только страница парсера')
                from history_service import HistoryAPI
                payload=self.body() if write else None
                status,data=HistoryAPI(self.server.telegram_history).handle(self.command,self.path,payload,authenticated=True)
                return self.reply(status,data)
            if self.path.startswith('/api/messages/'):
                if self.headers.get('Sec-Fetch-Site') not in (None,'same-origin','none'):raise RequestError(403,'Только страница парсера')
                payload=self.body() if write else None
                status,data=self.server.messages_api.handle(self.command,self.path,payload)
                return self.reply(status,data)
            if self.path.startswith('/api/lead-workspace/'):
                if self.headers.get('Sec-Fetch-Site') not in (None,'same-origin','none'):raise RequestError(403,'Только страница парсера')
                payload=self.body() if write else None
                status,data=self.server.lead_workspace_api.handle(self.command,self.path,payload)
                return self.reply(status,data)
            if self.command=='PATCH':raise RequestError(405,'Метод не разрешён')
            if self.server.crm.dispatch(self,write): return
            manual_match=re.fullmatch(r'/api/dgis/manual/(status|start|confirm|cancel)',self.path)
            if manual_match:
                action=manual_match[1]
                if (write and action=='status') or (not write and action!='status'):
                    raise RequestError(405,'Метод не разрешён')
                if action=='status':return self.reply(200,manager.dgis_manual_status())
                payload=self.body()
                if action=='start':
                    if set(payload)!={'job_id'} or not isinstance(payload.get('job_id'),str) or not re.fullmatch(r'[0-9a-f]{32}',payload['job_id']):
                        raise ValueError('Выберите сохранённый поиск 2ГИС')
                    return self.reply(200,manager.dgis_manual_start(payload['job_id']))
                if payload:raise ValueError('Параметры ручной проверки не поддерживаются')
                return self.reply(200,manager.dgis_manual_action(action))
            if self.path=='/api/google-maps/auth/check-source':
                if not write:raise RequestError(405,'Метод не разрешён')
                payload=self.body()
                if set(payload) not in ({'job_id'},{'job_id','visible'}) or ('visible' in payload and type(payload['visible']) is not bool) or not isinstance(payload.get('job_id'),str) or not re.fullmatch(r'[a-f0-9]{32}',payload['job_id']):raise ValueError('Нужно сохранённое задание Google')
                job=store.get(payload['job_id'])
                if job.get('kind')!='google_maps':raise ValueError('Нужно сохранённое задание Google')
                from google_maps_reader import search_urls
                from google_maps_auth import GoogleMapsAuthBusy
                try:
                    url=search_urls(m.validate_settings(job['settings']))[0]
                    snapshot=manager.google_maps_auth.check_source(url,visible=True) if payload.get('visible') is True else manager.google_maps_auth.check_source(url)
                except GoogleMapsAuthBusy as exc:raise Conflict(str(exc)) from exc
                return self.reply(200,google_maps_auth_response(snapshot))
            maps_auth_match=re.fullmatch(r'/api/google-maps/auth/(status|start|cancel)',self.path)
            if maps_auth_match:
                action=maps_auth_match[1]
                if (write and action=='status') or (not write and action!='status'):raise RequestError(405,'Метод не разрешён')
                if write and self.body()!={}:raise RequestError(400,'Нужен пустой объект')
                service=manager.google_maps_auth
                from google_maps_auth import GoogleMapsAuthBusy
                try:snapshot=service.status() if not write else getattr(service,action)()
                except GoogleMapsAuthBusy as exc:raise Conflict(str(exc)) from exc
                return self.reply(200,google_maps_auth_response(snapshot))
            multi_match=re.fullmatch(r'/api/account-connections/(telegram|whatsapp|email|vk)/accounts(?:/([a-f0-9]{32})/(status|qr\.png|avatar|start|password|cancel|delete|label|recheck|show-login))?',self.path)
            if multi_match:
                if self.headers.get('Sec-Fetch-Site') not in (None,'same-origin','none'): raise RequestError(403,'Только страница парсера')
                provider,ident,action=multi_match.groups()
                registry=self.server.account_registry
                if ident is None:
                    if write:
                        payload=self.body()
                        if set(payload)-{'label'}: raise ValueError('Invalid slot configuration')
                        snapshot=registry.create(provider,payload.get('label',''))
                        return self.reply(201,account_connection_response(provider,snapshot,snapshot['id']))
                    return self.reply(200,{'accounts':[account_connection_response(provider,s,s['id']) for s in registry.accounts(provider)]})
                if (write and action in ('status','qr.png','avatar')) or (not write and action not in ('status','qr.png','avatar')): raise RequestError(405,'Метод не разрешён')
                payload=self.body() if write else None
                if action=='delete':
                    if payload!={'confirmed':True} or payload.get('confirmed') is not True: raise ValueError('Deletion requires explicit confirmation')
                    return self.reply(200,registry.delete(provider,ident))
                if action=='show-login':
                    if provider!='vk' or payload!={}:raise ValueError('Expected empty VK window request')
                    return self.reply(200,{'window':registry.service(provider,ident).show_login()})
                if action=='label':
                    if set(payload)!={'label','revision'}:raise ValueError('Expected label and revision')
                    from account_registry import AccountRevisionConflict
                    try:snapshot=registry.update_label(provider,ident,payload['label'],expected_revision=payload['revision'])
                    except AccountRevisionConflict as exc:raise Conflict('Название аккаунта изменилось. Обновите карточку.') from exc
                    return self.reply(200,account_connection_response(provider,snapshot,ident))
                if action=='recheck':
                    if provider!='email' or payload!={}:raise ValueError('Explicit saved email check required')
                    service=registry.service(provider,ident)
                    if service.status().get('method')!='manual':raise ValueError('Manual mailbox connection required')
                    service.recheck()
                    return self.reply(200,account_connection_response(provider,registry.snapshot(provider,ident),ident))
                if write:
                    if action=='password':
                        if provider!='telegram' or set(payload)!={'password'} or not isinstance(payload['password'],str) or not 1<=len(payload['password'])<=1024: raise ValueError('Invalid password input')
                    elif action=='start' and provider=='email':
                        from account_email_connection import validate_config
                        payload=validate_config(payload)
                    elif payload!={}: raise ValueError('Expected empty object')
                service=registry.service(provider,ident)
                if action in ('qr.png','avatar'):
                    image=registry.avatar(provider,ident) if action=='avatar' else service.qr_png()
                    if not isinstance(image,bytes) or not image.startswith(b'\x89PNG\r\n\x1a\n') or len(image)>2_000_000: raise RequestError(404,'Изображение сейчас недоступно')
                    return self.reply(200,image,'image/png')
                started=None
                if write:
                    if action=='password': service.password(payload['password'])
                    elif action=='start' and provider=='email': started=service.start(payload)
                    else: getattr(service,action)()
                result=account_connection_response(provider,registry.snapshot(provider,ident),ident)
                if provider=='email' and started and started.get('authorization_url'):
                    result['authorization_url']=google_auth_response({'phase':'waiting','authorization_url':started['authorization_url']},include_authorization=True)['authorization_url']
                return self.reply(200,result)
            account_match=re.fullmatch(r'/api/account-connections/(telegram|whatsapp)/(status|qr\.png|start|password|cancel)',self.path)
            if account_match:
                if self.headers.get('Sec-Fetch-Site') not in (None,'same-origin','none'): raise RequestError(403,'Только страница парсера')
                provider,action=account_match.groups()
                if (write and action in ('status','qr.png')) or (not write and action not in ('status','qr.png')): raise RequestError(405,'Метод не разрешён')
                payload=self.body() if write else None
                if write:
                    if action=='password':
                        if provider!='telegram' or set(payload)!={'password'} or type(payload['password']) is not str or not 1<=len(payload['password'])<=4096:raise ValueError('Invalid password input')
                    elif payload!={}:raise ValueError('Нужен пустой объект')
                service=__import__('account_'+provider)
                if not hasattr(self.server,'_account_connection_services'):self.server._account_connection_services={}
                self.server._account_connection_services[provider]=service
                if action=='qr.png':
                    image=service.qr_png()
                    if not isinstance(image,bytes) or not image.startswith(b'\x89PNG\r\n\x1a\n') or len(image)>2_000_000:raise RequestError(404,'QR сейчас недоступен')
                    return self.reply(200,image,'image/png')
                snapshot=(service.status() if action=='status' else service.password(payload['password']) if action=='password' else getattr(service,action)())
                return self.reply(200,account_connection_response(provider,snapshot))
            if not write:
                static_path=self.path.split('?',1)[0]
                if static_path in STATIC_ROUTES:
                    name,mime=STATIC_ROUTES[static_path]; path=Path(__file__).resolve().parent/'web'/name
                    if not path.is_file(): raise RequestError(404,'Файл интерфейса пока не установлен')
                    return self.reply(200,path.read_bytes(),mime)
                if self.path=='/api/jobs': return self.reply(200,[public_job_projection(job,store.path) for job in store.jobs()])
                if self.path=='/api/google/auth/status':
                    return self.reply(200,google_auth_response(self.server.google_auth.status()))
                if self.path=='/api/leads': return self.reply(200,store.leads())
                if self.path=='/api/test-chat': return self.reply(200,store.test_chat.snapshot())
                if self.path=='/api/base': return self.reply(200,store.base.snapshot())
                if self.path=='/api/connections':
                    import communications
                    return self.reply(200,communications.connection_status())
                match=re.fullmatch(r'/api/jobs/([a-f0-9]{32})/export/(xlsx|csv|json)',self.path)
                if match:
                    from exports import export_job
                    payload,mime,filename=export_job(public_job_projection(store.get(match[1]),store.path),match[2])
                    from export_titles import content_disposition
                    return self.reply(200,payload,mime,headers={'Content-Disposition':content_disposition(filename)})
                match=re.fullmatch(r'/api/jobs/([a-f0-9]{32})',self.path)
                if match: return self.reply(200,public_job_projection(store.get(match[1]),store.path))
            else:
                body=self.body()
                if self.path=='/api/settings/validate':
                    # Same validator as Store.create; no Store write or collection.
                    if set(body)!={'settings'}:raise ValueError('Нужны только настройки')
                    settings=m.validate_settings(body['settings'])
                    return self.reply(200,dict(settings=settings,niche_count=sum(bool(q) for q in m.effective_queries(settings)),category_unrestricted=settings.get('queries')==[]))
                if self.path=='/api/google/auth/start':
                    if body!={}:raise RequestError(400,'Вход использует сохранённого клиента Google; нужен пустой объект')
                    return self.reply(200,google_auth_response(self.server.google_auth.start(),include_authorization=True))
                if self.path=='/api/exports/leads':
                    from lead_history_export import resolve
                    from selection_exports import export_selected
                    fmt,snapshot=resolve(store,self.server.lead_workspace_api.repository,body)
                    if fmt=='google':return self.reply(200,store.google_exports.export_leads_snapshot(snapshot))
                    payload,mime,filename=export_selected(snapshot,fmt)
                    from export_titles import content_disposition
                    return self.reply(200,payload,mime,headers={'Content-Disposition':content_disposition(filename)})
                if self.path=='/api/exports/selected':
                    from selection_exports import validate_request,selected_snapshot,export_selected
                    fmt,selection=validate_request(body)
                    if fmt=='google':return self.reply(200,store.google_exports.export_selected(selection))
                    payload,mime,filename=export_selected(selected_snapshot(store,selection),fmt)
                    from export_titles import content_disposition
                    return self.reply(200,payload,mime,headers={'Content-Disposition':content_disposition(filename)})
                export_match=re.fullmatch(r'/api/jobs/([a-f0-9]{32})/export/google',self.path)
                if export_match:
                    if body!={}:raise RequestError(400,'Для Google-экспорта нужен пустой объект; используются только сохранённые результаты')
                    return self.reply(200,store.google_exports.export(export_match[1]))
                if self.path=='/api/registration/check': return self.reply(200,store.registration.check(body))
                if self.path=='/api/test-chat/send': return self.reply(200,store.test_chat.send(body))
                if self.path=='/api/test-chat/refresh': return self.reply(200,store.test_chat.refresh(body))
                if self.path=='/api/jobs': return self.reply(201,manager.start(body))
                repair_match=re.fullmatch(r'/api/jobs/([a-f0-9]{32})/prepare-contacts',self.path)
                if repair_match:
                    return self.reply(200,manager.repair_contacts(repair_match[1],body))
                resume_match=re.fullmatch(r'/api/jobs/([a-f0-9]{32})/resume',self.path)
                if resume_match:
                    if body!={}:raise RequestError(400,'Продолжение использует только сохранённое состояние; нужен пустой объект')
                    return self.reply(200,manager.resume(resume_match[1]))
                if self.path=='/api/import':
                    result=store.import_leads(body)
                    try:
                        selected=[r for r in store.leads() if r.get('key') in set(body['keys'])]
                        actor=self.server.crm.auth.require(self.headers.get('Cookie'),owner=True)
                        result['crm_sync']=self.server.crm.core.sync_sources(selected,actor)
                    except Exception:
                        result['crm_sync_error']='Компании сохранены в локальные лиды, но синхронизация CRM не завершена. Повторите добавление или синхронизацию в разделе «Клиенты».'
                    return self.reply(200,result)
                if self.path=='/api/base/import': return self.reply(200,store.import_base(body))
                if self.path=='/api/base/refresh':
                    if body!={}: raise ValueError('Нужен пустой объект')
                    snapshot=store.base.refresh()
                    return self.reply(200 if snapshot['state']=='ready' else 502,snapshot)
                if self.path=='/api/workspace/draft': return self.reply(200,store.save_draft(body))
                if self.path=='/api/workspace/update': return self.reply(200,store.qualify(body))
                if self.path=='/api/connections/check':
                    import communications
                    if set(body)!={'provider'} or type(body['provider']) is not str or body['provider'] not in ('telegram','whatsapp','all'): raise ValueError('Неизвестное подключение')
                    try: snapshot=communications.check_connections(provider=body['provider'],timeout_seconds=40)
                    except RuntimeError: raise Conflict('Проверка подключения уже выполняется')
                    return self.reply(200,snapshot)
                match=re.fullmatch(r'/api/jobs/([a-f0-9]{32})/cancel',self.path)
                if match:
                    if body!={}: raise ValueError('Для отмены нужен пустой объект')
                    return self.reply(200,manager.cancel(match[1]))
            raise RequestError(404,'Маршрут не найден')
        except RequestError as exc: self.reply(exc.status,{'error':exc.message})
        except AuthError as exc: self.reply(exc.status,{'error':exc.message})
        except PermissionError: self.reply(403,{'error':'Доступ запрещён'})
        except KeyError: self.reply(404,{'error':'Задание не найдено'})
        except Conflict as exc: self.reply(409,{'error':str(exc)})
        except GoogleExportError as exc:self.reply(502,{'error':str(exc)})
        except DgisSettingsError as exc:self.reply(400,{'error':str(exc)})
        except (ValueError,TypeError): self.reply(400,{'error':'Некорректные параметры запроса'})
        except Exception: self.reply(500,{'error':'Локальная ошибка; операция не подтверждена'})

class LocalServer(ThreadingHTTPServer):
    daemon_threads=False
    def __init__(self,*args,**kwargs):
        self._accounts=None
        self._accounts_lock=threading.Lock()
        self._telegram_history=None
        self._google_auth=None
        self._google_auth_lock=threading.Lock()
        self._lead_workspace_api=None
        self._lead_workspace_lock=threading.Lock()
        self._lead_readers=None
        self._lead_readers_lock=threading.Lock()
        self._mailings_api=None
        super().__init__(*args,**kwargs)
    @property
    def mailings_api(self):
        if self._mailings_api is None:raise RuntimeError('Mailing API not initialized')
        return self._mailings_api
    def mailing_account_choices(self):
        # Status projection only: do not open sessions, read credentials or infer sender capability.
        choices=[]
        for provider in ('telegram','whatsapp','email'):
            for state in self.account_registry.accounts(provider):
                choices.append(dict(id=state['id'],provider=provider,
                    label=state.get('label') or state.get('name') or 'Новый аккаунт',
                    phase=state.get('phase') or 'unknown',connected=state.get('phase')=='connected',
                    identity_verified=False,outbound_allowed=False))
        return choices
    def mailing_lead_metadata(self,source,key):
        # Fail closed for missing company/stop-list identity. Preview never imports a lead.
        from lead_workspace import point_key_matches
        for lead in self.lead_workspace_api.repository.list({'source':source}):
            if point_key_matches(lead.get('point_key'),key):
                status=lead.get('status')
                return dict(company_id=lead['id'],status=status,
                    blocked=status=='blocked',refused=status=='declined')
        return None
    def mailing_contact_facts(self,source,key):
        # Catalog card edits (Лиды → карточка) are the authoritative contact source.
        # Manual cards have no search snapshot: return their full current channels.
        try:
            from lead_catalog import catalog_edits,edit_subject
            from lead_workspace import point_key_matches
            repo=self.lead_workspace_api.repository
            if source=='manual':
                for lead in repo.list({'source':'manual'}):
                    if not point_key_matches(lead.get('point_key'),key): continue
                    edit=catalog_edits(repo).get(edit_subject(source,key))
                    extra=(edit.get('fields') or {}) if isinstance(edit,dict) else {}
                    return dict(lead.get('facts') or {},**extra)
                return None
            edit=catalog_edits(repo).get(edit_subject(source,key))
            return edit.get('fields') if isinstance(edit,dict) else None
        except Exception:
            return None
    @property
    def lead_workspace_api(self):
        with self._lead_workspace_lock:
            if self._lead_workspace_api is None:
                from lead_workspace import LeadWorkspace
                from lead_workspace_http import LeadWorkspaceAPI
                repo=LeadWorkspace(self.manager.store.path/'lead-workspace.sqlite3')
                self._lead_workspace_api=LeadWorkspaceAPI(repo,self.manager.store.get,
                    sync_thread=lambda binding:self.lead_readers.read(binding),
                    resolve_thread=lambda provider,ident,endpoint:self.lead_readers.resolve(provider,ident,endpoint),
                    account_choices=self.lead_account_choices)
            return self._lead_workspace_api
    @property
    def lead_readers(self):
        with self._lead_readers_lock:
            if self._lead_readers is None:
                from lead_provider_readers import LeadProviderReaders
                self._lead_readers=LeadProviderReaders(self.account_registry)
            return self._lead_readers
    @property
    def messages_api(self):
        from messages_workspace_http import MessagesWorkspaceAPI
        return MessagesWorkspaceAPI(self.lead_workspace_api,self.manager.store.jobs,mailing_history=self._mailings_api.repository,history_candidates=self.telegram_history.projection)
    @property
    def telegram_history(self):
        registry=self.account_registry
        with self._lead_readers_lock:
            if self._telegram_history is None:
                from history_service import HistoryCandidates
                self._telegram_history=HistoryCandidates(registry,Path(__file__).resolve().parent,data_dir=self.manager.store.path)
            return self._telegram_history
    def lead_account_choices(self):
        # Passive capability projection. Never decrypt credentials or open inboxes.
        choices=[]
        for provider in ('telegram','whatsapp','email','vk'):
            for state in self.account_registry.accounts(provider):
                saved=state.get('session_saved') is True or state.get('configured') is True
                ready=(provider=='telegram' and saved) or (provider=='email' and saved and state.get('method')=='manual')
                choices.append(dict(id=state['id'],provider=provider,
                    label=state.get('label') or state.get('name') or 'Новый аккаунт',read_available=bool(ready)))
        return choices
    @property
    def account_registry(self):
        with self._accounts_lock:
            if self._accounts is None:
                from account_registry import AccountRegistry
                self._accounts=AccountRegistry()
            return self._accounts
    @property
    def google_auth(self):
        with self._google_auth_lock:
            if self._google_auth is None:
                from google_auth_ui import GoogleAuthService
                self._google_auth=GoogleAuthService()
            return self._google_auth
    def server_close(self):
        manager=getattr(self,'manager',None)
        maps_cleanup_error=None
        try:
            if manager is not None:manager.google_maps_auth.close()
        except Exception as exc:maps_cleanup_error=exc
        if self._accounts is not None:
            try:self._accounts.close()
            except Exception as exc:
                if maps_cleanup_error is None:maps_cleanup_error=exc
        for service in getattr(self,'_account_connection_services',{}).values():
            try:service.cancel()
            except Exception:pass
        try:
            with self._google_auth_lock:
                service=self._google_auth
            if service is not None:service.close()
        finally:super().server_close()
        if maps_cleanup_error is not None:raise maps_cleanup_error
    def handle_error(self,request,client_address): pass

def make_server(manager,port=8766):
    from crm_http import Router
    from mailing_campaigns import MailingCampaigns
    from mailing_campaign_http import MailingCampaignAPI
    router=Router(manager.store)
    http=LocalServer(('127.0.0.1',port),Handler); http.manager=manager; http.crm=router
    try:
        repository=MailingCampaigns(manager.store.path/'mailings-v2.sqlite3')
        from test_outbound import OwnTestOutbound
        from own_test_sender import OwnTestAdapters,load_policy
        policy=lambda:load_policy(manager.store.path/'own-test-outbound.json')
        own_outbound=OwnTestOutbound(repository,policy,
            lambda ident:http.lead_workspace_api.repository.get(ident),
            OwnTestAdapters(lambda:http.account_registry,policy))
        http._mailings_api=MailingCampaignAPI(repository,manager.store.get,
            account_choices=http.mailing_account_choices,lead_metadata=http.mailing_lead_metadata,
            test_outbound=own_outbound)
    except Exception:
        http.server_close()
        raise
    return http

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int,default=8766)
    parser.add_argument('--data-dir',default='.runtime')
    args=parser.parse_args()
    if not 1<=args.port<=65535: parser.error('port must be 1..65535')
    store=Store(args.data_dir); manager=Manager(store)
    try:
        http=make_server(manager,args.port)
        print('Repustar local staging: http://127.0.0.1:'+str(http.server_port)+' (manual; Ctrl+C stops)',flush=True)
        try: http.serve_forever()
        except KeyboardInterrupt: pass
        finally: http.server_close()
    finally: manager.close(); store.close()

if __name__=='__main__': main()
