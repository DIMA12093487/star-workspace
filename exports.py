"""Offline exports of saved accepted results, never request bodies or cache claims.

JSON is a schema projection: original known result values (including evidence and
branch information), plus allowlisted job metadata/settings. Unknown fields,
rejected samples and free-form errors are deliberately not serialized. Secrets
must never be stored in public result fields. No contact/registration inference.
"""
import io
import json
import math
import re
from export_titles import export_filename

_RESULT_FIELDS = set('key source google_place_id firm_id ratings_count branches_total categories branches branches_observed_min rating_status name category city address phones emails site site_present maps_url rating reviews telegram whatsapp vk chain_id promoted notes branches_min branches_exact branch_scope rating_scope preparation_status'.split())
_REGISTRATION_FIELDS = set('provider phone status reason exists company_identity_verified checked_at url outbound_allowed messages_sent contacts_imported cached retry_after'.split())
_COLLECTION_FIELDS = set('enabled shortlisted prepared partial pending reason phase requested completed registration_checked registration_pending'.split())
_EVIDENCE_FIELDS = set('url kind checked_at'.split())
_BRANCH_FIELDS = set('org_id chain_id address maps_url source_url status rating reviews promoted checked_at'.split())
_SETTINGS_FIELDS = set('include_moscow_region query queries city limit rating_enabled rating_min rating_max reviews_enabled reviews_min reviews_max_enabled reviews_max weak_match include_unrated branches_enabled branches_min branches_max hide_networks phone_required telegram_required whatsapp_required email_required vk_required telegram_channel_required telegram_bot_required vk_community_required message_match contact_filters_version until_target ranges_mode site_enabled site_mode budget_seconds discovery_passes smart_search finish_target'.split())
_SUMMARY_FIELDS = set('reason accepted requested shortfall rejection_counts'.split())
_PROGRESS_FIELDS = set('stage fetched candidates accepted rejected reviewed elapsed_seconds candidates_per_second shortlisted prepared registration_checked registration_pending registration_rows registration_lookups collection_elapsed_seconds preparation_elapsed_seconds'.split())


def _project(value, fields):
    """Copy scalar/list-valued schema fields, never arbitrary nested objects."""
    if not isinstance(value, dict):
        return {}
    return {k: v for k, v in value.items() if k in fields and
            (v is None or type(v) in (str, int, float, bool) or
             isinstance(v, list) and all(x is None or type(x) in (str, int, float, bool) for x in v))}


def _snapshot(job):
    result = _project(job, {'id', 'kind', 'status', 'created_at', 'finished_at','resumed_at','elapsed_before_resume'})
    for name, fields in (('settings', _SETTINGS_FIELDS), ('summary', _SUMMARY_FIELDS), ('progress', _PROGRESS_FIELDS)):
        if name in job:
            result[name] = _project(job[name], fields)
    summary=job.get('summary')
    if isinstance(summary,dict) and isinstance(summary.get('collection'),dict):
        result['summary']['collection']=_project(summary['collection'],_COLLECTION_FIELDS)
    if isinstance(summary,dict) and isinstance(summary.get('discovery'),list):
        result['summary']['discovery']=[_project(item,set('url query_niche checked_at new_candidates new observed status'.split())) for item in summary['discovery'] if isinstance(item,dict)]
    rows = job.get('results', [])
    if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
        raise ValueError('job.results must be a list of saved records')
    result['results'] = []
    for row in rows:
        if row.get('excluded') is True:
            continue
        clean = _project(row, _RESULT_FIELDS)
        if isinstance(row.get('social_contact_types'), dict):
            from social_contact_types import typed_contacts
            clean['social_contact_types'] = {url: kind for kind, urls in typed_contacts(row).items() for url in urls}
        if isinstance(row.get('registration_checks'),list):
            clean['registration_checks']=[_project(item,_REGISTRATION_FIELDS) for item in row['registration_checks'] if isinstance(item,dict)]
        for key, fields in (('evidence', _EVIDENCE_FIELDS), ('branch_evidence', _BRANCH_FIELDS)):
            if key in row:
                if not isinstance(row[key], list):
                    raise ValueError(key + ' must be a list')
                clean[key] = [_project(item, fields) for item in row[key] if isinstance(item, dict)]
        result['results'].append(clean)
    return result


HEADERS = ('Название', 'Категория', 'Город', 'Адрес', 'Телефон', 'Почта', 'Сайт',
           'Рейтинг', 'Отзывов', 'Ссылка на карты', 'TG', 'WA', 'VK', 'Время источника')


def _text(value):
    if value is None:
        return ''
    if isinstance(value, list):
        return '\n'.join(_text(item) for item in value if item is not None)
    return str(value)


def _number(value):
    return value if type(value) in (int, float) and math.isfinite(value) else None


def _table_row(row):
    times = list(dict.fromkeys(e['checked_at'] for e in row.get('evidence', [])
                               if isinstance(e.get('checked_at'), str) and e['checked_at']))
    return [_text(row.get(k)) for k in ('name', 'category', 'city', 'address', 'phones', 'emails', 'site')] + [
        _number(row.get('rating')), _number(row.get('reviews'))] + [
        _text(row.get(k)) for k in ('maps_url', 'telegram', 'whatsapp', 'vk')] + [_text(times)]


def _xlsx(rows):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    ws = wb.active
    ws.title = 'Результаты'
    for values in [HEADERS] + [_table_row(row) for row in rows]:
        ws.append(values)
        for cell, value in zip(ws[ws.max_row], values):
            if isinstance(value, str):
                if len(value) > 32767:
                    raise ValueError('XLSX text exceeds Excel cell limit')
                cell.data_type = 's'  # Override openpyxl formula/error-string inference.
                cell.number_format = '@'
            cell.alignment = Alignment(vertical='top', wrap_text=True)
    for cell in ws[1]:
        cell.font = Font(bold=True, color='FFFFFF')
        cell.fill = PatternFill('solid', fgColor='25476A')
    for i, width in enumerate((32, 25, 20, 45, 24, 30, 35, 12, 12, 40, 32, 32, 32, 28), 1):
        ws.column_dimensions[get_column_letter(i)].width = width
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = f'A1:N{ws.max_row}'
    output = io.BytesIO()
    wb.save(output)
    wb.close()
    return output.getvalue()


def _csv_text(value):
    """Prefix risky text with an apostrophe, INCLUDING a phone's leading +.

    CSV has no cell types: the apostrophe is intentional exported data, visible
    in some readers. It prevents formula/number interpretation in spreadsheet
    importers honoring this convention. Use XLSX for exact typed phone text or
    JSON for lossless machine values; CSV quoting alone does NOT stop formulas.
    """
    value = _text(value)
    return "'" + value if value and (value.lstrip().startswith(('=', '+', '-', '@')) or
                                    value[0] in '\t\r\n') else value


def export_job(job: dict, fmt: str) -> tuple[bytes, str, str]:
    """Return (payload, MIME type, safe filename); does no I/O or lookups."""
    if type(fmt) is not str or fmt not in ('xlsx', 'csv', 'json'):
        raise ValueError('fmt must be exactly xlsx, csv or json')
    if not isinstance(job, dict) or not isinstance(job.get('id'), str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}', job['id'], flags=re.ASCII):
        raise ValueError('Invalid saved job id')
    saved = _snapshot(job)
    filename = export_filename(job, fmt)
    if fmt == 'json':
        return (json.dumps(saved, ensure_ascii=False, indent=2, allow_nan=False).encode('utf-8'),
                'application/json; charset=utf-8', filename)
    if fmt == 'xlsx':
        return (_xlsx(saved['results']),
                'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', filename)
    import csv
    output = io.StringIO(newline='')
    writer = csv.writer(output, delimiter=';', lineterminator='\r\n')
    writer.writerow(HEADERS)
    for row in saved['results']:
        writer.writerow([_csv_text(value) for value in _table_row(row)])
    return output.getvalue().encode('utf-8-sig'), 'text/csv; charset=utf-8', filename
