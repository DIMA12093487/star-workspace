"""POST /api/mailings/apply-template — подставить слоты шаблона под данные выбранной точки.

body: {template_id, job_id, key} → {name, text, threshold}.
Шаблон берётся из .runtime/mailing-settings.json (страница «Шаблоны»).
Факты точки: job-результат (через resolver) или карточка лида (manual:* — из lead-workspace, read-only).
"""
import json
import re
import sqlite3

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
    categories = row.get('categories')
    if not isinstance(categories, list) or not categories:
        categories = [row.get('category') or ''] if row.get('category') else []
    return {
        'name': _first_str(row.get('name')) or _first_str(row.get('company_name')) or '',
        'city': _city(row.get('address')),
        'category': (categories[0] if categories else '').strip(),
        'points': [{'address': row.get('address') or '', 'rating': row.get('rating'), 'reviews': row.get('reviews')}],
        'website': _first_str(row.get('site') or row.get('website')),
        'vk': _first_str(row.get('vk')),
        'telegram': _first_str(row.get('telegram')),
        'whatsapp': _first_str(row.get('whatsapp')),
    }


def _manual_slots(job_id, key, lead_db):
    if not lead_db:
        raise ValueError('Карточка лида недоступна')
    uri = 'file:' + str(lead_db).replace('\\', '/') + '?mode=ro'
    with sqlite3.connect(uri, uri=True) as db:
        rows = db.execute(
            'SELECT o.facts FROM workspace_occurrences o JOIN workspace_leads l ON l.id=o.lead_id '
            'WHERE l.point_key=? ORDER BY o.search_date',
            (job_id,),
        ).fetchall()
    points = []
    chosen = None
    main = None
    for (facts_json,) in rows:
        try:
            facts = json.loads(facts_json)
        except ValueError:
            continue
        if not isinstance(facts, dict):
            continue
        point = {'address': facts.get('address') or '', 'rating': facts.get('rating'), 'reviews': facts.get('reviews')}
        points.append(point)
        if facts.get('key') == key:
            main = facts
            chosen = point
        if main is None:
            main = facts
    if main is None:
        raise ValueError('Точка не найдена в карточке лида')
    slots = _slots_from_row(main)
    if chosen is not None:
        slots['points'] = [chosen] + [p for p in points if p is not chosen]
    elif points:
        slots['points'] = points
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
    if row is None:
        raise ValueError('Точка не найдена: ' + key)
    return _slots_from_row(row), row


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
                slots = {**slots, **{k: (edits.get(k) or slots.get(k) or '') for k in ('website', 'vk', 'telegram', 'whatsapp')}}
                if isinstance(edits.get('address'), str) and edits['address'].strip():
                    slots['city'] = _city(edits['address'])
    else:
        if resolver is None or not callable(resolver):
            raise ValueError('Сохранённые данные недоступны')
        slots, main = _job_slots(job_id, key, resolver)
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
