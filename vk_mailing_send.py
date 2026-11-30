"""VK single-recipient mailings, initiated and confirmed by the user only."""
import hashlib
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit
from lead_workspace import channels
from messages_workspace import saved_points

ROUTE='/api/mailings/vk-send'
KEY=re.compile(r'[a-f0-9]{32}')

def target(raw):
    if not isinstance(raw,str) or not re.fullmatch(r'https://(?:www\.|m\.)?vk\.(?:ru|com)/[A-Za-z0-9][A-Za-z0-9_.-]{1,99}/?',raw,re.I):return None
    slug=urlsplit(raw).path.strip('/').lower()
    if slug in {'feed','im','login','away.php','join','search','settings','groups','friends','restore','support','market','cdek.shopping','upsetttttt'} or re.match(r'(?:wall|photo|video|topic|gim|write|app|clip|album|product)-?\d',slug):return None
    return slug

def handle(method,path,body,folder,registry,jobs,metadata,*,send=None,contact_facts=None):
    dbpath=Path(folder)/'vk-mailing-actions.sqlite3'
    if method=='GET' and path==ROUTE+'/accounts':
        return 200,{'items':[{'id':a['id'],'label':a.get('label') or a['name']} for a in registry.accounts('vk') if eligible(a)]}
    if method=='GET' and path.startswith(ROUTE+'/attempt/'):
        action=path.rsplit('/',1)[-1]
        if not KEY.fullmatch(action) or path!=ROUTE+'/attempt/'+action:return 400,{'error':'Некорректный номер попытки'}
        if not dbpath.exists():return 200,{'status':'missing'}
        with closing(sqlite3.connect(dbpath.resolve().as_uri()+'?mode=ro',uri=True)) as db:
            try:row=db.execute('SELECT status FROM actions WHERE action=?',(action,)).fetchone()
            except sqlite3.OperationalError as exc:
                if str(exc)!='no such table: actions':raise
                row=None
        return 200,{'status':row[0] if row else 'missing'}
    if method!='POST' or path!=ROUTE:return 405,{'error':'Метод не разрешён'}
    if not isinstance(body,dict) or set(body)!={'action','selection','account_id','endpoint','text','confirmed'} or body['confirmed'] is not True:return 400,{'error':'Подтвердите одну отправку VK'}
    action,ref,account,endpoint,text=(body[k] for k in ('action','selection','account_id','endpoint','text'))
    slug=target(endpoint)
    if (not isinstance(action,str) or not KEY.fullmatch(action) or not isinstance(account,str) or not KEY.fullmatch(account)
            or not slug or not isinstance(text,str) or not text.strip() or len(text)>2000
            or any((ord(c)<32 and c!='\n') or ord(c)==127 or 0xd800<=ord(c)<=0xdfff for c in text)
            or not isinstance(ref,dict) or set(ref)!={'job_id','key'} or not isinstance(ref['job_id'],str)
            or not re.fullmatch(r'[\w:-]{1,128}',ref['job_id']) or not isinstance(ref['key'],str) or not 0<len(ref['key'])<=500):
        return 400,{'error':'Проверьте получателя и текст VK (до 2000 символов)'}
    def resolve():
        source=None;rows=[]
        if ref['job_id'].startswith('manual:'):
            # Manual test card: no saved search snapshot; contacts come from the card.
            source='manual'
        else:
            job=jobs(ref['job_id']);source,points=saved_points(job)
            if job['id']!=ref['job_id']:raise ValueError('job mismatch')
            rows=[p for p in points if p['key']==ref['key']]
            if len(rows)!=1:raise ValueError('recipient changed')
        meta=metadata(source,ref['key']) or {}
        company=meta.get('company_id')
        if (not isinstance(company,str) or not company or meta.get('blocked') is not False or meta.get('refused') is not False
                or meta.get('status') in ('declined','refused','blocked') or meta.get('profile_restricted') or meta.get('private_identity_restricted')):raise ValueError('missing or blocked lead')
        # Catalog card edits are authoritative for the recipient: the endpoint may be the
        # lead card's current VK contact, otherwise the saved search snapshot still applies.
        if source=='manual':
            facts=contact_facts(source,ref['key']) if contact_facts else None
            if not isinstance(facts,dict) or endpoint not in channels(facts).get('vk',[]):raise ValueError('recipient changed')
        elif endpoint not in channels(rows[0]).get('vk',[]):
            edits=contact_facts(source,ref['key']) if contact_facts else None
            merged=channels(dict(rows[0],**edits)) if isinstance(edits,dict) else None
            if not merged or endpoint not in merged.get('vk',[]):raise ValueError('recipient changed')
        slots=[a for a in registry.accounts('vk') if a['id']==account and eligible(a)]
        if len(slots)!=1:raise ValueError('account unavailable')
        return company,slots[0]['name']
    try:company,name=resolve()
    except (KeyError,TypeError,ValueError):return 409,{'error':'Нужен сохранённый лид без запрета контакта и сохранённый аккаунт VK'}
    fingerprint=hashlib.sha256(repr((ref['job_id'],ref['key'],account,endpoint,text)).encode()).hexdigest()
    def reserve():
        with closing(sqlite3.connect(dbpath)) as db,db:
            db.execute('CREATE TABLE IF NOT EXISTS actions(action TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, company TEXT NOT NULL, slug TEXT NOT NULL, peer TEXT UNIQUE, status TEXT NOT NULL)')
            db.execute('BEGIN IMMEDIATE')
            old=db.execute('SELECT fingerprint,status FROM actions WHERE action=?',(action,)).fetchone()
            if old:return (200,{'status':old[1]}) if old[0]==fingerprint else (409,{'error':'Параметры сохранённой попытки изменились'})
            if db.execute("SELECT 1 FROM actions WHERE (company=? OR slug=?) AND status!='not_sent'",(company,slug)).fetchone():return 409,{'error':'Для этого получателя уже есть отправка или неподтверждённая попытка'}
            db.execute("INSERT INTO actions VALUES(?,?,?,?,NULL,'pending')",(action,fingerprint,company,slug))
    prior=reserve()
    if prior:return prior
    invoked=False
    def boundary(peer):
        nonlocal invoked
        if not re.fullmatch(r'-?[1-9][0-9]{0,18}',peer) or resolve()!=(company,name):raise ValueError('target or policy changed')
        with closing(sqlite3.connect(dbpath)) as db,db:
            db.execute('UPDATE actions SET peer=? WHERE action=?',(peer,action))
        invoked=True
    try:
        if send is None:
            from vk_panel_test import send_once
            send=send_once
        result=send(registry.root/'vk'/account,name,boundary,slug=slug,text=text)
        status='accepted' if invoked and result=='accepted' else 'unknown' if invoked else 'not_sent'
    except Exception:
        status='unknown' if invoked else 'not_sent'
    with closing(sqlite3.connect(dbpath)) as db,db:db.execute('UPDATE actions SET status=? WHERE action=?',(status,action))
    return 200,{'status':status}

def eligible(a):
    return (isinstance(a.get('id'),str) and KEY.fullmatch(a['id']) and a.get('session_saved') is True
            and a.get('phase') in ('connected','disconnected') and isinstance(a.get('name'),str) and bool(a['name']))
