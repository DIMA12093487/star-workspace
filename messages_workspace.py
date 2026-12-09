"""Passive saved-history projection and strictly local manual contact validation.

No repository, sessions, providers or filesystem are opened at module import.
Saved point identities are (source, literal key), never name/site/phone merges.
"""
import re
from urllib.parse import urlsplit
from lead_workspace import channels

PROVIDERS = {'telegram', 'whatsapp', 'vk', 'email'}
SOURCES = {'maps':'yandex', 'google_maps':'google', 'dgis':'2gis'}


def manual_facts(payload, *, allow_no_channels=False):
    extra={'address':500,'city':200,'category':300,'site':2048} if allow_no_channels else {}
    if not isinstance(payload, dict) or set(payload) - ({'name','contact_name','channels','notes'}|extra.keys()|({'yandex_card'} if allow_no_channels else set())):
        raise ValueError('Unsupported manual contact fields')
    facts = {}
    for key in ('name', 'contact_name'):
        value = payload.get(key, '')
        if not isinstance(value, str) or len(value) > 300 or any(ord(c) < 32 for c in value):
            raise ValueError('Invalid contact name')
        if key == 'name' and not value.strip(): raise ValueError('Contact name required')
        if value: facts[key] = value
    for key,limit in extra.items():
        value=payload.get(key,'')
        if not isinstance(value,str) or len(value)>limit or any(ord(c)<32 for c in value):raise ValueError('Invalid lead field')
        if value and key=='site':
            u=urlsplit(value)
            if u.scheme not in ('https','http') or not u.hostname or u.username or u.password or any(c.isspace() for c in value):raise ValueError('Invalid website')
        if value:facts[key]=value
    if 'yandex_card' in payload:
        from lead_yandex_fill import unseal
        facts['yandex_card']=unseal(payload['yandex_card'])
    selected = payload.get('channels')
    if not isinstance(selected, dict) or (not selected and not allow_no_channels) or set(selected) - PROVIDERS:
        raise ValueError('Explicit supported channels required')
    count = 0
    for provider, endpoints in selected.items():
        if not isinstance(endpoints, list) or len(endpoints) > 30:
            raise ValueError('Expected bounded endpoint list')
        values = []
        for endpoint in endpoints:
            validate_endpoint(provider, endpoint)
            if endpoint not in values: values.append(endpoint)
        if values: facts[provider] = values
        count += len(values)
    if not count and not allow_no_channels: raise ValueError('At least one endpoint required')
    facts['contact_origin'] = 'manual_unverified'
    return facts


def validate_endpoint(provider, endpoint):
    """Validate syntax only; retain literal approved endpoint, never infer existence."""
    if not isinstance(endpoint, str) or not 1 <= len(endpoint) <= 2048 or endpoint != endpoint.strip() or any(c.isspace() or ord(c) < 32 for c in endpoint):
        raise ValueError('Invalid endpoint')
    if provider == 'email':
        if len(endpoint) > 320 or not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,63}", endpoint):
            raise ValueError('Invalid email')
        if '..' in endpoint or endpoint.startswith('.') or '.@' in endpoint: raise ValueError('Invalid email')
        return
    if provider == 'telegram' and re.fullmatch(r'@[A-Za-z][A-Za-z0-9_]{3,31}', endpoint): return
    url = urlsplit(endpoint)
    if url.scheme != 'https' or url.username or url.password or url.port or url.fragment:
        raise ValueError('Expected public HTTPS contact endpoint')
    host, path = url.hostname, url.path
    if provider == 'telegram':
        valid = host in {'t.me','telegram.me','www.t.me'} and not url.query and re.fullmatch(r'/[A-Za-z][A-Za-z0-9_]{3,31}/?', path)
    elif provider == 'whatsapp':
        valid = ((host == 'wa.me' and re.fullmatch(r'/[1-9][0-9]{6,14}/?', path) and not url.query)
                 or (host == 'api.whatsapp.com' and path == '/send' and re.fullmatch(r'phone=[1-9][0-9]{6,14}', url.query)))
    elif provider == 'vk':
        # Personal and community public endpoints are both legitimate contacts.
        valid = host in {'vk.com','www.vk.com','m.vk.com','vk.ru','www.vk.ru'} and not url.query and re.fullmatch(r'/[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}/?', path)
    else: valid = False
    if not valid: raise ValueError('Invalid public contact endpoint')


def saved_points(job):
    """Same provenance/accepted-set rules as LeadWorkspace.import_selected."""
    if not isinstance(job, dict): raise ValueError('Saved job required')
    kind = job.get('kind', 'maps')
    if not isinstance(kind, str) or kind not in SOURCES or not isinstance(job.get('id'), str) or not job['id'] or not isinstance(job.get('created_at'), str) or not job['created_at']:
        raise ValueError('Job provenance required')
    rows = job.get('results', [])
    if not isinstance(rows, list) or any(not isinstance(r, dict) or not isinstance(r.get('key'), str) or not r['key'] for r in rows):
        raise ValueError('Invalid saved results')
    if len({r['key'] for r in rows}) != len(rows): raise ValueError('Ambiguous saved point keys')
    return SOURCES[kind], [r for r in rows if ('accepted' not in r or r['accepted'] is True) and r.get('excluded') is not True and r.get('rejected') is not True]


def thread_metadata(thread):
    # Message bodies remain in scoped lead detail, never in the unified index.
    return {k:v for k,v in thread.items() if k != 'messages'}


class MessagesWorkspace:
    def __init__(self, lead_api, jobs_reader, *, mailing_history=None, history_candidates=None):
        self.lead_api = lead_api
        self.repository = lead_api.repository
        self.jobs_reader = jobs_reader
        self.mailing_history = mailing_history
        self.history_candidates = history_candidates

    def contacts(self, filters=None):
        filters = filters or {}
        provider = filters.get('provider', '')
        if provider and provider not in PROVIDERS: raise ValueError('Invalid provider')
        query = filters.get('q', '')
        if not isinstance(query, str) or len(query) > 1000: raise ValueError('Invalid query')
        from messages_contact_history import ContactHistory, canonical_endpoint
        history = ContactHistory(self.lead_api.threads, self.mailing_history)
        from history_service import overlay_contact_history, numeric_history_rows
        projection = self.history_candidates() if self.history_candidates else dict(items=[],coverage=[])
        overlay_contact_history(history,projection)
        # Read the durable imported/manual set independently of parser retention.
        items = {}
        persisted_jobs = {}
        for lead in self.repository.list():
            persisted_jobs[lead['id']] = {o['job_id'] for o in lead['occurrences']}
            item = dict(lead, lead_id=lead['id'], source=lead['provider'], key=lead['point_key'],
                        job_id=lead['occurrences'][-1]['job_id'], imported=True,
                        threads=history.by_lead.get(lead['id'], []),
                        outbound_allowed=False)
            items[(lead['provider'], lead['point_key'])] = item
        if self.jobs_reader is None: raise RuntimeError('saved_history_unavailable')
        jobs = self.jobs_reader()
        if not isinstance(jobs, (list, tuple)): jobs = list(jobs)
        for job in sorted(jobs, key=lambda j:(str(j.get('created_at','')), str(j.get('id',''))) if isinstance(j,dict) else ('','')):
            try: source, points = saved_points(job)
            except ValueError: continue  # Non-parser jobs and invalid provenance are not contacts.
            for facts in points:
                from social_contact_overlay import apply_saved_social_contacts
                facts = apply_saved_social_contacts(facts, self.repository.path.parent)
                identity = (source, facts['key'])
                occurrence = dict(job_id=job['id'], search_date=job['created_at'], facts=facts, settings=job.get('settings', {}))
                if identity not in items:
                    items[identity] = dict(id='saved:' + source + ':' + facts['key'], source=source,
                                           key=facts['key'], imported=False, occurrences=[], threads=[],
                                           status='new', priority=0, outbound_allowed=False)
                item = items[identity]
                if not any(o['job_id'] == occurrence['job_id'] and o['facts'] == facts and o['settings'] == occurrence['settings'] for o in item['occurrences']):
                    item['occurrences'].append(occurrence)
                item['occurrences'].sort(key=lambda o:(o['search_date'],o['job_id']))
                latest = item['occurrences'][-1]
                item.update(facts=latest['facts'], search_date=latest['search_date'], job_id=latest['job_id'], channels=channels(latest['facts']))
        represented = {(p, canonical_endpoint(p, value)) for item in items.values()
                       for p, endpoints in item['channels'].items() for value in endpoints}
        for item in history.history_only(represented):
            items[('contact_history', item['key'])] = item
        numeric_leads = {i['facts'].get('dialog_origin'):i for i in items.values()
                         if i['facts'].get('dialog_origin') and not i['channels'].get('telegram')}
        for item in numeric_history_rows(projection):
            lead = numeric_leads.get(item['id'])
            if lead:
                item.update(lead_id=lead['id'], revision=lead['revision'], status=lead['status'])
                if provider == 'telegram':
                    items.pop(('manual',lead['key']), None)
            items[('telegram_history',item['key'])] = item
        result = []
        for item in items.values():
            item.setdefault('history_only', False)
            if not item['history_only']:
                item['needs_import'] = item['job_id'] not in persisted_jobs.get(item.get('lead_id'), set())
            if item['source'] != 'telegram_history': history.project(item, provider)
            if provider and provider not in item['channels']: continue
            facts = item['facts']
            search = [str(facts.get(k, '')) for k in ('name','contact_name','address','city')]
            search.extend(v for endpoints in item['channels'].values() for v in endpoints)
            if query and query.casefold() not in ' '.join(search).casefold(): continue
            result.append(item)
        return sorted(result, key=lambda item:(item.get('search_date') or '', item['id']), reverse=True)
