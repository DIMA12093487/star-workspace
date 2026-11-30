"""Private, scoped, immutable CRM draft documents. No signing or sending.

Runtime uses stdlib and typed OOXML authoring for a clearly unapproved draft.
Trusted actor and context callbacks are supplied by the CRM integration.
"""
from __future__ import annotations
import hashlib
import io
import json
from pathlib import Path
import re
import uuid
import zipfile
from datetime import datetime, timezone
import xml.etree.ElementTree as ET

ISSUER_FIELDS = ('legal_name', 'tax_id', 'legal_address', 'bank_details', 'signatory')
CUSTOMER_FIELDS = ('legal_name', 'tax_id', 'legal_address', 'signatory', 'bank_details')
TEMPLATE_VERSION = 1
TEMPLATE_ID = 'service_contract'
REQUIRED = ['issuer.'+k for k in ISSUER_FIELDS] + ['customer.'+k for k in CUSTOMER_FIELDS] + ['deal.title', 'deal.amount_kopeks', 'deal.created_at']

class DocumentValidation(ValueError):
    def __init__(self, missing_fields):
        self.missing_fields = sorted(set(missing_fields))
        super().__init__('Не заполнены поля: ' + ', '.join(self.missing_fields))

def _actor(actor, owner=False):
    if not isinstance(actor, dict) or actor.get('role') not in ('owner', 'manager') or not actor.get('id'):
        raise PermissionError('Требуется авторизация')
    if owner and actor['role'] != 'owner':
        raise PermissionError('Доступно только владельцу')

def _fields(body, allowed, required=()):
    if not isinstance(body, dict) or set(body)-set(allowed) or set(required)-set(body):
        raise ValueError('Недопустимые поля запроса')

def _text(value):
    if not isinstance(value, str) or len(value)>10000 or re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]', value):
        raise ValueError('Некорректный текст')
    return value

def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)

class Documents:
    def __init__(self, store, get_context, record_event):
        self.store, self.get_context, self.record_event = store, get_context, record_event
        with store.lock, store.db:
            store.db.execute('CREATE TABLE IF NOT EXISTS crm_doc_settings (key TEXT PRIMARY KEY, data TEXT NOT NULL)')
            store.db.execute('CREATE TABLE IF NOT EXISTS crm_doc_customers (customer_id TEXT PRIMARY KEY, data TEXT NOT NULL)')
            store.db.execute('CREATE TABLE IF NOT EXISTS crm_doc_versions (sequence INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL, operation_key TEXT UNIQUE NOT NULL, request TEXT NOT NULL, data TEXT NOT NULL, sha256 TEXT NOT NULL, snapshot TEXT NOT NULL, content BLOB NOT NULL)')
    def list(self, actor):
        _actor(actor)
        visible = []
        with self.store.lock:
            for (raw,) in self.store.db.execute('SELECT data FROM crm_doc_versions ORDER BY sequence DESC').fetchall():
                document = json.loads(raw)
                try:
                    self.get_context(actor, document['deal_id'])
                except (KeyError, PermissionError):
                    continue
                visible.append(document)
        return {'documents':visible}
    def _values(self, context, actor, deal_id):
        issuer = self.config(actor)['issuer']
        customer = self.customer_requisites(deal_id, actor)['requisites']
        # Future trusted resolvers may provide legal requisites; never infer from notes.
        customer = {**{k:context['customer'].get(k,'') for k in CUSTOMER_FIELDS}, **customer}
        values = {'issuer.'+k:_text(issuer.get(k,'')) for k in ISSUER_FIELDS}
        values.update({'customer.'+k:_text(customer.get(k,'')) for k in CUSTOMER_FIELDS})
        missing = [k for k,v in values.items() if not v.strip()]
        deal = context['deal']
        title = _text(deal.get('title',''))
        if not title.strip(): missing.append('deal.title')
        amount = deal.get('amount_kopeks')
        if amount is None: missing.append('deal.amount_kopeks')
        elif type(amount) is not int or amount < 0: raise ValueError('Некорректная сумма сделки')
        if deal.get('currency') != 'RUB': raise ValueError('Поддерживаются только рубли')
        created = deal.get('created_at')
        if not created: missing.append('deal.created_at')
        else:
            try:
                date = datetime.fromisoformat(created.replace('Z','+00:00'))
                if date.tzinfo is None: raise ValueError()
            except (ValueError, TypeError, AttributeError): raise ValueError('Некорректная дата сделки') from None
        if missing: raise DocumentValidation(missing)
        values.update({'deal.title':title, 'deal.amount':f'{amount//100}.{amount%100:02d} руб.', 'deal.created_at':date.date().isoformat()})
        return values
    def generate(self, body, actor):
        _actor(actor)
        _fields(body, ('deal_id','template_id','draft','operation_key'), ('deal_id','template_id','draft','operation_key'))
        if body['draft'] is not True or body['template_id'] != TEMPLATE_ID: raise ValueError('Доступен только неутвержденный проект договора')
        key = _text(body['operation_key'])
        try:
            if str(uuid.UUID(key)) != key: raise ValueError()
        except (ValueError, AttributeError): raise ValueError('operation_key должен быть UUID') from None
        deal_id = _text(body['deal_id'])
        from crm_core import CRMConflict
        from crm_docx_author import render
        import os
        request=_json(body)
        path=None
        try:
            with self.store.lock, self.store.db:
                prior=self.store.db.execute('SELECT request,data FROM crm_doc_versions WHERE operation_key=?',(key,)).fetchone()
                if prior:
                    if prior[0]!=request:raise CRMConflict('Ключ операции уже использован с другими данными')
                    document=json.loads(prior[1]);self.get_context(actor,document['deal_id'])
                    return {'document':document}
                context=self.get_context(actor,deal_id)
                values=self._values(context,actor,deal_id)
                sequence=self.store.db.execute('SELECT COALESCE(MAX(sequence),0)+1 FROM crm_doc_versions').fetchone()[0]
                now=datetime.now(timezone.utc)
                number='RS-'+str(now.year)+'-'+str(sequence).zfill(6)
                values['document.date']=now.date().isoformat()
                content=render(values,number)
                document=dict(id=uuid.uuid4().hex,number=number,status='draft',deal_id=deal_id,template_id=TEMPLATE_ID,template_version=TEMPLATE_VERSION,created_at=now.isoformat())
                document['download_url']='/api/crm/documents/'+document['id']+'/download'
                digest=hashlib.sha256(content).hexdigest()
                folder=self.store.path/'private_documents';folder.mkdir(exist_ok=True)
                path=folder/(document['id']+'.docx');tmp=path.with_suffix('.tmp')
                tmp.write_bytes(content);os.replace(tmp,path)
                self.store.db.execute('INSERT INTO crm_doc_versions VALUES (?,?,?,?,?,?,?,?)',(sequence,document['id'],key,request,_json(document),digest,_json(values),content))
                self.record_event(actor,deal_id,'document.generated',dict(document_id=document['id'],number=number,status='draft',template_version=TEMPLATE_VERSION))
                return {'document':document}
        except Exception:
            if path is not None:path.unlink(missing_ok=True)
            raise

    def download(self, document_id, actor):
        _actor(actor)
        if not isinstance(document_id,str) or not re.fullmatch(r'[a-f0-9]{32}',document_id):raise ValueError('Некорректный документ')
        with self.store.lock:
            row=self.store.db.execute('SELECT data,sha256,content FROM crm_doc_versions WHERE id=?',(document_id,)).fetchone()
            if row is None:raise KeyError('Документ не найден')
            document=json.loads(row[0]);self.get_context(actor,document['deal_id'])
            if hashlib.sha256(row[2]).hexdigest()!=row[1]:raise ValueError('Контроль целостности документа не пройден')
            return dict(bytes=row[2],filename=document['number']+'.docx',content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document')
    def customer_requisites(self, deal_id, actor):
        _actor(actor)
        with self.store.lock:
            context = self.get_context(actor, deal_id)
            customer_id = context['customer']['id']
            row = self.store.db.execute('SELECT data FROM crm_doc_customers WHERE customer_id=?', (customer_id,)).fetchone()
            requisites = json.loads(row[0]) if row else {}
            return {'customer_id':customer_id, 'deal_id':deal_id, 'requisites':requisites, 'missing_fields':['customer.'+k for k in CUSTOMER_FIELDS if not requisites.get(k,'').strip()]}
    def save_customer_requisites(self, body, actor):
        _actor(actor)
        _fields(body, ('deal_id',)+CUSTOMER_FIELDS, ('deal_id',))
        _text(body['deal_id'])
        requisites = {k:_text(body.get(k,'')) for k in CUSTOMER_FIELDS}
        with self.store.lock, self.store.db:
            context = self.get_context(actor, body['deal_id'])
            customer_id = context['customer']['id']
            self.store.db.execute('INSERT INTO crm_doc_customers VALUES (?,?) ON CONFLICT(customer_id) DO UPDATE SET data=excluded.data', (customer_id, _json(requisites)))
        return self.customer_requisites(body['deal_id'], actor)
    def config(self, actor):
        _actor(actor)
        with self.store.lock:
            row = self.store.db.execute("SELECT data FROM crm_doc_settings WHERE key='issuer'").fetchone()
        issuer = json.loads(row[0]) if row else {k:'' for k in ISSUER_FIELDS}
        return {'issuer':issuer, 'templates':[{'id':TEMPLATE_ID, 'title':'Договор услуг — ПРОЕКТ / НЕ СОГЛАСОВАН', 'version':TEMPLATE_VERSION, 'approved':False, 'required_fields':list(REQUIRED)}], 'missing_issuer_fields':['issuer.'+k for k in ISSUER_FIELDS if not issuer.get(k,'').strip()]}
    def save_issuer(self, body, actor):
        _actor(actor, owner=True)
        _fields(body, ISSUER_FIELDS)
        issuer = {k:_text(body.get(k,'')) for k in ISSUER_FIELDS}
        with self.store.lock, self.store.db:
            self.store.db.execute("INSERT INTO crm_doc_settings VALUES ('issuer',?) ON CONFLICT(key) DO UPDATE SET data=excluded.data", (_json(issuer),))
        return self.config(actor)
