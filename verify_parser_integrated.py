"""Real browser verification; disposable scratch DB, never production.
--live performs a bounded genuine Maps search with three-tab/history dedup.
--own-registration checks ONLY the pinned own work number through UI and Telegram.
Any TESTONLY self-record is explicitly a fixture, never a discovered company.
"""
import argparse
import hashlib
import json
from pathlib import Path
import socket
import tempfile
import threading
import time
from playwright.sync_api import sync_playwright, expect
import communications as comm
import server


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--own-registration', action='store_true')
    args = parser.parse_args()
    scratch = Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch')
    result = {'live_search': None, 'own_registration': None}
    with tempfile.TemporaryDirectory(prefix='parser-integrated-', dir=scratch) as tmp:
        store = server.Store(tmp)
        manager = server.Manager(store)
        http = server.make_server(manager, 0)
        thread = threading.Thread(target=http.serve_forever)
        thread.start()
        origin = 'http://127.0.0.1:' + str(http.server_port)
        try:
            if args.live:
                settings = dict(query='автосервисы', city='Москва', limit=3,
                                rating_enabled=False, rating_max=4.2,
                                reviews_enabled=False, reviews_min=100,
                                branches_enabled=False, branches_min=4,
                                site_enabled=False, site_mode='without',
                                hide_networks=False, phone_required=False,
                                discovery_passes=1, budget_seconds=90)
                job = manager.start({'kind': 'maps', 'settings': settings})
                deadline = time.monotonic() + 150
                last = None
                while job['status'] in ('running', 'stopping'):
                    if time.monotonic() > deadline:
                        manager.cancel(job['id'])
                        raise RuntimeError('Live verification deadline exceeded')
                    time.sleep(0.25)
                    job = store.get(job['id'])
                    progress = (job.get('progress', {}).get('stage'), len(job['results']))
                    if progress != last:
                        print(json.dumps({'live_progress': progress}, ensure_ascii=False), flush=True)
                        last = progress
                result['live_search'] = {'status': job['status'], 'count': len(job['results']),
                    'reason': job['summary'].get('reason'), 'errors': job['errors'],
                    'names': [row['name'] for row in job['results']],
                    'rejections': job['summary'].get('rejection_counts'),
                    'source': 'genuine current Maps and Google/history dedup'}
                (scratch / 'parser-live-job.json').write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding='utf-8')
                print(json.dumps(result['live_search'], ensure_ascii=False), flush=True)
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel='chrome', headless=True)
                try:
                    page = browser.new_page(viewport={'width': 1440, 'height': 1100})
                    errors, posts, external = [], [], []
                    page.on('pageerror', lambda error: errors.append(str(error)))
                    def guard(route):
                        request = route.request
                        if not request.url.startswith(origin + '/'):
                            external.append(request.url)
                            route.abort()
                            return
                        if request.method != 'GET':
                            posts.append(request.url[len(origin):])
                        route.continue_()
                    page.route('**/*', guard)
                    page.goto(origin + '/workspace', wait_until='networkidle')
                    expect(page.locator('#start')).to_be_enabled()
                    assert posts == [], posts
                    for field in ['rating-enabled', 'reviews-enabled', 'branches-enabled', 'site-enabled']:
                        page.locator('#' + field).uncheck()
                    page.reload(wait_until='networkidle')
                    for field in ['rating-enabled', 'reviews-enabled', 'branches-enabled', 'site-enabled']:
                        expect(page.locator('#' + field)).not_to_be_checked()
                    if args.live:
                        assert job['results'], 'Live search did not produce any accepted rows'
                        expect(page.locator('#rows tr')).to_have_count(len(job['results']))
                        expect(page.locator('#export-controls')).to_be_visible()
                        download_paths = {}
                        for fmt in ('xlsx', 'csv', 'json'):
                            page.locator('#export-format').select_option(fmt)
                            with page.expect_download() as download_event:
                                page.locator('#export-download').click()
                            download = download_event.value
                            target = scratch / ('parser-live-export.' + fmt)
                            download.save_as(str(target))
                            assert target.stat().st_size > 0
                            download_paths[fmt] = str(target)
                        from openpyxl import load_workbook
                        workbook = load_workbook(download_paths['xlsx'])
                        sheet = workbook.active
                        assert sheet.max_row == len(job['results']) + 1
                        assert [sheet.cell(i+2, 1).value for i in range(len(job['results']))] == [r['name'] for r in job['results']]
                        assert sheet['E2'].value == '\n'.join(job['results'][0]['phones'])
                        assert sheet['E2'].data_type == 's'
                        workbook.close()
                        exported = json.loads(Path(download_paths['json']).read_text(encoding='utf-8'))
                        assert [r['name'] for r in exported['results']] == [r['name'] for r in job['results']]
                        import csv
                        with Path(download_paths['csv']).open(encoding='utf-8-sig', newline='') as csv_file:
                            csv_rows = list(csv.reader(csv_file, delimiter=';'))
                        assert len(csv_rows) == len(job['results']) + 1
                        result['exports'] = {'count': len(job['results']), 'readback_verified': True, 'files': download_paths}
                        page.screenshot(path=str(scratch / 'parser-live-browser.png'), full_page=True)
                    if args.own_registration:
                        self_job = store.create({'kind': 'maps', 'settings': {
                            'query': 'TESTONLY проверка своего рабочего номера', 'city': 'Москва'}})
                        self_record = {'key': 'TESTONLY:self',
                            'name': 'TESTONLY · свой рабочий аккаунт, не найденный лид',
                            'phones': ['+' + comm._APPROVED_PHONE], 'city': 'Москва',
                            'rating': None, 'reviews': None, 'evidence': []}
                        store.update(self_job['id'], {'status': 'completed', 'results': [self_record]})
                        page.reload(wait_until='networkidle')
                        expect(page.locator('#rows tr')).to_have_count(1)
                        page.locator('#rows button', has_text='Подробнее').click()
                        expect(page.locator('#registration-telegram-0')).to_be_visible()
                        assert posts == [], posts
                        before = hashlib.sha256(comm._SESSION.read_bytes()).hexdigest()
                        page.locator('#registration-telegram-0').click()
                        expect(page.locator('#registration-result-0')).to_contain_text('Telegram подтверждён', timeout=45000)
                        expect(page.locator('#registration-result-0 a')).to_have_attribute('href', 'https://t.me/repustar')
                        assert hashlib.sha256(comm._SESSION.read_bytes()).hexdigest() == before
                        result['own_registration'] = {'status': 'confirmed', 'method': 'real UI -> protected HTTP -> MTProto resolvePhone',
                            'target': 'pinned own work number only', 'session_unchanged': True,
                            'messages_sent': 0, 'contacts_imported': 0}
                        assert posts == ['/api/registration/check'], posts
                        # Mobile drawer remains usable without horizontal page overflow.
                        page.set_viewport_size({'width': 390, 'height': 844})
                        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
                    assert not errors, errors
                    assert not external, external
                    result.update(page_errors=errors, browser_external_requests=external, explicit_posts=posts)
                finally:
                    browser.close()
        finally:
            http.shutdown(); http.server_close(); thread.join(3)
            manager.close(); store.close()
    try:
        sock = socket.create_connection(('127.0.0.1', http.server_port), timeout=1)
    except OSError:
        pass
    else:
        sock.close()
        raise AssertionError('Ephemeral server still running')
    assert not Path(tmp).exists()
    result['ephemeral_cleaned'] = True
    (scratch / 'parser-integrated-verification.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
