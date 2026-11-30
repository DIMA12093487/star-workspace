"""Deterministic export labels from saved settings, never current UI drafts."""
import math
import re


def _text(value):
    return ' '.join(re.sub(r'[\x00-\x1f\x7f]', ' ', value).split()) if isinstance(value, str) else ''


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _display(value):
    return format(value, 'g').replace('.', ',')


def _filters(settings):
    parts=[]
    if settings.get('rating_enabled') is True:
        low, high=settings.get('rating_min'),settings.get('rating_max')
        low=low if _number(low) and low>0 else None
        high=high if _number(high) and high<5 else None
        if low is not None and high is not None:parts.append('рейтинг '+_display(low)+'–'+_display(high))
        elif high is not None:parts.append('рейтинг до '+_display(high))
        elif low is not None:parts.append('рейтинг от '+_display(low))
    channels=[label for field,label in [('telegram_required','TG'),('telegram_channel_required','TG-канал'),('telegram_bot_required','TG-бот'),('whatsapp_required','WA'),('vk_required','VK'),('vk_community_required','VK-сообщество'),('email_required','email')] if settings.get(field) is True]
    if channels:parts.append((' + ' if settings.get('message_match')=='all' else ' или ').join(channels))
    return parts


def _clip(text, limit):
    return text if len(text)<=limit else text[:max(1,limit-1)].rstrip(' .—')+'…'


def _summary(values, limit=36):
    values=list(dict.fromkeys(v for v in values if v))
    tail=', ещё '+str(len(values)-2) if len(values)>2 else ''
    budget=max(1,(limit-len(tail)-(2 if len(values)>1 else 0))//max(1,min(2,len(values))))
    label=', '.join(_clip(v,min(24,budget)) for v in values[:2])
    return _clip(label+tail,limit)


def _queries(settings):
    if isinstance(settings.get('queries'),list):
        return [_text(q) for q in settings['queries'] if _text(q)] or ['Организации']
    return [_text(settings.get('query')) or 'Организации']


def _city(settings):
    city=_text(settings.get('city'))
    if city.casefold()=='москва' and settings.get('include_moscow_region') is True:
        city+=' и МО'
    return city


def _active_filters(settings):
    filters=_filters(settings)
    if settings.get('phone_required') is True:filters.append('телефон')
    if settings.get('site_enabled') is True and settings.get('site_mode') in ('with','without'):
        filters.append('с сайтом' if settings['site_mode']=='with' else 'без сайта')
    return filters


def _business_criteria(settings):
    # Distinguish genuinely different searches without dumping every criterion
    # into the concise label. Operational limits/timers do not define a niche.
    groups=[('rating_enabled',('include_unrated','weak_match')),
            ('reviews_enabled',('reviews_min','reviews_max_enabled','reviews_max')),
            ('branches_enabled',('branches_min','branches_max'))]
    return (settings.get('hide_networks') is True, tuple(
        (enabled,tuple(settings.get(field) for field in fields))
        for enabled,fields in groups if settings.get(enabled) is True))


def export_title(job):
    searches=job.get('_export_searches')
    if not searches:searches=[job.get('settings') or {}]
    signatures=[(_city(s),_queries(s),_active_filters(s),_business_criteria(s)) for s in searches]
    city,queries,filters=signatures[0][:3]
    mixed=any(signature!=signatures[0] for signature in signatures[1:])
    if mixed:
        city=_summary([signature[0] or 'город не указан' for signature in signatures],30)
        queries=list(dict.fromkeys(q for signature in signatures for q in signature[1]))
        filters=[f for f in filters if all(f in signature[2] for signature in signatures)]
    suffix=' — '.join((['несколько поисков'] if mixed else [])+filters)
    # Reserve room for meaningful active filters before trimming long place/niche text.
    room=max(16,110-len(suffix)-(3 if suffix else 0))
    city=_clip(city, min(30 if mixed else 24,max(8,room//3)))
    niche=_summary(queries, max(8,room-len(city)-(3 if city else 0)))
    return _clip(' — '.join(p for p in [city,niche,suffix] if p),110).rstrip(' .—')


def export_filename(job, extension):
    if not job.get('settings') and not job.get('_export_searches'):
        return 'parser_'+job['id']+'.'+extension
    stem=re.sub(r'[<>:"/\\\\|?*\x00-\x1f\x7f]', ' ', export_title(job))
    stem=' '.join(stem.split()).strip(' .')[:100].rstrip(' .') or 'Организации'
    if re.fullmatch(r'(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\..*)?',stem,re.IGNORECASE):
        stem='_'+stem
    return stem[:100].rstrip(' .')+'.'+extension


def content_disposition(filename):
    """ASCII-only RFC 5987 header; Unicode names must not hit latin-1 encoding."""
    from urllib.parse import quote
    extension=filename.rsplit('.',1)[-1]
    extension=extension if extension in ('csv','xlsx','json') else 'bin'
    return 'attachment; filename="export.'+extension+'"; filename*=UTF-8\'\''+quote(filename,safe='')
