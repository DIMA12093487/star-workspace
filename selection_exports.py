"""Server-resolved selected-company snapshots; never writes jobs or leads."""
import hashlib
import json
import re
from exports import _snapshot, export_job


def validate_selection(selection):
    if type(selection) is not list or not 1 <= len(selection) <= 5000:
        raise ValueError('Нужно выбрать от 1 до 5000 строк')
    refs=set()
    for ref in selection:
        if type(ref) is not dict or set(ref) != {'job_id','key'}:
            raise ValueError('Неверные поля выбранной строки')
        if type(ref['job_id']) is not str or not re.fullmatch(r'[a-f0-9]{32}',ref['job_id']):
            raise ValueError('Неверный идентификатор поиска')
        if type(ref['key']) is not str or not ref['key'].strip():
            raise ValueError('Неверный ключ компании')
        refs.add((ref['job_id'],ref['key']))
    return [{'job_id':jid,'key':key} for jid,key in sorted(refs)]


def validate_request(body):
    if type(body) is not dict or set(body) != {'format','selection'}:
        raise ValueError('Неверные поля экспорта')
    if type(body['format']) is not str or body['format'] not in ('xlsx','csv','json','google'):
        raise ValueError('Неизвестный формат экспорта')
    return body['format'],validate_selection(body['selection'])


def selected_snapshot(store,selection):
    refs=validate_selection(selection)
    chosen={};origins={}
    with store.lock:
        jobs={jid:store.get(jid) for jid in dict.fromkeys(r['job_id'] for r in refs)}
        records={}
        for jid,job in jobs.items():
            rows=job.get('results')
            if type(rows) is not list or any(type(r) is not dict for r in rows):
                raise ValueError('Повреждены сохранённые результаты')
            accepted={}
            for r in rows:
                if r.get('excluded') is True or r.get('rejected') is True or r.get('status') in ('excluded','rejected'):continue
                key=r.get('key')
                if type(key) is not str:continue
                if key in accepted:raise ValueError('Неоднозначный ключ сохранённой компании')
                accepted[key]=r
            records[jid]=accepted
        for ref in refs:
            jid,key=ref['job_id'],ref['key']
            if key not in records[jid]:raise KeyError('Выбранная компания не найдена')
            job=jobs[jid];rank=(str(job.get('created_at') or ''),str(job.get('finished_at') or ''),jid)
            origins.setdefault(key,[]).append(ref)
            if key not in chosen or rank>chosen[key][0]:chosen[key]=(rank,records[jid][key])
        digest=hashlib.sha256(json.dumps(refs,ensure_ascii=False,sort_keys=True).encode()).hexdigest()[:32]
        snapshot=_snapshot({'id':'selected_'+digest,'results':[chosen[k][1] for k in sorted(chosen)]})
        # Internal naming context comes ONLY from the selected saved jobs.
        # Kept outside public JSON projection (no arbitrary metadata/settings leak).
        snapshot['_export_searches']=[_snapshot({'settings':job.get('settings',{}),'results':[]})['settings'] for job in jobs.values()]
    snapshot['selected_origins']=origins
    snapshot['selection']=refs
    return snapshot


def export_selected(snapshot,fmt):
    payload,mime,filename=export_job(snapshot,fmt)
    if fmt=='json':
        clean=json.loads(payload)
        clean['selected_origins']=snapshot['selected_origins']
        payload=json.dumps(clean,ensure_ascii=False,indent=2,allow_nan=False).encode('utf-8')
    return payload,mime,filename
