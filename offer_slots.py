"""Слоты персональных офферов: [название], [плохие N] и т.п. → данные точки.

Правила:
- слот без данных выпадает (пустая строка), текст чистится от «висячих» запятых;
- незнакомый слот остаётся как написан — видно при проверке перед отправкой;
- «плохая» точка = рейтинг ниже порога (по умолчанию 3.5, настраивается).
"""
import datetime as dt
import re

DEFAULT_THRESHOLD = 3.5

_SLOT_RE = re.compile(r'\[(плохие\s+\d+|[^\[\]]+)\]')


def _fmt_point(point):
    rating = point.get('rating')
    rating_text = f'{rating:.1f}'.rstrip('0').rstrip('.')
    if rating_text.endswith('.0'):
        rating_text = rating_text[:-2]
    address = (point.get('address') or '').strip()
    if not address:
        return rating_text
    return f'{address} — {rating_text}'


def _sorted_bad(points, threshold):
    bad = [p for p in points if isinstance(p.get('rating'), (int, float)) and p['rating'] < threshold]
    return sorted(bad, key=lambda p: p['rating'])


def _clean(text):
    text = re.sub(r'\s+,', ',', text)
    text = re.sub(r'(,\s*){2,}', ', ', text)
    text = re.sub(r'[ \t]{2,}', ' ', text)
    return text.strip()


def render_template(text, facts, threshold=DEFAULT_THRESHOLD, today=None):
    """Заменяет слоты на данные facts. Незнакомые слоты сохраняются."""
    points = facts.get('points') or []
    main = points[0] if points else {}
    bad = _sorted_bad(points, threshold)
    best = max((p for p in points if isinstance(p.get('rating'), (int, float))), key=lambda p: p['rating'], default=None)
    today = today or dt.datetime.now()
    contact = lambda key: (facts.get(key) or '').strip()  # noqa: E731

    def replace(match):
        slot = match.group(1).strip()
        m_limit = re.fullmatch(r'плохие\s+(\d+)', slot)
        if m_limit:
            return ', '.join(_fmt_point(p) for p in bad[:int(m_limit.group(1))])
        if slot == 'плохие':
            return ', '.join(_fmt_point(p) for p in bad)
        if slot == 'худшая':
            return _fmt_point(bad[0]) if bad else ''
        if slot == 'лучшей':
            return _fmt_point(best) if best else ''
        if slot == 'название':
            return (facts.get('name') or '').strip()
        if slot == 'город':
            return (facts.get('city') or '').strip()
        if slot == 'ниша':
            return (facts.get('category') or '').strip()
        if slot == 'точек':
            return str(len(points)) if points else ''
        if slot == 'адрес':
            return (main.get('address') or '').strip()
        if slot == 'рейтинг':
            return f"{main['rating']:.1f}" if isinstance(main.get('rating'), (int, float)) else ''
        if slot == 'отзывы':
            return str(main['reviews']) if main.get('reviews') is not None else ''
        if slot == 'сайт':
            return contact('website')
        if slot in ('vk', 'telegram', 'whatsapp'):
            return contact(slot)
        if slot == 'дата':
            return today.strftime('%d.%m.%Y')
        return match.group(0)

    return _clean(_SLOT_RE.sub(replace, text or ''))
