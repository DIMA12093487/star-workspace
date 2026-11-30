"""Non-emitting public source health diagnostics; NOT a production lead adapter.

API:
  analyze_page(source_id, html) -> health dict (pure, no I/O).
  diagnose(*, source_ids=None, evidence_dir=None, fetch=None) -> report dict.

Live calls require an evidence/public-sources-* directory in this repository.
Default: exactly four allowlisted page attempts, no pagination or detail fetches.
Transport: existing maps_reader.SafeHTTP (public DNS, pinned IP, finite limits).
Injected fetch is for offline tests only. No callbacks, runtime writes, Sheets
access, imports, leads, messaging or activation. Office-link counts are page
observations, NOT qualified/unique businesses or complete city coverage.
Parent MUST retain fail-closed Sheets dedup before any future lead discovery;
this report deliberately cannot be passed to the panel's import API.

CLI (explicit finite public diagnostic):
  env -u PYTHONPATH python -B public_sources.py --evidence-dir evidence/public-sources-live
"""
import argparse
import hashlib
import html
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import time
from datetime import datetime, timezone
from urllib.parse import quote, urljoin, urlsplit

ROOT = Path(__file__).resolve().parent
SOURCES = {
    '2gis_moscow': ('https://2gis.ru/moscow/search/' + quote('Клиники и медицинские центры'), 'public_directory', '2ГИС'),
    'invitro_moscow': ('https://www.invitro.ru/offices/moscow/', 'official_brand_directory', 'ИНВИТРО'),
    'smclinic': ('https://www.smclinic.ru/clinics/sm-klinika-na-ul-yaroslavskaya/', 'official_brand_page', 'СМ-Клиника'),
    'medsi': ('https://medsi.ru/clinics/', 'official_brand_directory', 'МЕДСИ'),
}
LIMITATIONS = [
    'Diagnostic only: no lead discovery, qualification, import or Sheets reads/writes.',
    'One allowlisted page per source; no retries, detail crawling, pagination or browser-gate bypass.',
    'Only INVITRO Moscow office-card markup is recognized; other HTTP 200 pages are not claimed as supported connectors.',
    'Counts are unique Moscow detail links observed in one official page, not verified operating businesses or complete city coverage.',
    'Sample detail URLs are observed links, not independently fetched pages; no contact or operating-status inference.',
    'Upstream transport may reject embedded captcha widgets; transport_rejected does not prove an actual access challenge.',
]


def _stamp():
    return datetime.now(timezone.utc).isoformat()


class _OfficeCards(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.active = None
        self.cards = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get('class', '').split()
        if tag == 'div':
            self.depth += 1
            if 'offices_card' in classes and self.active is None:
                self.active = dict(depth=self.depth, href='', name=[], address=[], address_depth=None)
            if self.active and 'offices_card__address' in classes:
                self.active['address_depth'] = self.depth
        if self.active and tag == 'a' and 'offices_card__link' in classes:
            self.active['href'] = attrs.get('href', '')

    def handle_data(self, data):
        if self.active and self.active['address_depth'] is not None:
            self.active['address'].append(data)

    def handle_endtag(self, tag):
        if tag != 'div':
            return
        if self.active:
            if self.depth == self.active['address_depth']:
                self.active['address_depth'] = None
            if self.depth == self.active['depth']:
                self.cards.append(self.active)
                self.active = None
        self.depth = max(0, self.depth - 1)


def analyze_page(source_id, text):
    """Recognize observed health, never return lead/company records."""
    if source_id not in SOURCES or not isinstance(text, str):
        raise ValueError('Unknown source or invalid page')
    title = re.search(r'<title\b[^>]*>(.*?)</title>', text, re.I | re.S)
    result = dict(status='no_verified_directory', title=html.unescape(re.sub('<[^>]+>', '', title[1])).strip()[:240] if title else None,
                  observed_office_links=0, duplicate_office_cards=0, out_of_scope_cards=0,
                  sample_urls=[], coverage='single_page_only', detail_pages_fetched=0)
    low = text.casefold()
    if source_id == '2gis_moscow' and ('/museum/museum.js' in low or '2гис советует обновить браузер' in low):
        result['status'] = 'browser_gate'
        return result
    if source_id != 'invitro_moscow':
        return result
    parser = _OfficeCards()
    parser.feed(text)
    seen = set()
    for card in parser.cards:
        url = urljoin(SOURCES[source_id][0], card['href'])
        parts = urlsplit(url)
        address = ' '.join(card['address'])
        # Exact same-origin, exact directory route and numeric ID; explicit city.
        if (parts.scheme != 'https' or parts.netloc != 'www.invitro.ru'
                or parts.path != '/offices/moscow/clinic.php'
                or not re.fullmatch(r'ID=[1-9][0-9]*', parts.query)
                or parts.fragment
                or not re.search(r'\bг\.\s*Москва\b', address, re.I)):
            result['out_of_scope_cards'] += 1
            continue
        if url in seen:
            result['duplicate_office_cards'] += 1
        seen.add(url)
    result['observed_office_links'] = len(seen)
    result['sample_urls'] = sorted(seen)[:3]
    if seen:
        result['status'] = 'available_directory'
    return result


def _evidence_path(value):
    if value is None:
        return None
    target = Path(value).resolve()
    if target.parent != ROOT / 'evidence' or not target.name.startswith('public-sources-'):
        raise ValueError('Evidence must be directly under repository evidence/public-sources-*')
    return target


def diagnose(*, source_ids=None, evidence_dir=None, fetch=None):
    """Return bounded truthful health report. No production integration/side effects.

    Counts.errors = checked sources not yielding a recognized directory, including
    HTTP errors, transport rejection, browser gate and unsupported/changed markup.
    Counts.http_requests counts recorded requests including redirects (live only).
    """
    ids = list(SOURCES) if source_ids is None else list(source_ids)
    if not ids or len(ids) > len(SOURCES) or len(set(ids)) != len(ids) or any(x not in SOURCES for x in ids):
        raise ValueError('Choose unique allowlisted source IDs')
    evidence = _evidence_path(evidence_dir)
    if fetch is None and evidence is None:
        raise ValueError('Live diagnostics require explicit public evidence directory')
    if evidence:
        # Avoid mixing request metadata with a previous run, or overwriting evidence.
        if evidence.exists() and any(evidence.iterdir()):
            raise ValueError('Use an empty/new evidence directory per run')
        evidence.mkdir(parents=True, exist_ok=True)
    live = fetch is None
    report = dict(schema='public-source-health-v1', mode='non_emitting_diagnostic', checked_at=_stamp(),
                  discovery_enabled=False, leads_emitted=0, sheets_accessed=False,
                  limitations=list(LIMITATIONS), sources=[])
    for sid in ids:
        url, provenance, brand = SOURCES[sid]
        started = time.monotonic()
        record = dict(source_id=sid, requested_url=url, provenance=provenance, brand=brand,
                      status='transport_error', observed_office_links=0, http_status=None,
                      sample_urls=[], detail_pages_fetched=0, error=None)
        source_evidence = evidence / sid if evidence else None
        try:
            if live:
                from maps_reader import SafeHTTP
                text = SafeHTTP(evidence_dir=source_evidence).get(url)
            else:
                text = fetch(url)
            record.update(analyze_page(sid, text))
            record['content_sha256'] = hashlib.sha256(text.encode('utf-8')).hexdigest()
        except Exception as exc:
            # Never persist arbitrary exception text (tokens/paths may be present).
            message = str(exc)
            status_match = re.fullmatch(r'Публичный HTTP статус ([0-9]{3})', message)
            if status_match:
                record.update(status='http_error', http_status=int(status_match[1]))
            elif 'заблокирована/капча' in message:
                record['status'] = 'transport_rejected'
            record['error'] = dict(code=record['status'], exception_type=type(exc).__name__)
        metadata = []
        if source_evidence and source_evidence.exists():
            for f in source_evidence.glob('*.json'):
                item = json.loads(f.read_text(encoding='utf-8'))
                metadata.append(item)
        metadata.sort(key=lambda item: item['checked_at'])
        if metadata:
            record['final_url'] = metadata[-1]['url']
            record['http_status'] = metadata[-1]['http_status']
        record['http_requests'] = len(metadata) if live else None
        record['elapsed_seconds'] = round(time.monotonic() - started, 3)
        report['sources'].append(record)
    records = report['sources']
    available = sum(r['status'] == 'available_directory' for r in records)
    report['counts'] = dict(requested=len(ids), checked=len(records), available_directories=available,
                          errors=len(records) - available,
                          observed_office_links=sum(r['observed_office_links'] for r in records),
                          http_requests=sum(r['http_requests'] or 0 for r in records) if live else None)
    report['status_counts'] = {s: sum(r['status'] == s for r in records) for s in sorted({r['status'] for r in records})}
    if evidence:
        (evidence / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence-dir', required=True)
    parser.add_argument('--source', action='append', choices=list(SOURCES))
    args = parser.parse_args()
    print(json.dumps(diagnose(source_ids=args.source, evidence_dir=args.evidence_dir), ensure_ascii=False, indent=2))
