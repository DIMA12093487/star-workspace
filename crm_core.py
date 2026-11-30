"""Local CRM ledger. All persistence shares Store.db and Store.lock.

Public methods own one transaction; private helpers never commit or acquire
another subsystem's lock. Sources are immutable evidence, not CRM sales.
"""
import json
import re
import unicodedata
import ipaddress
from urllib.parse import urlsplit
import uuid
from datetime import datetime, timezone, timedelta


class CRMConflict(RuntimeError):
    pass


def _now():
    return datetime.now(timezone.utc).isoformat()


def _copy(value):
    return json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))


def _text(value, required=False, cap=4000):
    if not isinstance(value, str) or len(value) > cap or any(ord(c) < 32 and c not in '\n\t' for c in value):
        raise ValueError('Некорректный текст')
    if required and not value.strip():
        raise ValueError('Нужен непустой текст')
    return value


STAGES = [dict(id=i, title=t, color=c) for i, t, c in (
    ('new', 'Новый контакт', '#dbeafe'),
    ('contacted', 'Контакт установлен', '#bfdbfe'),
    ('trial', 'Пробный', '#ddd6fe'),
    ('negotiation', 'Согласование / договор', '#fde68a'),
    ('in_progress', 'Выполнение', '#a5f3fc'),
    ('awaiting_payment', 'Ожидаем оплату', '#fed7aa'),
    ('paid', 'Оплачено', '#bbf7d0'),
    ('historical', 'История по отчётам', '#d6e2e9'),
    ('hold', 'Отложено', '#e2e8f0'),
    ('lost', 'Отказ', '#fecaca'))]


def _money(value, nullable=False):
    if value is None and nullable:
        return None
    if type(value) is not int or not 0 <= value <= 9007199254740991:
        raise ValueError('Сумма должна быть целым неотрицательным числом копеек')
    return value


def _date(value, nullable=False):
    if value is None and nullable:
        return None
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:Z|[+-]\d{2}:\d{2})', value):
        raise ValueError('Нужны дата, время и часовой пояс')
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if parsed.utcoffset() is None:
            raise ValueError('Нет часового пояса')
        return parsed.astimezone(timezone.utc).isoformat()
    except (ValueError, OverflowError) as exc:
        raise ValueError('Некорректная дата') from exc


def _brand(value):
    return ''.join(c for c in unicodedata.normalize('NFKC', value).casefold() if c.isalnum())


def _safe_url(value):
    if not isinstance(value, str) or len(value) > 2048 or re.search(r'[\x00-\x20\x7f\\]', value):
        return None
    try:
        u = urlsplit(value)
        if u.scheme not in ('https', 'http') or not u.hostname or u.username or u.password or u.port not in (None, 80, 443):
            return None
        host = u.hostname.casefold()
        if host == 'localhost' or host.endswith(('.local', '.localhost', '.internal')) or '.' not in host:
            return None
        try:
            if not ipaddress.ip_address(host).is_global:
                return None
        except ValueError:
            if re.fullmatch(r'(?:0x[0-9a-f]+|[0-9]+)(?:\.(?:0x[0-9a-f]+|[0-9]+))*', host):
                return None
        return value
    except ValueError:
        return None


def _source_tokens(row):
    tokens = {'brand:' + _brand(row['name'])}
    for field in ('identity', 'key'):
        value = row.get(field)
        if isinstance(value, str) and value.startswith('org:'):
            tokens.add('org:' + value.split(':')[1])
    maps = row.get('maps_url')
    if _safe_url(maps) and urlsplit(maps).hostname in ('yandex.ru', 'yandex.com', 'maps.yandex.ru', 'maps.yandex.com', 'yandex.by', 'yandex.kz', 'yandex.uz'):
        match = re.search(r'/org/(?:[^/]+/)?(\d+)(?:/|$|[?#])', maps)
        if match:
            tokens.add('org:' + match[1])
    site = row.get('site')
    if _safe_url(site):
        host = urlsplit(site).hostname.casefold().removeprefix('www.')
        if host not in ('yandex.ru', 'yandex.com', 'google.com', 'docs.google.com', 't.me', 'vk.com', 'vk.ru', 'wa.me', '2gis.ru'):
            tokens.add('domain:' + host)
    return tokens


class Core:
    TABLES = ('customers', 'deals', 'tasks', 'employees', 'payments', 'expenses', 'events', 'sources', 'identities')

    def __init__(self, store):
        self.store = store
        self.db = store.db
        self.lock = store.lock
        with self.lock, self.db:
            for table in self.TABLES:
                self.db.execute('CREATE TABLE IF NOT EXISTS crm_' + table + ' (id TEXT PRIMARY KEY, data TEXT NOT NULL)')
            if not self._find('employees', 'local-owner'):
                self._put('employees', dict(id='local-owner', name='Дима', role='owner', active=True))

    def _rows(self, table):
        return [json.loads(r[0]) for r in self.db.execute('SELECT data FROM crm_' + table + ' ORDER BY rowid')]

    def _find(self, table, rid):
        if not isinstance(rid, str):
            raise ValueError('Некорректный идентификатор')
        row = self.db.execute('SELECT data FROM crm_' + table + ' WHERE id=?', (rid,)).fetchone()
        return json.loads(row[0]) if row else None

    def _get(self, table, rid):
        row = self._find(table, rid)
        if row is None:
            raise KeyError('Запись не найдена')
        return row

    def _put(self, table, row):
        self.db.execute('INSERT INTO crm_' + table + ' (id,data) VALUES (?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data',
                        (row['id'], json.dumps(row, ensure_ascii=False, allow_nan=False)))
        return row

    def _actor(self, actor):
        if not isinstance(actor, dict) or actor.get('role') not in ('owner', 'manager') or not isinstance(actor.get('id'), str):
            raise PermissionError('Нужен доверенный пользователь')
        if actor['role'] == 'owner' and actor['id'] != 'local-owner':
            raise PermissionError('Владелец не подтверждён')
        employee = self._find('employees', actor['id'])
        if not employee or not employee['active'] or employee['role'] != actor['role']:
            raise PermissionError('Пользователь не активен')
        return actor['role'] == 'owner'

    @staticmethod
    def _fields(body, required, optional=()):
        if not isinstance(body, dict) or set(body) - set(required) - set(optional) or set(required) - set(body):
            raise ValueError('Неверные поля действия')

    @staticmethod
    def _revision(row, body):
        revision = body['revision']
        if type(revision) is not int or revision < 0:
            raise ValueError('Некорректная версия')
        if row['revision'] != revision:
            raise CRMConflict('Запись изменена; обновите данные')

    def _assignment(self, body, actor, default):
        target = body.get('assigned_to', default)
        if actor['role'] != 'owner' and target != actor['id']:
            raise PermissionError('Назначение меняет только владелец')
        if target is not None:
            employee = self._find('employees', target)
            if not employee or not employee['active']:
                raise ValueError('Неизвестный или неактивный сотрудник')
        return target

    def _customer_visible(self, row, actor):
        return actor['role'] == 'owner' or row['assigned_to'] == actor['id'] or any(
            d['customer_id'] == row['id'] and d['assigned_to'] == actor['id'] for d in self._rows('deals'))

    def _scope(self, table, rid, actor):
        row = self._get(table, rid)
        allowed = self._customer_visible(row, actor) if table == 'customers' else (
            actor['role'] == 'owner' or row.get('assigned_to') == actor['id'])
        if not allowed:
            raise PermissionError('Запись не назначена пользователю')
        return row

    def _event(self, actor, row, event_type, data, entity='deal'):
        event = dict(id=uuid.uuid4().hex, type=event_type, actor_id=actor['id'],
                     created_at=_now(), entity=entity, entity_id=row['id'],
                     deal_id=row['id'] if entity == 'deal' else row.get('deal_id'), data=_copy(data))
        self._put('events', event)
        row.setdefault('history', []).append(event)
        return event

    def _balance(self, deal):
        received = sum(p['amount_kopeks'] for p in self._rows('payments') if p['deal_id'] == deal['id'])
        return received, None if deal['amount_kopeks'] is None else max(0, deal['amount_kopeks'] - received)

    def _deal_output(self, deal):
        row = _copy(deal)
        row['received_kopeks'], row['outstanding_kopeks'] = self._balance(deal)
        return row

    def _operation(self, table, payload):
        _text(payload['operation_key'], True, 200)
        existing = next((r for r in self._rows(table) if r['operation_key'] == payload['operation_key']), None)
        if existing and any(existing.get(k) != v for k, v in payload.items()):
            raise CRMConflict('Ключ операции уже использован с другими данными')
        return existing

    def _deal_values(self, body):
        for field in ('title', 'source', 'campaign_id'):
            if field in body:
                if field == 'campaign_id' and body[field] is None:
                    continue
                _text(body[field], required=field == 'title', cap=500)
        if 'amount_kopeks' in body:
            _money(body['amount_kopeks'], nullable=True)

    def _new_task(self, body, actor, rule_stage=None):
        _text(body['title'], True, 500)
        customer_id, deal_id = body.get('customer_id'), body.get('deal_id')
        if deal_id is not None:
            deal = self._scope('deals', deal_id, actor)
            if customer_id is not None and customer_id != deal['customer_id']:
                raise ValueError('Задача и сделка относятся к разным клиентам')
            customer_id = deal['customer_id']
        if customer_id is not None:
            self._scope('customers', customer_id, actor)
        row = dict(id=uuid.uuid4().hex, title=body['title'], customer_id=customer_id, deal_id=deal_id,
                   assigned_to=self._assignment(body, actor, actor['id']), due_at=_date(body.get('due_at'), True),
                   status='open', revision=0, created_at=_now(), completed_at=None, history=[])
        if rule_stage:
            row['rule_stage'] = rule_stage
        self._event(actor, row, 'task_created', {'rule_stage': rule_stage}, 'task')
        return self._put('tasks', row)

    def _stage_task(self, deal, actor):
        rules = {'new': ('Связаться с клиентом', 0), 'contacted': ('Уточнить следующий шаг', 1),
                 'trial': ('Подвести итоги пробного', 3), 'negotiation': ('Согласовать условия', 1),
                 'in_progress': ('Проверить ход выполнения', 3),
                 'awaiting_payment': ('Проверить поступление оплаты', 1), 'hold': ('Вернуться к обсуждению', 7)}
        stage = deal['stage']
        if stage not in rules or any(t.get('rule_stage') == stage and t['deal_id'] == deal['id'] for t in self._rows('tasks')):
            return
        title, days = rules[stage]
        self._new_task(dict(title=title, deal_id=deal['id'], assigned_to=deal['assigned_to'],
                            due_at=(datetime.now(timezone.utc) + timedelta(days=days)).isoformat()), actor, stage)

    def snapshot(self, actor):
        with self.lock:
            owner = self._actor(actor)
            customers = [r for r in self._rows('customers') if self._customer_visible(r, actor)]
            employees = [e for e in self._rows('employees') if owner or e['id'] == actor['id']]
            deals = [self._deal_output(d) for d in self._rows('deals') if owner or d['assigned_to'] == actor['id']]
            tasks = [t for t in self._rows('tasks') if owner or t['assigned_to'] == actor['id']]
            analytics = self._analytics(customers, deals, tasks, employees, owner)
            return dict(customers=customers, deals=deals, tasks=tasks, employees=employees, stages=_copy(STAGES), analytics=analytics,
                        meta=dict(scope='all' if owner else 'assigned', timezone='UTC',
                                  ledger_note='учёт в CRM с момента подключения; исторические оплаты не загружены',
                                  history_complete=False, messaging_automated=False))

    def _analytics(self, customers, deals, tasks, employees, owner):
        ids = {d['id'] for d in deals}
        payments = [p for p in self._rows('payments') if p['deal_id'] in ids]
        active = [d for d in deals if d['stage'] != 'lost' and not d.get('historical_only')]
        today = datetime.now(timezone.utc).date()
        now = datetime.now(timezone.utc)
        open_tasks = [t for t in tasks if t['status'] == 'open']
        cohort = [d for d in deals if not d.get('historical_only') and not (d['source'] == 'free_trial' and d['amount_kopeks'] == 0)]
        wins = [d for d in cohort if d['amount_kopeks'] is not None and d['amount_kopeks'] > 0 and d['received_kopeks'] >= d['amount_kopeks']]
        counts = dict(customers=len(customers), deals=len(deals), tasks_open=len(open_tasks),
                      tasks_done=sum(t['status'] == 'done' for t in tasks),
                      overdue=sum(t['due_at'] is not None and datetime.fromisoformat(t['due_at']) < now for t in open_tasks),
                      due_today=sum(t['due_at'] is not None and datetime.fromisoformat(t['due_at']).date() == today for t in open_tasks),
                      unscheduled=sum(t['due_at'] is None for t in open_tasks),
                      historical_contacts=sum(c['origin'] == 'google_base' for c in customers),
                      inbound_contacts=sum(c['origin'] == 'inbound' for c in customers),
                      cold_prospects=sum(c['origin'] == 'cold_prospect' for c in customers))
        series = {}
        for payment in payments:
            day = payment['paid_at'][:10]
            point = series.setdefault(day, dict(date=day, received_kopeks=0, payment_count=0))
            point['received_kopeks'] += payment['amount_kopeks']
            point['payment_count'] += 1
        employee_totals = []
        for employee in employees:
            own_deals = [d for d in deals if d['assigned_to'] == employee['id']]
            own_tasks = [t for t in open_tasks if t['assigned_to'] == employee['id']]
            employee_totals.append(dict(employee_id=employee['id'], name=employee['name'], deals_count=len(own_deals),
                                        tasks_open=len(own_tasks), received_kopeks=sum(d['received_kopeks'] for d in own_deals)))
        gaps = ['historical_payments_not_loaded', 'historical_acquisition_dates_unknown',
                'direct_cost_coverage_unknown', 'campaign_attribution_incomplete', 'employee_attribution_uses_current_assignment']
        result = dict(scope='all' if owner else 'assigned', counts=counts,
                      stage_counts={s['id']: sum(d['stage'] == s['id'] for d in deals) for s in STAGES},
                      received_kopeks=sum(p['amount_kopeks'] for p in payments),
                      outstanding_kopeks=sum(d['outstanding_kopeks'] or 0 for d in active),
                      outstanding_definition='Остаток известной стоимости по сделкам, кроме отказов; не подтверждённая банковская дебиторская задолженность',
                      unknown_priced_deals=sum(d['amount_kopeks'] is None for d in active),
                      sales_series=[series[k] for k in sorted(series)], employee_totals=employee_totals,
                      conversion=dict(numerator=len(wins), denominator=len(cohort), rate=len(wins) / len(cohort) if cohort else None,
                                      definition='Сделки с полной записанной оплатой / созданные в CRM сделки; бесплатные пробные исключены',
                                      cohort='Все локально созданные сделки с начала CRM, включая открытые и неизвестные по стоимости; не импортированные исторические контакты'),
                      data_gaps=gaps)
        from crm_report_history import metrics as report_metrics
        result['review_history']=report_metrics(deals)
        expenses = self._rows('expenses') if owner else []
        if owner:
            result['expenses_kopeks'] = sum(e['amount_kopeks'] for e in expenses)
            named={}
            kind_names={'ad':'Реклама','direct':'Прямые расходы','other':'Прочее'}
            for expense in expenses:
                name=expense.get('name') or kind_names[expense['kind']]
                item=named.setdefault(name,dict(name=name,amount_kopeks=0,count=0))
                item['amount_kopeks']+=expense['amount_kopeks'];item['count']+=1
            result['expense_name_totals']=[named[key] for key in sorted(named)]
            result['expense_totals'] = {kind: sum(e['amount_kopeks'] for e in expenses if e['kind'] == kind) for kind in ('ad', 'direct', 'other')}
        campaigns = sorted({d['campaign_id'] for d in deals if d['campaign_id']} | {e['campaign_id'] for e in expenses if e['campaign_id']})
        metrics = []
        for campaign in campaigns:
            selected = [d for d in deals if d['campaign_id'] == campaign]
            metric = dict(campaign_id=campaign, deals_count=len(selected), received_kopeks=sum(d['received_kopeks'] for d in selected),
                          profit_kopeks=None, romi=None, data_gaps=['direct_cost_coverage_unknown', 'attribution_is_manual', 'acquisition_cohort_unknown'])
            if owner:
                metric['ad_spend_kopeks'] = sum(e['amount_kopeks'] for e in expenses if e['campaign_id'] == campaign and e['kind'] == 'ad')
                metric['direct_costs_recorded_kopeks'] = sum(e['amount_kopeks'] for e in expenses if e['campaign_id'] == campaign and e['kind'] == 'direct')
            metrics.append(metric)
        result['campaign_metrics'] = metrics
        return result

    def sync_sources(self, records, actor):
        """Materialize trusted cached rows only; no reads/writes of legacy tables.

        Compute connected components before inserting, so a late brand/domain
        bridge does not create a second customer. Bridges between TWO existing
        canonical IDs fail atomically: deleting/reparenting established IDs
        needs an explicit, separately reviewed merge operation.
        """
        with self.lock, self.db:
            if not self._actor(actor):
                raise PermissionError('Объединение базы доступно владельцу')
            if not isinstance(records, list) or len(records) > 10000:
                raise ValueError('Нужен список доверенных источников')
            incoming = []
            try:
                records = _copy(records)
            except (ValueError, TypeError) as exc:
                raise ValueError('Источник не является допустимым JSON') from exc
            for raw in records:
                if not isinstance(raw, dict):
                    raise ValueError('Неверная строка источника')
                _text(raw.get('key'), True, 500)
                _text(raw.get('name'), True, 4000)
                if not _brand(raw['name']):
                    raise ValueError('Пустое имя компании')
                if not isinstance(raw.get('source_fields', {}), dict):
                    raise ValueError('Неверные оригинальные поля')
                for field in ('phones', 'emails'):
                    if not isinstance(raw.get(field, []), list) or any(not isinstance(v, str) for v in raw.get(field, [])):
                        raise ValueError('Неверные контакты источника')
                origin = raw.get('origin') or 'maps'
                _text(origin, True, 100)
                namespace = 'staging' if 'imported_at' in raw or 'origin_job_id' in raw else origin
                incoming.append((namespace + ':' + raw['key'], raw, _source_tokens(raw)))
            if not incoming:
                return dict(created=0, updated=0, duplicates=0)
            customers = {c['id']: c for c in self._rows('customers')}
            # Union-find nodes include existing customers and incoming records.
            parent = {}
            def root(node):
                parent.setdefault(node, node)
                if parent[node] != node:
                    parent[node] = root(parent[node])
                return parent[node]
            def union(a, b):
                parent[root(b)] = root(a)
            seen = {}
            for token in self._rows('identities'):
                seen[token['id']] = ('customer', token['customer_id'])
            for cid, customer in customers.items():
                node = ('customer', cid)
                root(node)
                for token in _source_tokens(customer):
                    if token in seen:
                        union(node, seen[token])
                    else:
                        seen[token] = node
            old_sources = {s['id']: s for s in self._rows('sources')}
            batch_raw = {}
            for index, (sid, raw, tokens) in enumerate(incoming):
                if sid in batch_raw and batch_raw[sid] != raw:
                    raise ValueError('Одна строка источника имеет разные значения в одной пачке')
                batch_raw[sid] = raw
                node = ('incoming', index)
                root(node)
                if sid in old_sources:
                    union(node, ('customer', old_sources[sid]['customer_id']))
                for token in tokens:
                    if token in seen:
                        union(node, seen[token])
                    else:
                        seen[token] = node
            groups = {}
            for index in range(len(incoming)):
                groups.setdefault(root(('incoming', index)), []).append(index)
            created = updated = 0
            for group, indices in groups.items():
                existing_ids = [cid for cid in customers if root(('customer', cid)) == group]
                if len(existing_ids) > 1:
                    raise CRMConflict('Источник связывает несколько существующих клиентов; нужно явное объединение')
                fresh = not existing_ids
                if fresh:
                    stamp = _now()
                    customer = dict(id=uuid.uuid4().hex, name='', phone='', email='', notes='', assigned_to='local-owner',
                                    origin='cold_prospect', source_status=None, source_links=[], source_fields={},
                                    source_records=[], new_customer=False, overlay_fields=[], revision=0,
                                    created_at=stamp, updated_at=stamp)
                else:
                    customer = customers[existing_ids[0]]
                changed = fresh
                for index in indices:
                    sid, raw, tokens = incoming[index]
                    previous = old_sources.get(sid)
                    if previous is None or previous['raw'] != raw:
                        versions = previous.get('previous_raw', []) + [previous['raw']] if previous else []
                        source = dict(id=sid, customer_id=customer['id'], raw=raw, previous_raw=versions)
                        self._put('sources', source)
                        old_sources[sid] = source
                        changed = True
                    for token in tokens:
                        self._put('identities', dict(id=token, customer_id=customer['id']))
                if not changed:
                    continue
                sources = [s for s in self._rows('sources') if s['customer_id'] == customer['id']]
                raws = [s['raw'] for s in sources]
                primary = next((r for r in raws if r.get('origin') == 'google_base' and 'imported_at' not in r), raws[0])
                descriptors = []
                for source in sources:
                    raw = source['raw']
                    links = list(dict.fromkeys(u for u in (raw.get('source_url'), raw.get('maps_url'), raw.get('site')) if _safe_url(u)))
                    descriptors.append(dict(source_id=source['id'], key=raw['key'], origin=raw.get('origin', 'maps'),
                                            name=raw['name'], source_status=raw.get('source_status'), source_fields=raw.get('source_fields', {}),
                                            source_links=links, source_row=raw.get('source_row'), phones=raw.get('phones', []), emails=raw.get('emails', [])))
                customer['source_records'] = descriptors
                customer['source_links'] = list(dict.fromkeys(u for s in descriptors for u in s['source_links']))
                customer['source_fields'] = primary.get('source_fields', {})
                customer['source_status'] = primary.get('source_status')
                historical = any(r.get('origin') == 'google_base' or r.get('new_customer') is False for r in raws)
                customer['origin'] = 'google_base' if historical else 'inbound' if primary.get('origin') in ('inbound', 'application') else 'cold_prospect'
                customer['new_customer'] = False  # source presence is not evidence of new acquisition
                values = dict(name=primary['name'], phone=next(iter(primary.get('phones', [])), ''), email=next(iter(primary.get('emails', [])), ''))
                for field, value in values.items():
                    if field not in customer.get('overlay_fields', []):
                        customer[field] = value
                if not fresh:
                    customer['revision'] += 1
                customer['updated_at'] = _now()
                self._event(actor, customer, 'source_synced', {'source_ids': [incoming[i][0] for i in indices]}, 'customer')
                self._put('customers', customer)
                created += int(fresh)
                updated += int(not fresh)
            return dict(created=created, updated=updated, duplicates=len(records) - created)

    DOCUMENT_CUSTOMER_FIELDS = ('id', 'name', 'phone', 'email', 'source_status')

    def document_context(self, actor, deal_id):
        """Scoped, deliberately narrow snapshot for document generation.

        Only fields the document template needs are returned; internal notes
        and full source dumps are withheld from manager-visible contexts.
        """
        with self.lock:
            owner = self._actor(actor)
            deal = self._scope('deals', deal_id, actor)
            customer = self._get('customers', deal['customer_id'])
            fields = self.DOCUMENT_CUSTOMER_FIELDS if not owner else self.DOCUMENT_CUSTOMER_FIELDS + ('notes',)
            with_requisites = {}
            if owner and self._table_exists('crm_doc_customers'):
                found = self.db.execute('SELECT data FROM crm_doc_customers WHERE customer_id=?', (customer['id'],)).fetchone()
                if found:
                    stored = json.loads(found[0])
                    with_requisites = {k: v for k, v in stored.items() if k in ('legal_name', 'tax_id', 'legal_address', 'signatory', 'bank_details')}
            employee = self._find('employees', deal['assigned_to'])
            return dict(customer={**{k: customer[k] for k in fields}, **with_requisites},
                        deal=_copy(deal), employee=_copy(employee) if employee else None)

    def _table_exists(self, name):
        return self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None

    def record_event(self, actor, deal_id, event_type, data, entity='deal'):
        """Trusted internal helper; not a public arbitrary-event endpoint."""
        with self.lock, self.db:
            self._actor(actor)
            _text(event_type, True, 100)
            if not isinstance(data, dict):
                raise ValueError('Данные события должны быть объектом')
            try:
                safe = _copy(data)
            except (ValueError, TypeError) as exc:
                raise ValueError('Недопустимые данные события') from exc
            row = self._get('deals' if entity == 'deal' else 'customers', deal_id)
            self._scope('deals' if entity == 'deal' else 'customers', deal_id, actor)
            self._event(actor, row, event_type, safe, entity)
            self._put('deals' if entity == 'deal' else 'customers', row)
            return {'event': row['history'][-1]}

    def execute(self, action, body, actor):
        with self.lock, self.db:
            owner = self._actor(actor)
            if action == 'employee.upsert':
                if not owner:
                    raise PermissionError('Только владелец управляет сотрудниками')
                self._fields(body, ('id', 'name', 'role', 'active'))
                _text(body['id'], True, 200)
                _text(body['name'], True, 200)
                if body['role'] not in ('owner', 'manager') or type(body['active']) is not bool:
                    raise ValueError('Неверная роль или активность')
                if (body['id'] == 'local-owner') != (body['role'] == 'owner') or (body['id'] == 'local-owner' and not body['active']):
                    raise ValueError('Нельзя заменить владельца')
                return {'employee': self._put('employees', _copy(body))}
            if action == 'customer.create':
                self._fields(body, ('name',), ('phone', 'email', 'notes', 'assigned_to'))
                for field in ('name', 'phone', 'email', 'notes'):
                    _text(body.get(field, ''), required=field == 'name')
                stamp = _now()
                row = dict(id=uuid.uuid4().hex, name=body['name'], phone=body.get('phone', ''), email=body.get('email', ''),
                           notes=body.get('notes', ''), assigned_to=self._assignment(body, actor, actor['id']),
                           source_status=None, source_links=[], source_fields={}, origin='manual', revision=0,
                           created_at=stamp, updated_at=stamp)
                return {'customer': self._put('customers', row)}
            if action == 'customer.update':
                self._fields(body, ('id', 'revision'), ('name', 'phone', 'email', 'notes', 'assigned_to'))
                row = self._scope('customers', body['id'], actor)
                self._revision(row, body)
                if 'assigned_to' in body:
                    self._assignment(body, actor, row['assigned_to'])
                for field in ('name', 'phone', 'email', 'notes'):
                    if field in body:
                        _text(body[field], required=field == 'name')
                row.update({k: v for k, v in body.items() if k not in ('id', 'revision')})
                row['overlay_fields'] = sorted(set(row.get('overlay_fields', [])) | (set(body) - {'id', 'revision'}))
                row.update(revision=row['revision'] + 1, updated_at=_now())
                return {'customer': self._put('customers', row)}
            if action == 'deal.create':
                self._fields(body, ('customer_id', 'title'), ('amount_kopeks', 'assigned_to', 'source', 'campaign_id'))
                customer=self._scope('customers', body['customer_id'], actor)
                self._deal_values(body)
                stamp = _now()
                row = dict(id=uuid.uuid4().hex, customer_id=body['customer_id'], title=body['title'],
                           stage='new', amount_kopeks=body.get('amount_kopeks'), currency='RUB',
                           assigned_to=self._assignment(body, actor, customer['assigned_to'] if owner else actor['id']), source=body.get('source', 'manual'),
                           campaign_id=body.get('campaign_id'), revision=0, created_at=stamp, updated_at=stamp, history=[])
                self._event(actor, row, 'deal_created', {'stage': 'new'})
                self._put('deals', row)
                self._stage_task(row, actor)
                return {'deal': self._deal_output(row)}
            if action == 'deal.update':
                self._fields(body, ('id', 'revision'), ('title', 'amount_kopeks', 'assigned_to', 'source', 'campaign_id'))
                row = self._scope('deals', body['id'], actor)
                self._revision(row, body)
                self._deal_values(body)
                if 'assigned_to' in body:
                    self._assignment(body, actor, row['assigned_to'])
                changes = {k: v for k, v in body.items() if k not in ('id', 'revision')}
                row.update(changes)
                received, remaining = self._balance(row)
                if row['amount_kopeks'] is not None and received > row['amount_kopeks']:
                    raise ValueError('Стоимость меньше уже записанной оплаты')
                if row['stage'] == 'paid' and (remaining is None or remaining != 0):
                    raise ValueError('Нельзя менять стоимость оплаченной сделки без пересмотра этапа')
                row.update(revision=row['revision'] + 1, updated_at=_now())
                self._event(actor, row, 'deal_updated', changes)
                self._put('deals', row)
                return {'deal': self._deal_output(row)}
            if action == 'deal.move':
                self._fields(body, ('id', 'revision', 'stage'), ('note',))
                row = self._scope('deals', body['id'], actor)
                self._revision(row, body)
                if body['stage'] not in [s['id'] for s in STAGES]:
                    raise ValueError('Неизвестный этап')
                _text(body.get('note', ''))
                if body['stage'] == 'paid':
                    received, remaining = self._balance(row)
                    free_trial = row['amount_kopeks'] == 0 and row['source'] == 'free_trial' and bool(body.get('note', '').strip())
                    if free_trial and not owner:
                        raise PermissionError('Бесплатный пробный подтверждает владелец')
                    if remaining is None or remaining != 0 or (row['amount_kopeks'] == 0 and not free_trial):
                        raise ValueError('Нет подтверждённой полной оплаты')
                    row['free_trial'] = free_trial
                if body['stage'] == row['stage']:
                    return {'deal': self._deal_output(row)}
                before = row['stage']
                row.update(stage=body['stage'], revision=row['revision'] + 1, updated_at=_now())
                self._event(actor, row, 'stage_changed', {'from': before, 'to': body['stage'], 'note': body.get('note', '')})
                self._put('deals', row)
                self._stage_task(row, actor)
                return {'deal': self._deal_output(row)}
            if action == 'task.create':
                self._fields(body, ('title',), ('customer_id', 'deal_id', 'assigned_to', 'due_at'))
                return {'task': self._new_task(body, actor)}
            if action == 'task.update':
                self._fields(body, ('id', 'revision'), ('title', 'due_at', 'status'))
                row = self._scope('tasks', body['id'], actor)
                self._revision(row, body)
                changes = {k: v for k, v in body.items() if k not in ('id', 'revision')}
                if 'title' in changes:
                    _text(changes['title'], True, 500)
                if 'due_at' in changes:
                    changes['due_at'] = _date(changes['due_at'], True)
                if 'status' in changes:
                    if changes['status'] not in ('open', 'done'):
                        raise ValueError('Неизвестный статус задачи')
                    if changes['status'] != row['status']:
                        row['completed_at'] = _now() if changes['status'] == 'done' else None
                row.update(changes)
                row['revision'] += 1
                self._event(actor, row, 'task_updated', changes, 'task')
                return {'task': self._put('tasks', row)}
            if action == 'payment.record':
                if not owner:
                    raise PermissionError('Оплату подтверждает только владелец')
                self._fields(body, ('deal_id', 'amount_kopeks', 'paid_at', 'operation_key'), ('reference',))
                _money(body['amount_kopeks'])
                if body['amount_kopeks'] == 0:
                    raise ValueError('Поступление должно быть положительным')
                _text(body.get('reference', ''), cap=1000)
                payload = dict(deal_id=body['deal_id'], amount_kopeks=body['amount_kopeks'],
                               paid_at=_date(body['paid_at']), reference=body.get('reference', ''), operation_key=body['operation_key'])
                row = self._scope('deals', body['deal_id'], actor)
                existing = self._operation('payments', payload)
                if existing:
                    return {'payment': existing, 'deal': self._deal_output(row)}
                received, remaining = self._balance(row)
                if remaining is not None and payload['amount_kopeks'] > remaining:
                    raise ValueError('Поступление превышает остаток; переплаты в этом учёте не поддерживаются')
                payment = dict(id=uuid.uuid4().hex, **payload, created_at=_now(), recorded_by=actor['id'])
                self._put('payments', payment)
                self._event(actor, row, 'payment_recorded', {'payment_id': payment['id'], 'amount_kopeks': payment['amount_kopeks'], 'paid_at': payment['paid_at']})
                received, remaining = self._balance(row)
                if remaining == 0 and row['amount_kopeks'] > 0 and row['stage'] != 'paid':
                    before = row['stage']
                    row['stage'] = 'paid'
                    self._event(actor, row, 'stage_changed', {'from': before, 'to': 'paid', 'reason': 'recorded_full_payment'})
                row.update(revision=row['revision'] + 1, updated_at=_now())
                self._put('deals', row)
                return {'payment': payment, 'deal': self._deal_output(row)}
            if action == 'expense.record':
                if not owner:
                    raise PermissionError('Расходы записывает только владелец')
                self._fields(body, ('amount_kopeks', 'incurred_at', 'kind', 'operation_key'), ('campaign_id', 'deal_id', 'note', 'name'))
                _money(body['amount_kopeks'])
                if body['kind'] not in ('ad', 'direct', 'other'):
                    raise ValueError('Неизвестный вид расхода')
                _text(body.get('note', ''), cap=2000)
                if 'name' in body:_text(body['name'], True, 200)
                if body.get('campaign_id') is not None:
                    _text(body['campaign_id'], True, 500)
                if body.get('deal_id') is not None:
                    deal = self._scope('deals', body['deal_id'], actor)
                    if body.get('campaign_id') and deal['campaign_id'] and body['campaign_id'] != deal['campaign_id']:
                        raise ValueError('Расход и сделка относятся к разным кампаниям')
                payload = dict(amount_kopeks=body['amount_kopeks'], incurred_at=_date(body['incurred_at']), kind=body['kind'],
                               operation_key=body['operation_key'], campaign_id=body.get('campaign_id'), deal_id=body.get('deal_id'), note=body.get('note', ''), name=body.get('name'))
                existing = self._operation('expenses', payload)
                if existing:
                    return {'expense': existing}
                expense = dict(id=uuid.uuid4().hex, **payload, created_at=_now(), recorded_by=actor['id'])
                self._event(actor, expense, 'expense_recorded', {'amount_kopeks': expense['amount_kopeks'], 'kind': expense['kind']}, 'expense')
                return {'expense': self._put('expenses', expense)}
            raise ValueError('Неизвестное действие CRM')
