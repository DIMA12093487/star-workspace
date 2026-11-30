"""Read-only captured replay of the reported name-only dedup defect.

Reads the pre-repair SQLite backup and recorded HTTP bodies only. Unknown URLs
stop the replay; no invented response, production write, or live network call.
"""
import importlib.util
import json
from pathlib import Path
import socket
import sqlite3
import subprocess
import threading
from unittest.mock import patch

import maps_reader as current

ROOT = Path(__file__).resolve().parent
SCRATCH = Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch')
STATE = SCRATCH / 'parser-dedup-repair-state.json'
JOB_ID = 'ed381a51a01145bfb55e93067a88d5ce'


def replay(module, settings, known, captures):
    calls = []
    missing = []

    def fetch(url):
        if url not in captures:
            missing.append(url)
            raise module.p.Stopped('archive_coverage_end')
        meta, path = captures[url]
        calls.append(url)
        if meta.get('curl_exit'):
            raise module.p.Unavailable('Recorded HTTP transport failure')
        if meta.get('http_status') != 200:
            raise module.p.Unavailable('Recorded HTTP status')
        text = path.read_text(encoding='utf-8', errors='replace')
        module.p.assert_page(text)
        return text

    with patch.object(socket, 'socket', side_effect=AssertionError('Network forbidden')), \
         patch.object(subprocess, 'run', side_effect=AssertionError('Subprocess forbidden')):
        result = module.Reader(fetch=fetch, sheets=lambda: set(), local_known=lambda: set(known)).run(
            settings, lambda _: None, threading.Event())
    return {
        'captured_fetches': len(calls),
        'missing_urls': missing,
        'reviewed': result['progress']['reviewed'],
        'accepted': len(result['results']),
        'rejected': result['progress']['rejected'],
        'rejection_counts': result['summary']['rejection_counts'],
        'errors': result['errors'],
    }


def main():
    state = json.loads(STATE.read_text(encoding='utf-8'))
    backup = Path(state['backup'])
    with sqlite3.connect((backup / 'workspace.sqlite3').as_uri() + '?mode=ro', uri=True) as db:
        job = json.loads(db.execute('SELECT data FROM jobs WHERE id=?', (JOB_ID,)).fetchone()[0])
        checkpoint = json.loads(db.execute('SELECT data FROM reader_checkpoints WHERE job_id=?', (JOB_ID,)).fetchone()[0])
        known = {key for key, in db.execute(
            'SELECT DISTINCT identity FROM local_accepted_identities WHERE job_id!=?', (JOB_ID,))}
        from local_identity_index import identities
        for data, in db.execute('SELECT data FROM leads'):
            known.update(identities(json.loads(data), current.p.identity))

    captures = {}
    for meta_path in (ROOT / '.runtime' / 'evidence' / JOB_ID).glob('*.json'):
        meta = json.loads(meta_path.read_text(encoding='utf-8'))
        body = meta_path.with_suffix('.html')
        if body.is_file():
            captures[meta['url']] = (meta, body)

    spec = importlib.util.spec_from_file_location('dedup_before_repair', backup / 'maps_reader.py')
    before_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(before_module)
    before = replay(before_module, job['settings'], known, captures)
    after = replay(current, job['settings'], known, captures)
    assert before['accepted'] == len(job['results']) == 0, before
    assert before['reviewed'] == job['progress']['reviewed'], before
    assert before['rejection_counts'] == job['summary']['rejection_counts'], before
    assert before['captured_fetches'] == job['progress']['fetched'], before
    assert after['rejected'] == sum(after['rejection_counts'].values()), after
    assert after['missing_urls'], 'replay must expose incomplete capture coverage'

    # Audit the identity seam for ALL original observations, independently of
    # missing detail captures. This is not a replay of subsequent qualification.
    exclusions = {current.p.norm(x) for x in ('Cofix', 'Кофикс', 'Слепая Курица')}
    old_known = new_known = 0
    released = []
    for row in checkpoint['observations'].values():
        if not current.is_in_scope(row['address'], job['settings']['city'], job['settings']['include_moscow_region']):
            continue
        if row['status'] not in ('open', 'operating'):
            continue
        record = dict(key='org:' + row['id'], name=row['name'],
                      site=current.safe_link(current.advertised_site(row)),
                      maps_url=current.p.maps_url(row))
        keys = current.p.identity(record)
        chain = row.get('chain', {}).get('id')
        explicit = current.p.norm(row['name']) in exclusions
        chain_match = bool(chain and 'chain:' + str(chain) in known)
        old_match = bool(keys & known) or chain_match or explicit
        new_match = bool({key for key in keys if not key.startswith('name:')} & known) or chain_match or explicit
        old_known += old_match
        new_known += new_match
        if old_match and not new_match:
            released.append({key: row[key] for key in ('id', 'name', 'address', 'rating', 'source_url')})
    assert old_known == job['summary']['rejection_counts']['already_known'], old_known
    assert old_known > new_known, (old_known, new_known)
    four_ids = {'158617509146', '71599558731', '3133954685', '68941616361'}
    assert four_ids <= {row['id'] for row in released}
    identity_audit = dict(observations=len(checkpoint['observations']),
                          before_known=old_known, after_known=new_known,
                          name_only_released=len(released), released= released)
    proof = {'job_id': JOB_ID, 'mode': 'captured_only_not_live_search',
             'before': before, 'after_partial': after, 'identity_audit': identity_audit,
             'production_writes': 0, 'live_requests': 0,
             'limitation': 'New pipeline reaches a formerly skipped detail URL absent from archive; full new-search result is unknown. Identity audit does not imply contact qualification.'}
    output = SCRATCH / 'parser-dedup-name-replay-proof.json'
    output.write_text(json.dumps(proof, ensure_ascii=False, indent=2), encoding='utf-8')
    summary = proof | {'identity_audit': {key: value for key, value in identity_audit.items() if key != 'released'}}
    print(json.dumps(summary, ensure_ascii=False))
    print('PROOF', output)


if __name__ == '__main__':
    main()
