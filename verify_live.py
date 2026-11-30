"""Finite production HTTP acceptance: real source, authority dedup, local import only."""
import http.client as http_client
import json
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path
import server

ROOT = Path(__file__).resolve().parent

def run():
    tag = datetime.now().strftime('%Y%m%d-%H%M%S')
    backup = ROOT / 'backups' / ('before-live-' + tag)
    backup.mkdir(parents=True)
    db = ROOT / '.runtime' / 'workspace.sqlite3'
    if db.exists():
        with sqlite3.connect(db) as source, sqlite3.connect(backup / 'workspace.sqlite3') as target:
            source.backup(target)
    store = server.Store(ROOT / '.runtime')
    manager = server.Manager(store)
    http = server.make_server(manager, 0)
    thread = threading.Thread(target=http.serve_forever)
    thread.start()
    origin = 'http://127.0.0.1:' + str(http.server_port)
    def request(path, body=None):
        conn = http_client.HTTPConnection('127.0.0.1', http.server_port, timeout=8)
        try:
            conn.request('GET' if body is None else 'POST', path,
                         body=None if body is None else json.dumps(body).encode(),
                         headers={'Origin': origin, 'X-Repustar-Request': '1', 'Content-Type': 'application/json'})
            response = conn.getresponse()
            data = json.loads(response.read())
            if response.status not in (200, 201):
                raise RuntimeError('HTTP ' + str(response.status))
            return data
        finally:
            conn.close()
    proof = {'testonly': False, 'google_writes': False, 'messages_sent': 0, 'started_at': server.m.p.stamp()}
    try:
        before = request('/api/leads')
        job = request('/api/jobs', {'kind': 'maps', 'settings': {'query': 'салоны красоты', 'city': 'Москва', 'limit': 3, 'phone_required': True, 'budget_seconds': 120}})
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            job = request('/api/jobs/' + job['id'])
            if job['status'] not in ('running', 'stopping'):
                break
            time.sleep(1)
        else:
            request('/api/jobs/' + job['id'] + '/cancel', {})
            raise RuntimeError('Finite verification deadline')
        proof.update(job_id=job['id'], status=job['status'], summary=job['summary'], progress=job['progress'], errors=job['errors'])
        results = job['results']
        assert len(results) == job['summary']['accepted'] == job['progress']['accepted']
        assert job['summary']['shortfall'] == max(0, job['settings']['limit'] - len(results))
        for company in results:
            assert company['city'] == 'Москва' and server.m.p.in_city(company['address'], 'Москва')
            assert server.m.safe_link(company['maps_url']) and company['evidence'] and company['phones']
            assert company['site'] is None or server.m.safe_link(company['site'])
            assert not company['name'].startswith('TESTONLY')
        proof['companies'] = [{'key': c['key'], 'name': c['name'], 'maps_url': c['maps_url'], 'site': c['site'], 'rating': c['rating'], 'reviews': c['reviews'], 'evidence_count': len(c['evidence'])} for c in results]
        if results:
            selection = {'job_id': job['id'], 'keys': [c['key'] for c in results]}
            first = request('/api/import', selection)
            after = request('/api/leads')
            repeat = request('/api/import', selection)
            reread = request('/api/leads')
            assert len(after) == len(before) + first['imported']
            assert repeat['imported'] == 0 and repeat['duplicates'] == len(results)
            assert reread == after
            for c in first['leads']:
                assert any(v['key'] == c['key'] and v['origin_job_id'] == job['id'] for v in after)
            proof['import'] = {k: first[k] for k in ('imported', 'duplicates')}
            proof['repeat_import'] = {k: repeat[k] for k in ('imported', 'duplicates')}
            proof['readback_count'] = len(after)
        else:
            proof['blocker'] = 'No accepted real results; import not attempted'
    finally:
        http.shutdown(); http.server_close(); thread.join(5)
        manager.close(); store.close()
        proof['server_stopped'] = not thread.is_alive()
        proof['finished_at'] = server.m.p.stamp()
        (ROOT / 'evidence' / ('live-acceptance-' + tag + '.json')).write_text(json.dumps(proof, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(proof, ensure_ascii=False, indent=2))
    return proof

if __name__ == '__main__':
    run()
