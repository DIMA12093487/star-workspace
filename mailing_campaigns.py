"""Isolated durable mailing preparation. Import has no filesystem/provider effects.

Construct only after backup, with a NEW mailings-v2 SQLite path. No worker,
provider invocation, message ingestion or inference is implemented here.
"""
import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

CHANNELS = ('telegram', 'whatsapp', 'email')
_MISSING_SUBJECT = object()


def email_subject(provider, value=''):
    if not isinstance(value, str) or len(value) > 200 or any(c in value for c in ('\r', '\n', '\x00')):
        raise ValueError('Invalid email subject')
    if provider != 'email' and value != '':
        raise ValueError('Subject is email only')
    return value


def required_email_subject(provider, value=''):
    value = email_subject(provider, value)
    if provider == 'email' and not value.strip():
        raise ValueError('Укажите тему письма')
    return value


class Conflict(ValueError):
    pass


def text(value, limit, name='text'):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or '\x00' in value:
        raise ValueError('Invalid ' + name)
    return value


def channel(value):
    if not isinstance(value, str) or value not in CHANNELS:
        raise ValueError('Invalid channel')
    return value


def outbound_text(provider, value):
    """Pure shared adapter contract; lengths are Unicode code points."""
    channel(provider)
    text(value, 2000 if provider == 'whatsapp' else 4096)
    if any(0xD800 <= ord(c) <= 0xDFFF for c in value): raise ValueError('Invalid Unicode')
    if provider == 'whatsapp' and any((ord(c) < 32 and c != '\n') or ord(c) == 127 for c in value):
        raise ValueError('Invalid WhatsApp controls')
    return value


def safe_evidence(value):
    value = value if isinstance(value, dict) else {}
    stages = {'preflight','provider_dispatch','provider_send','provider_receipt','receipt_storage'}
    codes = {'none','adapter_failed','preflight_failed','provider_send_failed','provider_receipt_unconfirmed','receipt_storage_failed'}
    stage=value.get('stage'); code=value.get('error_code')
    return dict(stage=stage if isinstance(stage,str) and stage in stages else 'provider_dispatch',
                error_code=code if isinstance(code,str) and code in codes else 'adapter_failed',
                send_invoked=value.get('send_invoked') if type(value.get('send_invoked')) is bool else None,
                provider_accepted=value.get('provider_accepted') is True)


class OutboundFailure(RuntimeError):
    def __init__(self, evidence):
        super().__init__('Own-test outcome not confirmed')
        self.evidence = safe_evidence(evidence)


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


def now():
    return datetime.now(timezone.utc).isoformat()


class MailingCampaigns:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS mailing_schema(version INTEGER PRIMARY KEY);
                INSERT OR IGNORE INTO mailing_schema VALUES(1);
                CREATE TABLE IF NOT EXISTS mailing_templates(
                    id TEXT PRIMARY KEY, channel TEXT NOT NULL, name TEXT NOT NULL,
                    text TEXT NOT NULL, last_used_at TEXT, revision INTEGER NOT NULL,
                    created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS mailing_campaigns(
                    id TEXT PRIMARY KEY, idempotency_key TEXT UNIQUE NOT NULL,
                    fingerprint TEXT NOT NULL, snapshot TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS mailing_claims(
                    id TEXT PRIMARY KEY, campaign_id TEXT NOT NULL REFERENCES mailing_campaigns(id),
                    channel TEXT NOT NULL, recipient TEXT NOT NULL, company_id TEXT NOT NULL,
                    account_id TEXT NOT NULL, status TEXT NOT NULL, data TEXT NOT NULL,
                    claim_token TEXT, UNIQUE(channel,recipient), UNIQUE(channel,company_id));
                CREATE TABLE IF NOT EXISTS mailing_test_claims(
                    id TEXT PRIMARY KEY, campaign_id TEXT NOT NULL REFERENCES mailing_campaigns(id),
                    channel TEXT NOT NULL, recipient TEXT NOT NULL, company_id TEXT NOT NULL,
                    account_id TEXT NOT NULL, status TEXT NOT NULL, data TEXT NOT NULL,
                    claim_token TEXT);
                CREATE INDEX IF NOT EXISTS mailing_test_claim_scope
                    ON mailing_test_claims(channel,recipient,company_id,status);
            ''')
            if 'subject' not in {r['name'] for r in db.execute('PRAGMA table_info(mailing_templates)')}:
                db.execute("ALTER TABLE mailing_templates ADD COLUMN subject TEXT NOT NULL DEFAULT ''")

    @contextmanager
    def connection(self, write=False, *, read_only=False):
        if write and read_only: raise ValueError('Read-only transaction')
        target = self.path.resolve().as_uri() + '?mode=ro' if read_only else str(self.path)
        db = sqlite3.connect(target, timeout=20, uri=read_only)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            if write: db.execute('BEGIN IMMEDIATE')
            with db: yield db
        finally:
            db.close()

    def contact_history_page(self, *, after='', limit=200):
        """Bounded passive evidence DTO; no bodies, subjects, receipts or callbacks.

        Cursor order includes both permanent and own-test claims. Reservations,
        quarantine and retry authorization are NOT successful outbound events.
        """
        if not isinstance(after, str) or type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError('Invalid history page')
        with self.connection(read_only=True) as db:
            db.execute('PRAGMA query_only=ON')
            rows = db.execute('''
                SELECT * FROM (
                    SELECT 'claim:'||id AS cursor, channel AS provider, recipient,
                           account_id, status,
                           json_type(data,'$.provider_message_id') = 'text'
                               AND length(json_extract(data,'$.provider_message_id')) > 0 AS receipt_present,
                           json_extract(data,'$.evidence.provider_accepted') = 1 AS provider_accepted
                    FROM mailing_claims
                    UNION ALL
                    SELECT 'test:'||id, channel, recipient, account_id, status,
                           json_type(data,'$.provider_message_id') = 'text'
                               AND length(json_extract(data,'$.provider_message_id')) > 0,
                           json_extract(data,'$.evidence.provider_accepted') = 1
                    FROM mailing_test_claims
                ) WHERE cursor > ? ORDER BY cursor LIMIT ?
            ''', (after, limit + 1)).fetchall()
        return dict(items=[dict(r) for r in rows[:limit]],
                    next_cursor=rows[limit-1]['cursor'] if len(rows) > limit else None)

    def list_templates(self, provider):
        channel(provider)
        with self.connection() as db:
            return [dict(r) for r in db.execute('SELECT * FROM mailing_templates WHERE channel=? ORDER BY last_used_at IS NULL,last_used_at DESC,created_at,id', (provider,))]

    def get_template(self, ident):
        text(ident, 128, 'template id')
        with self.connection() as db:
            row = db.execute('SELECT * FROM mailing_templates WHERE id=?', (ident,)).fetchone()
            if row is None: raise KeyError(ident)
            return dict(row)

    def save_template(self, provider, name, body, *, template_id=None, revision=None, subject=_MISSING_SUBJECT):
        channel(provider); text(name, 160, 'name'); outbound_text(provider, body)
        if subject is not _MISSING_SUBJECT: email_subject(provider, subject)
        with self.connection(True) as db:
            if template_id is None:
                if subject is _MISSING_SUBJECT: subject = ''
                if revision is not None: raise ValueError('Unexpected revision')
                if db.execute('SELECT count(*) FROM mailing_templates').fetchone()[0] >= 1000:
                    raise ValueError('Template limit reached')
                template_id = uuid.uuid4().hex
                db.execute('INSERT INTO mailing_templates(id,channel,name,text,last_used_at,revision,created_at,subject) VALUES(?,?,?,?,NULL,1,?,?)', (template_id, provider, name, body, now(), subject))
            else:
                if type(revision) is not int or revision < 1: raise ValueError('Invalid revision')
                row = db.execute('SELECT * FROM mailing_templates WHERE id=?', (template_id,)).fetchone()
                if row is None: raise KeyError(template_id)
                if row['channel'] != provider: raise ValueError('Channel mismatch')
                if row['revision'] != revision: raise Conflict('Template revision changed')
                if subject is _MISSING_SUBJECT: subject = row['subject']
                db.execute('UPDATE mailing_templates SET name=?,text=?,subject=?,revision=revision+1 WHERE id=?', (name, body, subject, template_id))
            return dict(db.execute('SELECT * FROM mailing_templates WHERE id=?', (template_id,)).fetchone())

    def delete_template(self, ident):
        """Remove only a reusable template; frozen campaigns and claims survive."""
        text(ident, 128, 'template id')
        with self.connection(True) as db:
            if not db.execute('DELETE FROM mailing_templates WHERE id=?', (ident,)).rowcount:
                raise KeyError(ident)
        return dict(id=ident, deleted=True)

    def is_reserved(self, provider, recipient, company_id):
        channel(provider)
        with self.connection() as db:
            return any(db.execute('SELECT 1 FROM '+table+' WHERE channel=? AND (recipient=? OR company_id=?)', (provider, recipient, company_id)).fetchone() is not None for table in ('mailing_claims','mailing_test_claims'))

    def _test_blocked(self, db, provider, item):
        # Only accepted history of this exact resolved own-test identity is reusable.
        for table in ('mailing_claims','mailing_test_claims'):
            rows=db.execute('SELECT status,data FROM '+table+' WHERE channel=? AND (recipient=? OR company_id=?)', (provider,item['recipient'],item['company_id']))
            for row in rows:
                previous=json.loads(row['data'])
                resolution=previous.get('manual_resolution',{})
                owner_resolved=(row['status']=='retry_authorized' and resolution=={
                    'kind':'owner_authorized_new_test','previous_status':'quarantined','scope':'exact_own_test'})
                # Only an explicit LOCAL owner resolution permits a new action;
                # it does not turn the old outcome into provider acceptance.
                if (row['status']!='accepted' and not owner_resolved) or any(previous.get(k)!=item.get(k) for k in ('job_id','key','source','company_id','recipient')):
                    return True
        return False

    def is_test_reserved(self, provider, item):
        with self.connection() as db:
            return self._test_blocked(db, provider, item)

    def reserve_test(self, provider, recipient, body, idempotency_key, *, subject='', template=None):
        """Internal own-test path only; caller MUST use fresh OwnTestOutbound._resolve."""
        return self._reserve(provider,[recipient],body,idempotency_key,subject=subject,template=template,test_only=True)

    def reserve(self, provider, recipients, body, idempotency_key, *, template=None, subject=''):
        """Trusted internal preparation API, NOT an authorization boundary.

        Caller must resolve facts/permissions again before this method. Canonical
        company/recipient IDs are authoritative; no account rotation or TTL release.
        Persists reservations only, never a sent event. All outcomes retain locks.
        """
        return self._reserve(provider,recipients,body,idempotency_key,template=template,subject=subject)

    def _reserve(self, provider, recipients, body, idempotency_key, *, template=None, subject='', test_only=False):
        channel(provider); outbound_text(provider, body); text(idempotency_key, 200)
        email_subject(provider, subject)
        if not isinstance(recipients, list) or not 1 <= len(recipients) <= 500: raise ValueError('Invalid recipients')
        for row in recipients:
            if not isinstance(row, dict): raise ValueError('Invalid recipient')
            for key in ('job_id', 'key', 'source', 'company_id', 'recipient', 'account_id'):
                text(row.get(key), 500, key)
        frozen = dict(channel=provider, recipients=recipients, text=body, template=template)
        # Keep legacy empty-subject fingerprints stable for safe idempotent retries.
        if provider == 'email' and subject: frozen['subject'] = subject
        fingerprint = hashlib.sha256(encode(frozen).encode('utf-8')).hexdigest()
        with self.connection(True) as db:
            previous = db.execute('SELECT * FROM mailing_campaigns WHERE idempotency_key=?', (idempotency_key,)).fetchone()
            if previous:
                expected=fingerprint
                if test_only and template is not None and db.execute('SELECT 1 FROM mailing_claims WHERE campaign_id=?',(previous['id'],)).fetchone():
                    # Pre-upgrade own-test actions never fingerprinted template IDs.
                    # Keep those exact body/subject/recipient/account retries readable;
                    # newly isolated test claims always bind the template ID as well.
                    legacy=dict(frozen,template=None)
                    legacy_fingerprint=hashlib.sha256(encode(legacy).encode('utf-8')).hexdigest()
                    if previous['fingerprint']==legacy_fingerprint:expected=legacy_fingerprint
                if previous['fingerprint'] != expected: raise Conflict('Idempotency key reused with changed payload')
                return json.loads(previous['snapshot'])
            ident = uuid.uuid4().hex
            db.execute('INSERT INTO mailing_campaigns VALUES(?,?,?,?)', (ident, idempotency_key, fingerprint, '{}'))
            items = []
            for recipient in recipients:
                item = dict(recipient, id=uuid.uuid4().hex, status='reserved', channel=provider, text=body)
                if provider == 'email': item['subject'] = subject
                duplicate = self._test_blocked(db,provider,recipient) if test_only else any(db.execute('SELECT 1 FROM '+table+' WHERE channel=? AND (recipient=? OR company_id=?)', (provider, recipient['recipient'], recipient['company_id'])).fetchone() for table in ('mailing_claims','mailing_test_claims'))
                if duplicate:
                    item.update(status='skipped', reason='already_reserved')
                else:
                    table='mailing_test_claims' if test_only else 'mailing_claims'
                    db.execute('INSERT INTO '+table+' VALUES(?,?,?,?,?,?,?,?,NULL)',
                               (item['id'], ident, provider, recipient['recipient'], recipient['company_id'], recipient['account_id'], 'reserved', encode(item)))
                items.append(item)
            count = sum(r['status'] == 'reserved' for r in items)
            result = dict(id=ident, status='prepared', channel=provider, text=body, template=template, created_at=now(), counts=dict(selected=len(items), eligible=count, skipped=len(items)-count), items=items, outbound_allowed=False)
            if provider == 'email': result['subject'] = subject
            db.execute('UPDATE mailing_campaigns SET snapshot=? WHERE id=?', (encode(result), ident))
            return result

    def campaign(self, ident):
        with self.connection() as db:
            row = db.execute('SELECT snapshot FROM mailing_campaigns WHERE id=?', (ident,)).fetchone()
            if row is None: raise KeyError(ident)
            result = json.loads(row[0])
            if result.get('channel') == 'email': result.setdefault('subject', '')
            states = {r['id']: r for table in ('mailing_claims','mailing_test_claims') for r in db.execute('SELECT id,status,data FROM '+table+' WHERE campaign_id=?', (ident,))}
            for item in result['items']:
                if result.get('channel') == 'email': item.setdefault('subject', result['subject'])
                if item['id'] in states:
                    row=states[item['id']]
                    item['status']=row['status']
                    stored=json.loads(row['data'])
                    if 'evidence' in stored: item['evidence']=safe_evidence(stored['evidence'])
                    receipt=stored.get('provider_message_id')
                    if row['status']=='accepted' and receipt: item['provider_message_id']=receipt
            return result

    def attempt(self, key):
        """Read only; no policy/adapter callbacks or private payload DTO."""
        text(key, 200, 'idempotency key')
        with self.connection() as db:
            row=db.execute('SELECT id FROM mailing_campaigns WHERE idempotency_key=?',(key,)).fetchone()
        if row is None:
            return dict(status='not_found',outbound_allowed=False,reason='Попытка пока не найдена. Не повторяйте отправку; проверьте статус позже.')
        campaign=self.campaign(row['id'])
        items=[dict(status=i['status'],receipt_present=bool(i.get('provider_message_id')), **({'evidence':i['evidence']} if 'evidence' in i else {})) for i in campaign['items']]
        states={i['status'] for i in items}
        status='accepted' if states=={'accepted'} else 'unknown' if states & {'claimed','quarantined','retry_authorized'} else 'pending' if 'reserved' in states else 'skipped'
        reason=('Провайдер принял сообщение; доставка не подтверждена.' if status=='accepted' else 'Провайдер принял сообщение, но подтверждение не сохранено. Карантин сохранён; не повторяйте.' if any(i.get('evidence',{}).get('provider_accepted') for i in items) else 'Исход не подтверждён. Повтор заблокирован; проверка статуса не отправляет сообщения.')
        return dict(id=campaign['id'],channel=campaign['channel'],status=status,items=items,outbound_allowed=False,reason=reason)

    def claim_next(self, campaign_id, *, authorize=None):
        """No provider calls. Explicit fresh scoped authorization must return True.

        Claimed entries never automatically return to reserved (including crashes).
        Future dispatch integration must recheck binding/opt-outs/capabilities here.
        """
        if authorize is None: return None
        with self.connection(True) as db:
            rows=[(table,row) for table in ('mailing_claims','mailing_test_claims') for row in db.execute('SELECT * FROM '+table+' WHERE campaign_id=? AND status=? ORDER BY rowid', (campaign_id, 'reserved')).fetchall()]
            for table,row in rows:
                item = json.loads(row['data'])
                if item.get('channel') == 'email': item.setdefault('subject', '')
                outbound_text(item['channel'],item.get('text'))
                if authorize(dict(item)) is not True: continue
                token = uuid.uuid4().hex
                db.execute('UPDATE '+table+' SET status=?,claim_token=? WHERE id=?', ('claimed', token, row['id']))
                return dict(item, status='claimed', claim_token=token)
        return None

    def record_unknown(self, claim_id, claim_token, evidence=None):
        text(claim_token, 128)
        with self.connection(True) as db:
            changed=0
            for table in ('mailing_claims','mailing_test_claims'):
                row=db.execute('SELECT data FROM '+table+' WHERE id=? AND claim_token=? AND status=?',(claim_id,claim_token,'claimed')).fetchone()
                if row is None: continue
                stored=json.loads(row['data']); stored['evidence']=safe_evidence(evidence)
                changed+=db.execute('UPDATE '+table+' SET status=?,data=? WHERE id=? AND claim_token=? AND status=?', ('quarantined',encode(stored),claim_id,claim_token,'claimed')).rowcount
            if changed!=1:
                raise Conflict('Claim token/state mismatch')

    def accept_test_claim(self, claim, receipt):
        stored={key:value for key,value in claim.items() if key!='claim_token'}
        stored.update(status='accepted',provider_message_id=receipt['provider_message_id'])
        stored['evidence']=safe_evidence(dict(stage='provider_receipt',error_code='none',send_invoked=True,provider_accepted=True))
        with self.connection(True) as db:
            # Legacy action replays may still claim a pre-upgrade reserved row.
            changed=sum(db.execute('UPDATE '+table+' SET status=?,data=? WHERE id=? AND claim_token=? AND status=?', ('accepted',encode(stored),claim['id'],claim['claim_token'],'claimed')).rowcount for table in ('mailing_claims','mailing_test_claims'))
            if changed!=1:raise Conflict('Claim changed')

    def use_template(self, ident):
        text(ident, 128, 'template id')
        with self.connection(True) as db:
            if not db.execute('UPDATE mailing_templates SET last_used_at=?,revision=revision+1 WHERE id=?', (now(), ident)).rowcount:
                raise KeyError(ident)
            return dict(db.execute('SELECT * FROM mailing_templates WHERE id=?', (ident,)).fetchone())
