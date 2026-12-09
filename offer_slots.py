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


# The editor lists the same entries the renderer resolves.
SLOTS = {
    'название': ('name','Название компании'), 'ниша': ('category','Ниша компании'),
    'город': ('city','Город компании'), 'точек': ('count','Количество известных точек'),
    'адрес': ('address','Адрес выбранной точки'), 'рейтинг': ('rating','Рейтинг выбранной точки'),
    'отзывы': ('reviews','Количество отзывов'), 'сайт': ('website','Сайт компании'),
    'плохие': ('bad','Точки с рейтингом ниже порога'),
    'плохие N': ('limited_bad','До N точек ниже порога, начиная с худшей'),
    'худшая': ('worst','Худшая точка ниже порога'), 'лучшей': ('best','Точка с наибольшим известным рейтингом'),
    'меня_имя': ('owner_name','Имя владельца'), 'меня_город': ('owner_city','Город владельца'),
    'меня_опыт': ('owner_experience','Опыт владельца'),
    'vk': ('vk','Страница VK'), 'telegram': ('telegram','Telegram компании'),
    'whatsapp': ('whatsapp','WhatsApp компании'), 'дата': ('date','Сегодняшняя дата'),
}


def slot_catalog():
    return [dict(name=name, example=name.replace(' N',' 3'), description=description)
            for name, (_, description) in SLOTS.items()]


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
    values = {
        **facts, 'address':main.get('address'), 'reviews':main.get('reviews'),
        'rating': f"{main['rating']:.1f}" if isinstance(main.get('rating'), (int,float)) else '',
        'count': facts.get('point_count') or (len(points) if points else ''),
        'worst': _fmt_point(bad[0]) if bad else '', 'best': _fmt_point(best) if best else '',
        'date': today.strftime('%d.%m.%Y'),
    }

    def replace(match):
        slot = match.group(1).strip()
        limit = re.fullmatch(r'плохие\s+(\d+)', slot)
        spec = SLOTS.get('плохие N' if limit else slot)
        if not spec:
            return match.group(0)
        field, _description = spec
        if field in ('bad','limited_bad'):
            selected = bad
            if limit:
                digits = limit[1].lstrip('0') or '0'
                if len(digits) <= len(str(len(bad))):
                    selected = bad[:int(digits)]
            return ', '.join(_fmt_point(p) for p in selected)
        value = values.get(field)
        return str(value).strip() if value is not None else ''

    return _clean(_SLOT_RE.sub(replace, text or ''))
