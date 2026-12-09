"""Local catalog: explicit saved-point imports, manual leads, reversible archive."""
from lead_workspace import Conflict, encode, now
from messages_workspace import saved_points, validate_endpoint
import hashlib
import json
import re
from urllib.parse import urlsplit

EDIT_FIELDS={'name':300,'contact_name':300,'address':500,'city':200,'category':300,'site':2048,'notes':5000}
EDIT_CHANNELS={'telegram':'telegram','whatsapp':'whatsapp','vk':'vk','emails':'email'}
MANUAL_ID=re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')


def edit_subject(source,key):
    return 'catalog:'+hashlib.sha256(encode([source,key]).encode('utf-8')).hexdigest()


def catalog_edits(repository):
    with repository.connection(read_only=True) as db:
        return {r['lead_id']:dict(revision=r['id'],fields=json.loads(r['data'])) for r in db.execute('''
            SELECT a.id,a.lead_id,a.data FROM workspace_audit a JOIN (
                SELECT max(id) AS id FROM workspace_audit WHERE action='catalog_edit' GROUP BY lead_id
            ) last ON a.id=last.id
        ''')}


def apply_edits(facts,edit):
    if not edit: return facts
    fields=edit['fields']
    row=dict(facts,**fields)
    if 'category' in fields: row['categories']=[fields['category']] if fields['category'] else []
    if 'site' in fields: row['site_present']=True if fields['site'] else None
    if 'telegram' in fields:row['telegram']=['https://t.me/'+v[1:] if v.startswith('@') else v for v in fields['telegram']]
    return row


def edit_card(api,body):
    if set(body)!={'job_id','key','revision','changes'}:raise ValueError('Invalid edit')
    jid,key,revision,changes=(body[k] for k in ('job_id','key','revision','changes'))
    if not isinstance(jid,str) or not isinstance(key,str) or not 1<=len(key)<=2048 or type(revision) is not int or not 0<=revision<9223372036854775807:
        raise ValueError('Invalid card reference')
    if not isinstance(changes,dict) or not changes or set(changes)-(EDIT_FIELDS.keys()|EDIT_CHANNELS.keys()|{'yandex_card'}):raise ValueError('Invalid fields')
    original_card=None
    if jid.startswith('manual:'):
        ident=jid.removeprefix('manual:')
        if not MANUAL_ID.fullmatch(ident):raise ValueError('Invalid manual card')
        lead=api.repository.get(ident)
        if lead['provider']!='manual' or lead['point_key']!=key:raise KeyError('Manual card not found')
        source='manual'
        original_card=lead['facts'].get('yandex_card')
    else:
        if not re.fullmatch(r'[a-f0-9]{32}',jid):raise ValueError('Invalid saved search')
        job=api.job_resolver(jid)
        if not isinstance(job,dict) or job.get('id')!=jid:raise KeyError('Search not found')
        source,points=saved_points(job)
        if not any(p['key']==key for p in points):raise KeyError('Card not found')
    for name,value in changes.items():
        if name=='yandex_card':
            from lead_yandex_fill import unseal
            changes[name]=unseal(value)
        elif name in EDIT_CHANNELS:
            if not isinstance(value,list) or len(value)>30:raise ValueError('Invalid contacts')
            for endpoint in value:validate_endpoint(EDIT_CHANNELS[name],endpoint)
            changes[name]=list(dict.fromkeys(value))
        else:
            if not isinstance(value,str) or len(value)>EDIT_FIELDS[name] or any(ord(c)<32 and (name!='notes' or c not in '\n\r\t') for c in value) or (name=='name' and not value.strip()):raise ValueError('Invalid text')
            if name=='site' and value:
                url=urlsplit(value)
                if url.scheme not in ('https','http') or not url.hostname or url.username or url.password or any(c.isspace() for c in value):raise ValueError('Invalid website')
    subject=edit_subject(source,key)
    with api.repository.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        row=db.execute("SELECT id,data FROM workspace_audit WHERE lead_id=? AND action='catalog_edit' ORDER BY id DESC LIMIT 1",(subject,)).fetchone()
        if (row['id'] if row else 0)!=revision:raise Conflict('Card changed')
        prior=json.loads(row['data']) if row else {}
        if 'yandex_card' in changes:
            from lead_yandex_fill import merge_cards
            changes['yandex_card']=merge_cards(prior.get('yandex_card') or original_card,changes['yandex_card'])
        fields={**prior,**changes}
        cur=db.execute('INSERT INTO workspace_audit(lead_id,action,at,data) VALUES(?,?,?,?)',(subject,'catalog_edit',now(),encode(fields)))
        return dict(revision=cur.lastrowid,fields=fields)


def listing(workspace):
    with workspace.repository.connection(read_only=True) as db:
        archived = {r[0] for r in db.execute('''
            SELECT a.lead_id FROM workspace_audit a JOIN (
                SELECT lead_id, max(id) AS id FROM workspace_audit
                WHERE action IN ('catalog_archive','catalog_restore') GROUP BY lead_id
            ) last ON a.id=last.id WHERE a.action='catalog_archive'
        ''')}
    edits=catalog_edits(workspace.repository)
    rows = []
    for item in workspace.contacts():
        if item.get('history_only'): continue
        facts = item['facts']
        lead_id = item.get('lead_id')
        rows.append(dict(id=item['id'],lead_id=lead_id,source=item['source'],key=item['key'],job_id=item['job_id'],
            status=item.get('status','new'),archived=lead_id in archived,revision=item.get('revision'),date=item.get('search_date'),
            facts={key:facts[key] for key in ('name','contact_name','address','city','category','categories','rating','reviews','site','maps_url','yandex_card','phones') if key in facts},
            channels=item['channels'],edit=edits.get(edit_subject(item['source'],item['key'])),notes=item.get('notes','') if item['source']=='manual' else ''))
    return rows


def archive(repository, lead_id, archived, revision):
    from lead_workspace import Conflict
    if type(archived) is not bool or type(revision) is not int or not 1 <= revision < 9223372036854775807:
        raise ValueError('Invalid archive request')
    with repository.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT revision FROM workspace_leads WHERE id=?',(lead_id,)).fetchone()
        if row is None: raise KeyError('Lead not found')
        if row[0] != revision: raise Conflict('Lead changed')
        old = db.execute("SELECT action FROM workspace_audit WHERE lead_id=? AND action IN ('catalog_archive','catalog_restore') ORDER BY id DESC LIMIT 1",(lead_id,)).fetchone()
        if archived != bool(old and old[0]=='catalog_archive'):
            stamp=now()
            db.execute('UPDATE workspace_leads SET revision=revision+1,updated_at=? WHERE id=?',(stamp,lead_id))
            db.execute('INSERT INTO workspace_audit(lead_id,action,at,data) VALUES(?,?,?,?)',(lead_id,'catalog_archive' if archived else 'catalog_restore',stamp,encode({'archived':archived})))
            revision += 1
    return dict(lead_id=lead_id,archived=archived,revision=revision)


def add_saved(api, selections):
    if not isinstance(selections,list) or not 1 <= len(selections) <= 50: raise ValueError('Select 1–50 points')
    import re
    grouped = {}
    for item in selections:
        if not isinstance(item,dict) or set(item)!={'job_id','key'}: raise ValueError('Invalid selection')
        job_id,key=item['job_id'],item['key']
        if not isinstance(job_id,str) or not re.fullmatch(r'[\w-]{1,128}',job_id) or not isinstance(key,str) or not 1 <= len(key) <= 2048:
            raise ValueError('Invalid saved reference')
        grouped.setdefault(job_id,set()).add(key)
    resolved=[]
    for job_id,keys in grouped.items():
        job=api.job_resolver(job_id)
        if not isinstance(job,dict) or job.get('id')!=job_id: raise ValueError('Saved search not found')
        _,points=saved_points(job)
        if keys-{r['key'] for r in points}: raise ValueError('Not an accepted point')
        resolved.append((job,sorted(keys)))
    return [ident for job,keys in resolved for ident in api.repository.import_selected(job,keys)]
