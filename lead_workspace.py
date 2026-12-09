"""Local, explicit lead workspace. No imports create files or contact providers.

Only import_selected accepts authoritative accepted job results. Never pass
untrusted client facts here; the HTTP boundary resolves the job server-side.
"""
import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def now():
    return datetime.now(timezone.utc).isoformat()


class Conflict(ValueError):
    pass


class LeadWorkspace:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS workspace_schema(version INTEGER PRIMARY KEY);
                INSERT OR IGNORE INTO workspace_schema VALUES(1);
                CREATE TABLE IF NOT EXISTS workspace_leads(
                    id TEXT PRIMARY KEY, provider TEXT NOT NULL, point_key TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'new', priority INTEGER NOT NULL DEFAULT 0,
                    notes TEXT NOT NULL DEFAULT '', draft TEXT NOT NULL DEFAULT '',
                    revision INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL, UNIQUE(provider,point_key));
                CREATE TABLE IF NOT EXISTS workspace_occurrences(
                    lead_id TEXT NOT NULL REFERENCES workspace_leads(id), job_id TEXT NOT NULL,
                    search_date TEXT NOT NULL, facts TEXT NOT NULL, settings TEXT NOT NULL,
                    UNIQUE(lead_id,job_id,facts,settings));
                CREATE TABLE IF NOT EXISTS workspace_audit(
                    id INTEGER PRIMARY KEY, lead_id TEXT, action TEXT NOT NULL,
                    at TEXT NOT NULL, data TEXT NOT NULL);
            ''')

    @contextmanager
    def connection(self, *, read_only=False):
        target = self.path.resolve().as_uri() + '?mode=ro' if read_only else str(self.path)
        db = sqlite3.connect(target, timeout=10, uri=read_only)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            with db: yield db
        finally: db.close()

    def import_selected(self, job, keys):
        if not isinstance(keys, list) or not all(isinstance(k, str) and k for k in keys):
            raise ValueError('Expected selected point keys')
        if not isinstance(job,dict): raise ValueError('Saved job required')
        kind = job.get('kind', 'maps')  # Only an absent field is a legacy Yandex job.
        if not isinstance(kind,str): raise ValueError('Job provenance required')
        provider = {'maps':'yandex','google_maps':'google','dgis':'2gis'}.get(kind)
        if not provider or not job.get('id') or not job.get('created_at'):
            raise ValueError('Job provenance required')
        saved = job.get('results', [])
        if not isinstance(saved,list) or any(not isinstance(x,dict) or not isinstance(x.get('key'),str) or not x['key'] for x in saved):
            raise ValueError('Invalid saved results')
        results = {x['key']: x for x in saved}
        if len(results)!=len(saved): raise ValueError('Ambiguous saved point keys')
        # Saved results are the accepted set; a present verdict must be True.
        if any(k not in results or ('accepted' in results[k] and results[k]['accepted'] is not True) for k in keys):
            raise ValueError('Selection is not an accepted job result')
        ids = []
        with self.connection() as db:
            for key in dict.fromkeys(keys):
                stamp = now()
                db.execute('INSERT OR IGNORE INTO workspace_leads(id,provider,point_key,created_at,updated_at) VALUES(?,?,?,?,?)',
                           (str(uuid.uuid4()),provider,key,stamp,stamp))
                lead_id = db.execute('SELECT id FROM workspace_leads WHERE provider=? AND point_key=?',(provider,key)).fetchone()[0]
                cur = db.execute('INSERT OR IGNORE INTO workspace_occurrences VALUES(?,?,?,?,?)',
                                 (lead_id,job['id'],job['created_at'],encode(results[key]),encode(job.get('settings',{}))))
                if cur.rowcount:
                    db.execute('INSERT INTO workspace_audit(lead_id,action,at,data) VALUES(?,?,?,?)',
                               (lead_id,'import',stamp,encode({'job_id':job['id'],'key':key})))
                ids.append(lead_id)
        return ids

    def create_manual(self, payload, *, allow_no_channels=False):
        """Explicit local contact creation; never verifies registration or sends."""
        from messages_workspace import manual_facts
        facts = manual_facts(payload, allow_no_channels=allow_no_channels)
        ident, stamp = str(uuid.uuid4()), now()
        notes = payload.get('notes', '')
        if not isinstance(notes, str) or len(notes) > 50000:
            raise ValueError('Invalid notes')
        with self.connection() as db:
            db.execute('INSERT INTO workspace_leads(id,provider,point_key,notes,created_at,updated_at) VALUES(?,?,?,?,?,?)',
                       (ident, 'manual', ident, notes, stamp, stamp))
            db.execute('INSERT INTO workspace_occurrences VALUES(?,?,?,?,?)',
                       (ident, 'manual:' + ident, stamp, encode(facts), encode({'origin':'manual_unverified'})))
            db.execute('INSERT INTO workspace_audit(lead_id,action,at,data) VALUES(?,?,?,?)',
                       (ident, 'manual_create', stamp, encode({'channels':channels(facts)})))
        return self.get(ident)

    def import_dialog(self, item):
        """Materialize an observed history entry once, even under concurrent edits."""
        ident = str(uuid.uuid5(uuid.NAMESPACE_URL, 'repustar/dialog/' + item['id']))
        stamp = now()
        facts = dict(item['facts'], key=ident, dialog_origin=item['id'])
        with self.connection() as db:
            added = db.execute('INSERT OR IGNORE INTO workspace_leads(id,provider,point_key,created_at,updated_at) VALUES(?,?,?,?,?)',
                               (ident, 'manual', ident, stamp, stamp)).rowcount
            if added:
                db.execute('INSERT INTO workspace_occurrences VALUES(?,?,?,?,?)',
                           (ident, 'manual:' + ident, stamp, encode(facts), encode({'origin':'dialog_history'})))
                db.execute('INSERT INTO workspace_audit(lead_id,action,at,data) VALUES(?,?,?,?)',
                           (ident, 'dialog_import', stamp, encode({'dialog':item['id']})))
        return ident

    def add_manual_test_points(self,lead_id,points):
        """Вымышленные точки на manual-карточке: тестовые occurrences с рейтингами.
        Ключи точек: point_key#2..#N; каналы и контакты карточки наследуются."""
        import re
        if not isinstance(lead_id,str) or not lead_id: raise ValueError('Invalid lead id')
        if not isinstance(points,list) or not 1<=len(points)<=50: raise ValueError('Invalid points')
        for point in points:
            if not isinstance(point,dict) or set(point)-{'rating','reviews'}: raise ValueError('Invalid point')
            rating,reviews=point.get('rating'),point.get('reviews')
            if type(rating) not in (int,float) or isinstance(rating,bool) or not 0<=rating<=5: raise ValueError('Invalid rating')
            if type(reviews) is not int or reviews<0: raise ValueError('Invalid reviews')
        stamp=now()
        with self.connection() as db:
            row=db.execute('SELECT id,provider,point_key FROM workspace_leads WHERE id=?',(lead_id,)).fetchone()
            if row is None: raise KeyError('Lead not found')
            if row['provider']!='manual': raise ValueError('Points are allowed on manual cards only')
            base=self.get(lead_id)
            base_facts=dict(base['facts'])
            base_name=re.sub(r'\s*\d+$','',str(base_facts.get('name') or 'Компания'))
            for i,point in enumerate(points,start=len(base['occurrences'])+1):
                facts=dict(base_facts)
                facts['key']=f"{row['point_key']}#{i}"
                facts['name']=f"{base_name} {i}"
                facts['rating']=point.get('rating'); facts['reviews']=point.get('reviews')
                facts['is_test']=True
                db.execute('INSERT INTO workspace_occurrences VALUES(?,?,?,?,?)',
                           (lead_id,row['point_key'],stamp,encode(facts),encode({'origin':'manual_test_points'})))
                db.execute('INSERT INTO workspace_audit(lead_id,action,at,data) VALUES(?,?,?,?)',
                           (lead_id,'manual_test_points_add',stamp,encode({'point':facts['key'],'rating':facts['rating'],'reviews':facts['reviews']})))
        return self.get(lead_id)

    def get(self, lead_id):
        with self.connection() as db:
            row = db.execute('SELECT * FROM workspace_leads WHERE id=?',(lead_id,)).fetchone()
            if row is None: raise KeyError('Lead not found')
            lead = dict(row)
            lead['occurrences'] = [dict(x) for x in db.execute('SELECT * FROM workspace_occurrences WHERE lead_id=? ORDER BY search_date,job_id,rowid',(lead_id,))]
            for occurrence in lead['occurrences']:
                from social_contact_overlay import apply_saved_social_contacts
                occurrence['facts'] = apply_saved_social_contacts(json.loads(occurrence['facts']), self.path.parent)
                occurrence['settings'] = json.loads(occurrence['settings'])
            lead['facts'] = lead['occurrences'][-1]['facts'] if lead['occurrences'] else {}
            lead['search_date'] = lead['occurrences'][-1]['search_date'] if lead['occurrences'] else None
            return lead

    def import_legacy(self, payload):
        """Archive all legacy fields unchanged. Claims are never message evidence."""
        import hashlib
        if not isinstance(payload,dict) or not isinstance(payload.get('queue',[]),list) or not isinstance(payload.get('blocked',[]),list):
            raise ValueError('Invalid legacy snapshot')
        raw = encode(payload)
        if len(raw)>5000000: raise ValueError('Legacy snapshot too large')
        token = hashlib.sha256(raw.encode('utf-8')).hexdigest()
        with self.connection() as db:
            db.execute('CREATE TABLE IF NOT EXISTS workspace_legacy(id TEXT PRIMARY KEY, payload TEXT NOT NULL, imported_at TEXT NOT NULL)')
            db.execute('INSERT OR IGNORE INTO workspace_legacy VALUES(?,?,?)',(token,raw,now()))
        return token

    def legacy(self):
        with self.connection() as db:
            if not db.execute("SELECT name FROM sqlite_master WHERE name='workspace_legacy'").fetchone(): return []
            return [dict(id=x['id'],payload=json.loads(x['payload']),imported_at=x['imported_at'],claims_kind='manual_unverified') for x in db.execute('SELECT * FROM workspace_legacy ORDER BY imported_at,id')]

    def update(self, lead_id, revision, changes):
        if type(revision) is not int or not 1<=revision<=9223372036854775807:
            raise ValueError('Positive integer revision required')
        allowed = {'status','priority','notes','draft'}
        if not isinstance(changes, dict) or not changes or set(changes)-allowed:
            raise ValueError('Unsupported lead changes')
        if 'status' in changes and changes['status'] not in {'new','prepared','followup','client','declined','blocked','replied','interested','paid'}:
            raise ValueError('Invalid business status')
        if 'priority' in changes and (type(changes['priority']) is not int or not 0 <= changes['priority'] <= 3):
            raise ValueError('Invalid priority')
        for field in ('notes','draft'):
            if field in changes and (not isinstance(changes[field],str) or len(changes[field])>50000):
                raise ValueError('Invalid text')
        self.get(lead_id)
        with self.connection() as db:
            cur = db.execute('UPDATE workspace_leads SET '+','.join(k+'=?' for k in changes)+',revision=revision+1,updated_at=? WHERE id=? AND revision=?',
                             (*changes.values(),now(),lead_id,revision))
            if not cur.rowcount: raise Conflict('Lead changed; reload before saving')
            db.execute('INSERT INTO workspace_audit(lead_id,action,at,data) VALUES(?,?,?,?)',
                       (lead_id,'update',now(),encode(changes)))
        return self.get(lead_id)

    def audit(self, lead_id):
        self.get(lead_id)
        with self.connection() as db:
            return [dict(x, data=json.loads(x['data'])) for x in db.execute('SELECT * FROM workspace_audit WHERE lead_id=? ORDER BY id',(lead_id,))]

    def list(self, filters=None):
        filters = filters or {}
        raw_offset = str(filters.get('utc_offset_minutes', '0'))
        if not raw_offset.lstrip('-').isdigit(): raise ValueError('Invalid UTC offset')
        offset = int(raw_offset)
        if not -1440 <= offset <= 1440: raise ValueError('Invalid UTC offset')
        def search_day(stamp):
            try:
                parsed = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
                if parsed.tzinfo is None: parsed = parsed.replace(tzinfo=timezone.utc)
                return (parsed.astimezone(timezone.utc) + timedelta(minutes=offset)).date().isoformat()
            except (ValueError, TypeError): return ''
        with self.connection() as db:
            ids = [x[0] for x in db.execute('SELECT id FROM workspace_leads ORDER BY id')]
        rows = []
        for lead_id in ids:
            lead = self.get(lead_id)
            occurrences = [o for o in lead['occurrences'] if
                (not filters.get('date_from') or search_day(o['search_date'])>=filters['date_from']) and
                (not filters.get('date_to') or search_day(o['search_date'])<=filters['date_to']) and
                (not filters.get('job_id') or o['job_id']==filters['job_id'])]
            if not occurrences: continue
            lead['facts'] = facts = occurrences[-1]['facts']
            lead['search_date'] = occurrences[-1]['search_date']
            lead['matched_occurrences'] = occurrences
            lead['channels'] = channels(facts)
            if filters.get('source') and lead['provider'] != filters['source']: continue
            if filters.get('status') and lead['status'] != filters['status']: continue
            if filters.get('priority') and str(lead['priority']) != str(filters['priority']): continue
            if filters.get('city') and filters['city'].casefold() not in str(facts.get('city') or occurrences[-1]['settings'].get('city','')).casefold(): continue
            categories = facts.get('categories') or facts.get('category') or []
            if isinstance(categories,str): categories = [categories]
            if filters.get('niche') and filters['niche'].casefold() not in ' '.join(str(c) for c in categories).casefold(): continue
            searchable = [str(facts.get('name','')), str(facts.get('contact_name','')), *map(str,categories)]
            searchable.extend(value for values in lead['channels'].values() for value in values)
            if filters.get('q') and filters['q'].casefold() not in ' '.join(searchable).casefold(): continue
            requested = [x for x in str(filters.get('channels','')).split(',') if x]
            # Transport endpoints remain raw; filters require an affirmative
            # social recipient type and never mistake a channel for personal.
            from social_contact_types import typed_contacts
            filter_channels = dict(lead['channels'], **typed_contacts(facts))
            found = [bool(filter_channels.get(c)) for c in requested]
            if found and not (all(found) if filters.get('channel_mode')=='all' else any(found)): continue
            if filters.get('without_site')=='true' and (facts.get('site') or facts.get('website') or facts.get('websites')): continue
            if filters.get('phone_required')=='true' and not lead['channels'].get('phone'): continue
            failed = False
            for metric,aliases in {'rating':['rating'], 'reviews':['reviews','review_count','reviews_count'], 'branches':['branches_count','branch_count','branches_min']}.items():
                value = next((facts[k] for k in aliases if facts.get(k) is not None),None)
                for bound in ('min','max'):
                    threshold = filters.get(metric+'_'+bound)
                    if threshold not in (None,''):
                        if metric=='branches' and bound=='max' and facts.get('branches_exact') is not True:
                            failed = True
                        try:
                            failed |= value is None or (float(value)<float(threshold) if bound=='min' else float(value)>float(threshold))
                        except (ValueError,TypeError): failed = True
            if not failed: rows.append(lead)
        field = filters.get('sort','search_date')
        if field not in {'name','status','priority','search_date','last_contact'}: raise ValueError('Invalid sort')
        def value(row):
            if field=='name': return str(row['facts'].get('name','')).casefold()
            return row.get(field)
        # Unknown always last; UUID tie-break is stable in either direction.
        known = [r for r in rows if value(r) is not None]
        unknown = [r for r in rows if value(r) is None]
        known.sort(key=lambda r:r['id'])
        known.sort(key=value, reverse=filters.get('direction')=='desc')
        return known + sorted(unknown,key=lambda r:r['id'])


def point_key_matches(point_key,key):
    """Точка карточки: key совпадает с point_key или является её суффиксом point_key#N."""
    if not isinstance(point_key,str) or not isinstance(key,str): return False
    return point_key==key or key.startswith(point_key+'#')

def channels(facts):
    """Preserve published endpoints; never infer messenger registration from a phone."""
    result = {}
    for channel, aliases in {'email':('emails','email'), 'telegram':('telegram','telegram_urls','telegram_url'),
                             'whatsapp':('whatsapp','whatsapp_urls','whatsapp_url'), 'phone':('phones','phone'),
                             'vk':('vk','vk_urls','vk_url','vk_community','vk_communities','vk_community_urls')}.items():
        values = []
        for alias in aliases:
            raw = facts.get(alias,[])
            if not isinstance(raw,list): raw = [raw]
            for item in raw:
                if isinstance(item,dict): item = item.get('url') or item.get('number') or item.get('value')
                if isinstance(item,str) and item.strip() and item not in values: values.append(item)
        if values: result[channel] = values
    return result
