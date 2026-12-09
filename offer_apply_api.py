"""POST /api/mailings/apply-template — подставить слоты шаблона под данные выбранной точки.

body: {template_id, job_id, key} → {name, text, threshold}.
Шаблон берётся из .runtime/mailing-settings.json (страница «Шаблоны»).
Факты точки: job-результат (через resolver) или карточка лида (manual:* — из lead-workspace, read-only).
"""
import json
import re
import sqlite3
from pathlib import Path
from contextlib import closing

from mailing_settings_api import status as _settings_status
from offer_slots import render_template

_KEY_RE = re.compile(r'[\w:-]{1,128}')
_SKIP_CITY_PARTS = {'стр', 'этаж', 'корп', 'корпус', 'к', 'лит', 'литера', 'office', 'офис'}


def _city(address):
    if not isinstance(address, str):
        return ''
    for part in reversed([p.strip() for p in address.split(',')]):
        if not part or any(ch.isdigit() for ch in part):
            continue
        if part.lower() in _SKIP_CITY_PARTS or len(part) > 30:
            continue
        return part
    return ''


def _first_str(value):
    if isinstance(value, list):
        for item in value:
            if isinstance(item, str) and item.strip():
                return item.strip()
        return ''
    if isinstance(value, str):
        return value.strip()
    return ''


def _slots_from_row(row):
    points = [row]
    addresses = {str(row.get('address') or '').strip().casefold()}
    ids = {str(row.get('org_id') or '')}
    for branch in row.get('branch_evidence') or []:
        if not isinstance(branch,dict):
            continue
        address = str(branch.get('address') or '').strip().casefold()
        ident = str(branch.get('org_id') or '')
        if (not address and not ident) or (address and address in addresses) or (ident and ident in ids):
            continue
        points.append(branch)
        addresses.add(address)
        ids.add(ident)
    exact_count = row.get('exact_city_count') or (row.get('branches_min') if row.get('branches_exact') is True else None)
    categories = row.get('categories')
    if not isinstance(categories, list) or not categories:
        categories = [row.get('category') or ''] if row.get('category') else []
    return {
        'name': _first_str(row.get('name')) or _first_str(row.get('company_name')) or '',
        'city': _first_str(row.get('city')) or _city(row.get('address')),
        'category': _first_str(categories),
        'points': points,
        'point_count': exact_count if type(exact_count) is int and exact_count >= len(points) else None,
        'website': _first_str(row.get('site') or row.get('website')),
        'vk': _first_str(row.get('vk')),
        'telegram': _first_str(row.get('telegram')),
        'whatsapp': _first_str(row.get('whatsapp')),
    }


def _manual_slots(job_id, key, lead_db):
    if not lead_db:
        raise ValueError('Карточка лида недоступна')
    uri = Path(lead_db).resolve().as_uri() + '?mode=ro'
    with closing(sqlite3.connect(uri, uri=True)) as db:
        rows = db.execute(
            'SELECT o.facts,l.point_key FROM workspace_occurrences o JOIN workspace_leads l ON l.id=o.lead_id '
            'WHERE (l.point_key=? OR l.id=?) ORDER BY o.search_date,o.rowid',
            (job_id,job_id.removeprefix('manual:')),
        ).fetchall()
    points = []
    chosen = None
    main = None
    for facts_json, point_key in rows:
        try:
            facts = json.loads(facts_json)
        except ValueError:
            continue
        if not isinstance(facts, dict):
            continue
        point = {'address': facts.get('address') or '', 'rating': facts.get('rating'), 'reviews': facts.get('reviews')}
        points.append(point)
        if (facts.get('key') or point_key) == key:
            main = facts
            chosen = point
    if main is None:
        raise ValueError('Точка не найдена в карточке лида')
    slots = _slots_from_row(main)
    slots['points'] = [chosen] + [p for p in points if p is not chosen]
    return slots, main


def _job_slots(job_id, key, resolver):
    job = resolver(job_id)
    if not isinstance(job, dict) or job.get('id') != job_id:
        raise ValueError('Сохранённый поиск не найден')
    saved = job.get('results')
    if not isinstance(saved, list):
        raise ValueError('В поиске нет сохранённых точек')
    index = {r['key']: r for r in saved if isinstance(r, dict) and isinstance(r.get('key'), str)}
    row = index.get(key)
    if row is None or row.get('accepted', True) is not True:
        raise ValueError('Точка не найдена: ' + key)
    slots = _slots_from_row(row)
    settings = job.get('settings') or {}
    slots['city'] = _first_str(row.get('city')) or _first_str(settings.get('city')) or slots['city']
    slots['category'] = slots['category'] or _first_str(row.get('query')) or _first_str(settings.get('query'))
    return slots, row


def apply_template(body, settings_path, resolver=None, lead_db=None, contact_facts=None):
    if not isinstance(body, dict) or set(body) != {'template_id', 'job_id', 'key'}:
        raise ValueError('Нужны поля template_id, job_id, key')
    template_id = (body.get('template_id') or '').strip()
    job_id = (body.get('job_id') or '').strip()
    key = (body.get('key') or '').strip()
    if not template_id or len(template_id) > 64:
        raise ValueError('Выбери шаблон')
    if not _KEY_RE.fullmatch(job_id) or not key or len(key) > 500:
        raise ValueError('Некорректная точка')
    settings = _settings_status(settings_path)
    template = next((t for t in settings['templates'] if t['id'] == template_id), None)
    if template is None:
        raise ValueError('Шаблон не найден — обнови страницу Шаблоны')
    threshold = settings['rating_bad_below']
    if job_id.startswith('manual:'):
        slots, main = _manual_slots(job_id, key, lead_db)
        if contact_facts is not None:
            try:
                edits = contact_facts('manual', key)
            except Exception:
                edits = None
            if isinstance(edits, dict):
                slots = {**slots, **{k: (_first_str(edits.get(k)) or slots.get(k) or '') for k in ('website', 'vk', 'telegram', 'whatsapp')}}
                if isinstance(edits.get('address'), str) and edits['address'].strip():
                    slots['city'] = _city(edits['address'])
    else:
        if resolver is None or not callable(resolver):
            raise ValueError('Сохранённые данные недоступны')
        slots, main = _job_slots(job_id, key, resolver)
    from ai_settings_api import owner_profile
    profile = owner_profile(settings_path)
    slots.update({'owner_'+k:profile[k] for k in ('name','city','experience')})
    name = slots['name'] or 'Компания'
    text = render_template(template['text'], slots, threshold=threshold)
    return {'name': name, 'text': text, 'template_id': template['id'], 'threshold': threshold}


def handle(method, path, payload, *, resolver=None, settings_path=None, lead_db=None, contact_facts=None):
    if not path.endswith('/api/mailings/apply-template'):
        return 405, {'error': 'Метод не разрешён'}
    if method != 'POST':
        return 405, {'error': 'Метод не разрешён'}
    try:
        return 200, apply_template(payload, settings_path, resolver=resolver, lead_db=lead_db, contact_facts=contact_facts)
    except ValueError as error:
        return 400, {'error': str(error)}
