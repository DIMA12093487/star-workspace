"""Scoped local conversations; no provider calls or send operations."""
from datetime import datetime, timezone
import json
import re
import uuid
from lead_workspace import channels, encode, now


class ThreadStore:
    """ingest is server-adapter-only; never expose it as a browser write route.

    The adapter must verify the account and resolve the selected endpoint to peer.
    bind requires explicit approval; account/peer are opaque identifiers, not paths.
    """
    def __init__(self, repository):
        self.repository = repository
        with repository.connection() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS workspace_threads(
                    id TEXT PRIMARY KEY, lead_id TEXT NOT NULL REFERENCES workspace_leads(id),
                    provider TEXT NOT NULL, account_id TEXT NOT NULL, peer_id TEXT NOT NULL,
                    endpoint TEXT NOT NULL, approved_at TEXT NOT NULL, coverage TEXT NOT NULL DEFAULT '{}',
                    UNIQUE(lead_id,provider,account_id,peer_id,endpoint));
                CREATE TABLE IF NOT EXISTS workspace_messages(
                    thread_id TEXT NOT NULL REFERENCES workspace_threads(id), message_id TEXT NOT NULL,
                    payload TEXT NOT NULL, PRIMARY KEY(thread_id,message_id));
            ''')

    def contact_history_page(self, *, after='', limit=200):
        """Read-only, body-free thread evidence, independent of lead retention.

        Only a non-failed, non-deleted stored outgoing event is positive evidence.
        Coverage never converts missing events into a global negative claim.
        """
        if not isinstance(after, str) or type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError('Invalid history page')
        with self.repository.connection(read_only=True) as db:
            db.execute('PRAGMA query_only=ON')
            rows = db.execute('''
                SELECT t.id AS cursor,t.id,t.lead_id,t.provider,t.account_id,
                       t.peer_id,t.endpoint,
                       (SELECT json_extract(m.payload,'$.timestamp')
                        FROM workspace_messages m WHERE m.thread_id=t.id
                          AND json_extract(m.payload,'$.direction')='outgoing'
                          AND coalesce(json_extract(m.payload,'$.failed'),0)=0
                          AND coalesce(json_extract(m.payload,'$.deleted'),0)=0
                        ORDER BY julianday(json_extract(m.payload,'$.timestamp')) DESC,
                                 m.message_id DESC LIMIT 1) AS last_outgoing,
                       EXISTS(SELECT 1 FROM workspace_messages m WHERE m.thread_id=t.id
                          AND json_extract(m.payload,'$.direction')='outgoing'
                          AND json_extract(m.payload,'$.failed')=1) AS failed_observed
                FROM workspace_threads t WHERE t.id > ? ORDER BY t.id LIMIT ?
            ''', (after, limit + 1)).fetchall()
        return dict(items=[dict(r) for r in rows[:limit]],
                    next_cursor=rows[limit-1]['cursor'] if len(rows) > limit else None)

    def bind(self, lead_id, provider, account_id, peer_id, endpoint, approved):
        lead = self.repository.get(lead_id)
        if approved is not True or provider not in {'telegram','whatsapp','email','vk'}:
            raise ValueError('Explicit scoped approval required')
        for value in (account_id,peer_id):
            if not isinstance(value,str) or not re.fullmatch(r'[\w@:+.\-]{1,200}',value) or '..' in value:
                raise ValueError('Invalid opaque identity')
        if endpoint not in channels(lead['facts']).get(provider,[]):
            raise ValueError('Endpoint is not published on selected lead')
        with self.repository.connection() as db:
            db.execute('INSERT OR IGNORE INTO workspace_threads(id,lead_id,provider,account_id,peer_id,endpoint,approved_at) VALUES(?,?,?,?,?,?,?)',
                       (str(uuid.uuid4()),lead_id,provider,account_id,peer_id,endpoint,now()))
            return db.execute('SELECT id FROM workspace_threads WHERE lead_id=? AND provider=? AND account_id=? AND peer_id=? AND endpoint=?',
                              (lead_id,provider,account_id,peer_id,endpoint)).fetchone()[0]

    def read(self, thread_id, *, root_message_id=None):
        with self.repository.connection() as db:
            row = db.execute('SELECT * FROM workspace_threads WHERE id=?',(thread_id,)).fetchone()
            if row is None: raise KeyError('Thread not found')
            result = dict(row)
            result['coverage'] = json.loads(result['coverage'])
            result['messages'] = [json.loads(x[0]) for x in db.execute('SELECT payload FROM workspace_messages WHERE thread_id=?',(thread_id,))]
        if root_message_id is not None:
            if result['provider']!='email': raise ValueError('Email root requires email binding')
            epochs={name:meta['uidvalidity'] for name,meta in result['coverage'].get('mailboxes',{}).items()}
            if not epochs and result['coverage'].get('uidvalidity'): epochs={'INBOX':result['coverage']['uidvalidity']}
            result['messages']=select_email_chain(result['messages'],result['endpoint'],root_message_id,epochs)
            result['root_message_id']=root_message_id
            result['coverage']=dict(result['coverage'],complete=False,history_complete=False,scope='selected_message_id_chain')
        result['messages'].sort(key=lambda m:(instant(m['timestamp']),str(m['id'])))
        result['reply'] = reply_state(result['messages'],result['coverage'])
        result['outbound_allowed'] = False
        return result

    def for_lead(self, lead_id):
        self.repository.get(lead_id)
        with self.repository.connection() as db:
            ids = [x[0] for x in db.execute('SELECT id FROM workspace_threads WHERE lead_id=? ORDER BY provider,account_id,id',(lead_id,))]
        return [self.read(x) for x in ids]

    def ingest(self, thread_id, scope, messages, coverage):
        thread = self.read(thread_id)
        if any(scope.get(k)!=thread[k] for k in ('lead_id','provider','account_id','peer_id')):
            raise ValueError('Thread scope mismatch')
        if not isinstance(messages,list) or len(messages)>5000 or not isinstance(coverage,dict):
            raise ValueError('Invalid bounded snapshot')
        validate_coverage(coverage)
        clean = []
        for message in messages:
            if not isinstance(message,dict) or message.get('direction') not in {'incoming','outgoing'}:
                raise ValueError('Invalid provider event')
            opaque_id(message.get('id'))
            if instant(message.get('timestamp')) > datetime.now(timezone.utc):
                raise ValueError('Future provider event')
            validate_email_metadata(message)
            if thread['provider']=='email' and (not all(k in message for k in ('message_id','uidvalidity','addresses')) or thread['endpoint'] not in message['addresses']):
                raise ValueError('Email event must match verified endpoint and epoch')
            for key in ('deleted','edited','failed'):
                if key in message and type(message[key]) is not bool: raise ValueError('Invalid event flag')
            if not isinstance(message.get('text',''),str) or len(message.get('text',''))>200000:
                raise ValueError('Invalid message text')
            clean.append({k:v for k,v in message.items() if k in {'id','direction','timestamp','text','deleted','edited','failed','message_id','in_reply_to','references','uidvalidity','addresses','mailbox'}})
        reconciliation=coverage.get('reconcile')
        if reconciliation is not None:
            if thread['provider']!='telegram': raise ValueError('Wrong reconciliation provider')
            observed=set(reconciliation['observed_ids'])
            if any(m['id'] not in observed for m in clean) or len({m['id'] for m in clean})!=len(clean):
                raise ValueError('Snapshot IDs mismatch')
        with self.repository.connection() as db:
            if reconciliation is not None:
                present={m['id'] for m in clean}
                for storage_id,payload in db.execute('SELECT message_id,payload FROM workspace_messages WHERE thread_id=?',(thread_id,)).fetchall():
                    old=json.loads(payload)
                    if not re.fullmatch(r'[1-9][0-9]*',old['id']): raise ValueError('Invalid stored Telegram ID')
                    if int(old['id'])>=reconciliation['min_id'] and old['id'] not in present:
                        old['deleted']=True
                        db.execute('UPDATE workspace_messages SET payload=? WHERE thread_id=? AND message_id=?',(encode(old),thread_id,storage_id))
            for message in clean:
                storage_id = encode([message['uidvalidity'],message['id']]) if thread['provider']=='email' else message['id']
                db.execute('INSERT INTO workspace_messages VALUES(?,?,?) ON CONFLICT(thread_id,message_id) DO UPDATE SET payload=excluded.payload',
                           (thread_id,storage_id,encode(message)))
            db.execute('UPDATE workspace_threads SET coverage=? WHERE id=?',(encode(coverage),thread_id))



def select_email_chain(messages, verified_endpoint, root_message_id, uidvalidity):
    """Select only exact-address, same-epoch descendants of a verified root.

    The adapter supplies parsed addresses/References and verifies the endpoint.
    Subject is intentionally ignored; this helper does not authorize mailbox reads.
    A missing root event is allowed when a descendant explicitly references it.
    """
    validate_email_metadata(dict(addresses=[verified_endpoint],message_id=root_message_id))
    if isinstance(uidvalidity,dict):
        if len(uidvalidity)>2: raise ValueError('Invalid mailbox epoch map')
        for folder,epoch in uidvalidity.items():
            opaque_id(folder); validate_email_metadata(dict(uidvalidity=epoch))
    else: validate_email_metadata(dict(uidvalidity=uidvalidity))
    if not isinstance(messages,list) or len(messages)>5000: raise ValueError('Invalid bounded email snapshot')
    for message in messages:
        if not isinstance(message,dict): raise ValueError('Invalid email event')
        validate_email_metadata(message)
    eligible = [m for m in messages if isinstance(m,dict)
                and isinstance(m.get('addresses'),list)
                and verified_endpoint in m['addresses']
                and m.get('uidvalidity') == (uidvalidity.get(m.get('mailbox','INBOX')) if isinstance(uidvalidity,dict) else uidvalidity)
                and isinstance(m.get('message_id'),str) and m['message_id']]
    connected = {root_message_id}
    selected = set()
    while True:
        previous = len(selected)
        for index, message in enumerate(eligible):
            refs = message.get('references',[])
            if not isinstance(refs,list): continue
            parents = [x for x in refs if isinstance(x,str)]
            if isinstance(message.get('in_reply_to'),str): parents.append(message['in_reply_to'])
            if message['message_id'] in connected or connected.intersection(parents):
                selected.add(index)
                connected.add(message['message_id'])
        if len(selected) == previous: break
    return [m for i,m in enumerate(eligible) if i in selected]


def opaque_id(value):
    if not isinstance(value,str) or not re.fullmatch(r'[\w@:+.<>\-]{1,512}',value) or '..' in value:
        raise ValueError('Invalid opaque identity')


def validate_email_metadata(message):
    if 'mailbox' in message: opaque_id(message['mailbox'])
    def header(value):
        if not isinstance(value,str) or len(value)>998 or not re.fullmatch(r'<[^<>\s@]+@[^<>\s@]+>',value):
            raise ValueError('Invalid message header ID')
    for key in ('message_id','in_reply_to'):
        if key in message: header(message[key])
    if 'references' in message:
        refs=message['references']
        if not isinstance(refs,list) or len(refs)>200: raise ValueError('Invalid References')
        for value in refs: header(value)
    if 'uidvalidity' in message:
        value=message['uidvalidity']
        if not isinstance(value,str) or not re.fullmatch(r'[1-9][0-9]{0,9}',value) or int(value)>4294967295:
            raise ValueError('Invalid UIDVALIDITY')
    if 'addresses' in message:
        values=message['addresses']
        if not isinstance(values,list) or len(values)>200 or any(not isinstance(v,str) or len(v)>320 or not re.fullmatch(r'[^\s<>@]+@[^\s<>@]+',v) for v in values):
            raise ValueError('Invalid parsed addresses')


def validate_coverage(coverage):
    if 'mailboxes' in coverage:
        boxes=coverage['mailboxes']
        if not isinstance(boxes,dict) or len(boxes)>2: raise ValueError('Invalid mailbox coverage')
        for folder,meta in boxes.items():
            opaque_id(folder)
            if not isinstance(meta,dict) or 'uidvalidity' not in meta: raise ValueError('Missing mailbox epoch')
            validate_email_metadata(dict(uidvalidity=meta['uidvalidity']))
            if 'limited' in meta and type(meta['limited']) is not bool: raise ValueError('Invalid mailbox bound')
    if 'reconcile' in coverage:
        r=coverage['reconcile']
        if not isinstance(r,dict) or set(r)!={'kind','min_id','observed_ids'} or r['kind']!='telegram_latest_ids':
            raise ValueError('Invalid reconciliation')
        if type(r['min_id']) is not int or not 1<=r['min_id']<=2147483647:
            raise ValueError('Invalid reconciliation bound')
        ids=r['observed_ids']
        if not isinstance(ids,list) or len(ids)>50 or any(not isinstance(i,str) or not re.fullmatch(r'[1-9][0-9]{0,9}',i) or not r['min_id']<=int(i)<=2147483647 for i in ids) or len(set(ids))!=len(ids):
            raise ValueError('Invalid reconciliation IDs')
        if coverage.get('complete') is not True or coverage.get('error'):
            raise ValueError('Reconciliation needs successful complete window')
        if not ids and coverage.get('history_complete') is not True:
            raise ValueError('Empty window is not history proof')
        if r['min_id'] != (1 if coverage.get('history_complete') is True else min(map(int,ids))):
            raise ValueError('Reconciliation bound lacks evidence')
    for key in ('complete','history_complete'):
        if key in coverage and type(coverage[key]) is not bool: raise ValueError('Invalid coverage flag')
    if 'error' in coverage and (not isinstance(coverage['error'],str) or not re.fullmatch(r'[a-z_]{1,80}',coverage['error'])):
        raise ValueError('Expected safe coverage error code')
    bounds=[instant(coverage[k]) for k in ('since','through','checked_at') if k in coverage]
    if bounds != sorted(bounds) or any(t>datetime.now(timezone.utc) for t in bounds):
        raise ValueError('Invalid coverage bounds')
    if coverage.get('complete') and not all(k in coverage for k in ('since','through','checked_at')):
        raise ValueError('Complete coverage requires bounds and check time')


def instant(value):
    if not isinstance(value,str) or len(value)>64: raise ValueError('Invalid timestamp')
    parsed = datetime.fromisoformat(value.replace('Z','+00:00'))
    if parsed.tzinfo is None: raise ValueError('Timezone required')
    return parsed.astimezone(timezone.utc)


def reply_state(messages, coverage, clock=None, stale_seconds=900):
    clock = clock or datetime.now(timezone.utc)
    events = [m for m in messages if not m.get('deleted') and not m.get('failed')]
    def event_order(m):
        return (instant(m['timestamp']),int(m['id']) if coverage.get('reconcile') else str(m['id']))
    events.sort(key=event_order)
    outgoing = [m for m in events if m['direction']=='outgoing']
    incoming = [m for m in events if m['direction']=='incoming']
    last_out = outgoing[-1] if outgoing else None
    last_in = incoming[-1] if incoming else None
    checked = coverage.get('checked_at')
    through = coverage.get('through')
    stale = any(not stamp or not 0 <= (clock-instant(stamp)).total_seconds() <= stale_seconds for stamp in (checked,through))
    state = 'not_checked'
    complete = bool(coverage.get('complete') is True and not coverage.get('error') and coverage.get('since') and through and not stale)
    if complete:
        complete = instant(coverage['since']) <= instant(through) <= instant(checked) <= clock
    observed_reply = bool(last_in and (not last_out or instant(last_in['timestamp'])>instant(last_out['timestamp'])
        or (coverage.get('reconcile') and event_order(last_in)>event_order(last_out))))
    def covered(event):
        r=coverage.get('reconcile')
        return (not r or event['id'] in r['observed_ids']) and instant(coverage['since'])<=instant(event['timestamp'])<=instant(through)
    if complete:
        if observed_reply and covered(last_in): state = 'replied'
        elif not last_out and not last_in and coverage.get('history_complete') is True: state = 'not_contacted'
        elif last_out and not observed_reply and covered(last_out): state = 'waiting'
    return dict(state=state,stale=stale,checked_at=checked,
                observed_reply=observed_reply,freshness='stale' if stale else 'current' if complete else 'partial',
                last_incoming=last_in['timestamp'] if last_in else None,
                last_outgoing=last_out['timestamp'] if last_out else None,
                last_contact=events[-1]['timestamp'] if events else None,
                coverage=coverage)
