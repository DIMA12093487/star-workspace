"""Resolve selected History rows, including explicitly saved manual leads."""
import re
from lead_workspace import channels
from lead_catalog import apply_edits, catalog_edits, edit_subject
from messages_workspace import SOURCES
from selection_exports import validate_request, selected_snapshot


def projected(row,edit):
    row=apply_edits(row,edit)
    card=row.get('yandex_card')
    if not card:return row
    b=card.get('branches') or {}
    from lead_yandex_fill import CHANNEL_FIELDS, merged_contacts
    contacts={k:merged_contacts(k,row.get(k),card.get('contacts',{}).get(k)) for k in CHANNEL_FIELDS}
    contacts['telegram']=['https://t.me/'+v[1:] if v.startswith('@') else v for v in contacts['telegram']]
    rating,reviews=row.get('rating'),row.get('reviews')
    rated=type(rating) in (float,int) and 0<rating<=5
    amount=row.get('exact_city_count') or row.get('branches_min')
    if row.get('branch_scope') in ('city','moscow_region') and type(amount) is int and amount>0 and (not b or not b.get('exact') and amount>b['count']):
        b=dict(count=amount,scope=row['branch_scope'],exact=bool(row.get('exact_city_count')) or row.get('branches_exact') is True)
    return dict(row,**contacts,rating=rating if rated else card['rating'],reviews=reviews if type(reviews) is int and (reviews>0 or reviews==0 and rated) else card['reviews'],maps_url=card['url'],branches_min=b.get('count'),branches_exact=b.get('exact') is True,branch_scope=b.get('scope'))


def resolve(store, repository, body):
    if not isinstance(body,dict) or set(body)!={'format','selection'} or not isinstance(body['selection'],list) or not 1<=len(body['selection'])<=5000:
        raise ValueError('Нужно выбрать от 1 до 5000 строк')
    manual={};normal=set();refs=[]
    for ref in body['selection']:
        if not isinstance(ref,dict) or set(ref)!={'job_id','key'} or not isinstance(ref['job_id'],str):raise ValueError('Неверная ссылка на строку')
        jid=ref['job_id'];key=ref['key']
        if jid.startswith('manual:'):
            ident=jid[7:]
            if not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',ident) or key!=ident:raise ValueError('Неверная ручная карточка')
            jid=ident.replace('-','');manual[jid]=ident
        else:normal.add(jid)
        refs.append(dict(job_id=jid,key=key))
    if normal.intersection(manual):raise ValueError('Совпали идентификаторы строк')
    fmt,selection=validate_request({'format':body['format'],'selection':refs})
    edits=catalog_edits(repository)
    class Sources:
        lock=store.lock
        def get(self,jid):
            if jid not in manual:
                job=store.get(jid)
                if not isinstance(job,dict):raise KeyError('Поиск не найден')
                source=SOURCES.get(job.get('kind','maps'))
                rows=job.get('results')
                if not source or not isinstance(rows,list):raise ValueError('Неверный источник')
                return dict(job,results=[projected(r,edits.get(edit_subject(source,r.get('key')))) if isinstance(r,dict) else r for r in rows])
            lead=repository.get(manual[jid]);ident=manual[jid]
            if lead['provider']!='manual' or lead['point_key']!=ident:raise KeyError('Ручной лид не найден')
            facts=lead['facts'];contacts=channels(facts)
            row=dict(facts,key=ident,source='manual',emails=contacts.get('email',[]),telegram=[('https://t.me/'+v[1:]) if v.startswith('@') else v for v in contacts.get('telegram',[])],notes=lead['notes'])
            return dict(id=jid,created_at=lead['created_at'],results=[projected(row,edits.get(edit_subject('manual',ident)))])
    return fmt,selected_snapshot(Sources(),selection)
