"""Passive bounded evidence join. No provider, credential, filesystem or send access."""
import hashlib
from urllib.parse import urlsplit, parse_qs

PAGE_SIZE = 200
MAX_PAGES = 25


def canonical_endpoint(provider, endpoint):
    # Validate the literal before canonicalizing; no display names or phone inference.
    from messages_workspace import validate_endpoint
    try:
        validate_endpoint(provider, endpoint)
    except (ValueError, TypeError):
        return None
    if provider == 'email':
        from mailing_campaign_http import canonical_email
        return canonical_email(endpoint)
    if provider == 'telegram':
        name = endpoint[1:] if endpoint.startswith('@') else urlsplit(endpoint).path.strip('/')
        if name.casefold() in {'share','joinchat','login','proxy','socks','addstickers','addemoji','invoice','boost'}:
            return None
        return '@' + name.casefold()
    url = urlsplit(endpoint)
    if provider == 'whatsapp':
        phone = parse_qs(url.query)['phone'][0] if url.query else url.path.strip('/')
        return 'https://wa.me/' + phone
    if provider == 'vk':
        path = url.path.strip('/').casefold()
        if path in {'feed','im','login','join','settings','search','away.php'}:
            return None
        return 'https://vk.com/' + path
    return None


def read_pages(store):
    rows, cursor = [], ''
    if store is None:
        return rows, 'not_configured'
    try:
        for _ in range(MAX_PAGES):
            page = store.contact_history_page(after=cursor, limit=PAGE_SIZE)
            rows.extend(page['items'])
            next_cursor = page['next_cursor']
            if next_cursor is None:
                return rows, 'bounded_scan_complete'
            if not isinstance(next_cursor, str) or next_cursor <= cursor:
                return rows, 'unavailable'
            cursor = next_cursor
        return rows, 'truncated'
    except Exception:
        # Do not leak storage errors, account identifiers or private payloads.
        return rows, 'unavailable'


class ContactHistory:
    def __init__(self, threads, mailings=None):
        thread_rows, thread_scan = read_pages(threads)
        mailing_rows, mailing_scan = read_pages(mailings)
        self.coverage = dict(threads=thread_scan, mailings=mailing_scan,
                             scope='local_saved_only', complete=False)
        self.endpoints = {}
        self.by_lead = {}
        peer_endpoints = {}
        for row in thread_rows:
            provider = row['provider']
            endpoint = canonical_endpoint(provider, row['endpoint'])
            if not endpoint:
                continue
            identity = (provider, endpoint)
            # Peer IDs may be account scoped. Never join one account's opaque ID
            # through another account. Endpoint evidence itself IS cross-account.
            peer_endpoints.setdefault((provider, row['account_id'], row['peer_id']), set()).add(identity)
            self.by_lead.setdefault(row['lead_id'], []).append(
                {k:row[k] for k in ('id','provider','account_id','endpoint')})
            record = self.record(identity)
            if row.get('last_outgoing'):
                record['outgoing_threads'] += 1
                from message_threads import instant
                stamp = row['last_outgoing']
                self.observe_account(record,row['account_id'],'outgoing_threads',stamp)
                if not record['last_outgoing'] or instant(stamp) > instant(record['last_outgoing']):
                    record['last_outgoing'] = stamp
            if row.get('failed_observed'):
                record['failed_records'] += 1
            record['sources'].add('stored_thread')
        for row in mailing_rows:
            provider, recipient = row['provider'], row['recipient']
            endpoint = canonical_endpoint(provider, recipient)
            identity = (provider, endpoint) if endpoint else None
            if identity is None and isinstance(recipient, str) and recipient.startswith(provider + ':'):
                candidates = peer_endpoints.get((provider, row['account_id'], recipient[len(provider)+1:]), set())
                # Ambiguous historical aliases are not identity proof.
                if len(candidates) == 1:
                    identity = next(iter(candidates))
            if identity is None:
                continue
            record = self.record(identity)
            status = row['status']
            if (status == 'accepted' and row.get('receipt_present')) or (
                    status in {'accepted','quarantined','retry_authorized'} and row.get('provider_accepted') == 1):
                record['accepted_records'] += 1
                self.observe_account(record,row['account_id'],'accepted_records')
            elif status in {'claimed','quarantined','retry_authorized','accepted'}:
                record['unknown_records'] += 1
            elif status in {'failed','rejected'}:
                record['failed_records'] += 1
            else:
                record['pending_records'] += 1
            record['sources'].add('mailing_claim')

    @staticmethod
    def observe_account(record, account_id, field, stamp=None, candidate=None):
        if not isinstance(account_id,str) or not account_id:
            return
        entry = record.setdefault('by_account',{}).setdefault(account_id,dict(account_id=account_id))
        entry[field] = entry.get(field,0)+1
        if candidate:
            entry.setdefault('telegram_history_evidence',[]).append(candidate)
        if stamp:
            from message_threads import instant
            if not entry.get('last_outgoing') or instant(stamp)>instant(entry['last_outgoing']):
                entry['last_outgoing']=stamp

    def record(self, identity):
        if identity not in self.endpoints:
            self.endpoints[identity] = dict(outgoing_threads=0, accepted_records=0,
                unknown_records=0, failed_records=0, pending_records=0,
                last_outgoing=None, sources=set())
        return self.endpoints[identity]

    def project(self, item, provider=''):
        evidence = []
        seen = set()
        for channel, endpoints in item['channels'].items():
            if provider and channel != provider:
                continue
            for value in endpoints:
                endpoint = canonical_endpoint(channel, value)
                identity = (channel, endpoint)
                if not endpoint or identity in seen:
                    continue
                seen.add(identity)
                record = self.endpoints.get(identity)
                if record:
                    evidence.append(dict(provider=channel, endpoint=endpoint,
                        **{k:v for k,v in record.items() if k not in {'sources','by_account'}},
                        sources=sorted(record['sources']), by_account=list(record.get('by_account',{}).values())))
        accepted = any(r['accepted_records'] for r in evidence)
        outgoing = any(r['outgoing_threads'] or r.get('telegram_history_outgoing_records',0) for r in evidence)
        state = 'accepted' if accepted else 'outgoing_observed' if outgoing else 'unknown'
        item.update(contacted=True if accepted or outgoing else None, history_state=state,
                    contact_history=dict(state=state, contacted=True if accepted or outgoing else None,
                        evidence=evidence, coverage=self.coverage, delivery_confirmed=False,
                        absence_means='not_proven', match_scope='provider_endpoint_all_accounts'))

    def history_only(self, represented):
        for (provider, endpoint), record in sorted(self.endpoints.items()):
            if (provider, endpoint) in represented:
                continue
            ident = 'history:' + hashlib.sha256((provider + '\0' + endpoint).encode()).hexdigest()
            yield dict(id=ident, source='contact_history', key=ident, imported=False,
                history_only=True, needs_import=False, job_id=None, occurrences=[], threads=[],
                status='new', priority=0, outbound_allowed=False,
                search_date=None, facts={'name':endpoint, provider:[endpoint]},
                channels={provider:[endpoint]})
