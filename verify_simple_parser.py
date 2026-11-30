"""Browser acceptance for the simple parser. --live uses real Maps/read-only dedup.
--own-registration checks ONLY our previously pinned own business account.
All workspaces are disposable scratch dirs. No production writes or messages.
"""
import argparse
import csv
import hashlib
import json
import re
from pathlib import Path
import socket
import tempfile
import threading
import time
from playwright.sync_api import sync_playwright, expect
import server

SCRATCH = Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch')

def main():
    parser = argparse.ArgumentParser(); parser.add_argument('--live', action='store_true'); parser.add_argument('--own-registration', action='store_true'); args = parser.parse_args()
    proof = {'live': args.live, 'own_registration': None, 'messages_sent': 0, 'contacts_imported': 0}
    with tempfile.TemporaryDirectory(prefix='simple-parser-acceptance-', dir=SCRATCH) as tmp:
        store = server.Store(tmp); manager = server.Manager(store); http = server.make_server(manager, 0)
        thread = threading.Thread(target=http.serve_forever); thread.start(); origin = f'http://127.0.0.1:{http.server_port}'
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel='chrome', headless=True)
                try:
                    context = browser.new_context(viewport={'width': 1440, 'height': 1040}, reduced_motion='reduce')
                    page = context.new_page(); errors = []; posts = []; external = []
                    page.on('pageerror', lambda e: errors.append(str(e)))
                    def guard(route):
                        req = route.request
                        if not req.url.startswith(origin + '/'):
                            external.append(req.url); route.abort(); return
                        if req.method != 'GET': posts.append(req.url[len(origin):])
                        route.continue_()
                    context.route('**/*', guard)
                    page.goto(origin, wait_until='networkidle')
                    expect(page.locator('#start')).to_be_enabled()
                    assert not posts, posts
                    page.locator('#query').fill('автосервисы'); page.locator('#city').fill('Москва')
                    page.locator('#weak-enabled').uncheck()
                    expect(page.locator('#rating-max')).to_be_disabled(); expect(page.locator('#reviews-max')).to_be_disabled()
                    page.reload(wait_until='networkidle')
                    expect(page.locator('#weak-enabled')).not_to_be_checked(); expect(page.locator('#query')).to_have_value('автосервисы')
                    proof['persistence_and_disabled'] = True
                    widths = []
                    for width in (1440, 1024, 768, 390, 320):
                        page.set_viewport_size({'width':width,'height':1040})
                        assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1'), width
                        widths.append(width)
                    proof['viewport_widths'] = widths
                    page.set_viewport_size({'width':1440,'height':1040})
                    page.screenshot(path=str(SCRATCH/'simple-parser-empty.png'), full_page=True)
                    if args.live:
                        page.locator('#limit').select_option('5'); page.locator('#start').click()
                        expect(page.locator('#stop')).to_be_enabled(timeout=10000)
                        deadline = time.monotonic() + 220
                        while True:
                            jobs = store.jobs()
                            if jobs and jobs[0]['status'] not in ('running','stopping'):
                                job = jobs[0]; break
                            if time.monotonic() > deadline:
                                if jobs: manager.cancel(jobs[0]['id'])
                                raise AssertionError('Bounded live UI search timed out')
                            page.wait_for_timeout(250)
                        assert job['results'], {'status':job['status'],'errors':job['errors'],'summary':job['summary']}
                        expect(page.locator('#rows tr')).to_have_count(len(job['results']), timeout=10000)
                        expect(page.locator('#start')).to_be_enabled(timeout=10000)
                        assert posts == ['/api/jobs'], posts
                        assert store.leads() == []
                        proof['search'] = {'id':job['id'],'status':job['status'],'names':[r['name'] for r in job['results']],'count':len(job['results']),'settings':job['settings'],'reason':job['summary']['reason']}
                        assert not job['settings']['rating_enabled']; assert not job['settings']['reviews_max_enabled']
                        (SCRATCH/'simple-parser-live-job.json').write_text(json.dumps(job,ensure_ascii=False,indent=2),encoding='utf-8')
                        downloads = {}
                        for fmt in ('xlsx','csv','json'):
                            page.locator('#export-format').select_option(fmt)
                            with page.expect_download() as event: page.locator('#export-download').click()
                            path = SCRATCH/f'simple-parser-live.{fmt}'; event.value.save_as(str(path)); assert path.stat().st_size
                            downloads[fmt] = str(path)
                        from openpyxl import load_workbook
                        workbook = load_workbook(downloads['xlsx']); sheet = workbook.active
                        assert sheet.max_row == len(job['results']) + 1
                        assert [sheet.cell(i+2,1).value for i in range(len(job['results']))] == [r['name'] for r in job['results']]
                        assert sheet['E2'].data_type == 's'; workbook.close()
                        exported = json.loads(Path(downloads['json']).read_text(encoding='utf-8'))
                        assert [r['name'] for r in exported['results']] == [r['name'] for r in job['results']]
                        with Path(downloads['csv']).open(encoding='utf-8-sig',newline='') as f: assert len(list(csv.reader(f,delimiter=';'))) == len(job['results']) + 1
                        proof['exports'] = {'files':downloads,'readback_verified':True}
                        page.screenshot(path=str(SCRATCH/'simple-parser-results.png'),full_page=True)
                        page.reload(wait_until='networkidle')
                        expect(page.locator('#rows tr')).to_have_count(len(job['results']))
                        proof['results_after_reload'] = True
                    if args.own_registration:
                        import communications as comm
                        before = hashlib.sha256(comm._SESSION.read_bytes()).hexdigest()
                        own = store.create({'kind':'maps','settings':{'query':'TESTONLY свой рабочий аккаунт','city':'Москва'}})
                        record = {'key':'TESTONLY:self','name':'TESTONLY · свой аккаунт, не найденный лид','city':'Москва','phones':['+'+comm._APPROVED_PHONE],'rating':None,'reviews':None,'evidence':[]}
                        store.update(own['id'], {'status':'completed','results':[record]})
                        page.reload(wait_until='networkidle')
                        expect(page.locator('#rows tr')).to_have_count(1)
                        before_posts = list(posts)
                        page.locator('#rows tr').get_by_role('button',name=record['name'],exact=True).click()
                        dialog = page.locator('#details'); expect(dialog).to_be_visible()
                        button = dialog.get_by_role('button',name=re.compile(r'^Проверить Telegram'))
                        expect(button).to_be_visible(); assert posts == before_posts
                        button.click()
                        expect(dialog).to_contain_text('подтверждён',timeout=45000)
                        expect(dialog.locator('a[href="https://t.me/repustar"]')).to_be_visible()
                        assert posts[-1] == '/api/registration/check'
                        assert hashlib.sha256(comm._SESSION.read_bytes()).hexdigest() == before
                        proof['own_registration'] = {'confirmed':True,'session_unchanged':True,'fixture':'TESTONLY own work account, not a found company'}
                    assert not errors, errors; assert not external, external
                    assert all(x == '/api/jobs' or x == '/api/registration/check' for x in posts), posts
                    proof.update(browser_errors=errors,browser_external_requests=external,explicit_posts=posts)
                    context.close()
                finally: browser.close()
        finally:
            http.shutdown(); http.server_close(); thread.join(3); manager.close(); store.close()
    try:
        sock = socket.create_connection(('127.0.0.1',http.server_port),timeout=1)
    except OSError: pass
    else: sock.close(); raise AssertionError('Ephemeral listener still active')
    assert not Path(tmp).exists(); proof['ephemeral_cleaned'] = True
    (SCRATCH/'simple-parser-acceptance.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(proof,ensure_ascii=False,indent=2))

if __name__ == '__main__': main()
