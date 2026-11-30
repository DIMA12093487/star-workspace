"""Read-only production acceptance for Telegram source tab + future mailings.
All non-GET browser requests are blocked. No live search/account/dispatch action.
"""
import hashlib,json,sqlite3,sys
from pathlib import Path
from urllib.request import urlopen
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
BASE='http://127.0.0.1:8766'
BEFORE=ROOT/'scratch/telegram-mailings-nav-before.json'

def fingerprint():
    db=sqlite3.connect((ROOT/'.runtime/workspace.sqlite3').resolve().as_uri()+'?mode=ro',uri=True)
    out={table:{key:hashlib.sha256(raw.encode()).hexdigest() for key,raw in db.execute('SELECT '+('job_id' if table=='reader_checkpoints' else 'id')+',data FROM '+table)} for table in ('jobs','leads','reader_checkpoints')}
    db.close();return out

def main():
    if sys.argv[1:]==['--before']:
        before=fingerprint();BEFORE.write_text(json.dumps(before),encoding='utf-8')
        print(json.dumps({'saved_baseline':True,'counts':{k:len(v) for k,v in before.items()}}));return
    before=json.loads(BEFORE.read_text(encoding='utf-8'))
    with urlopen(BASE+'/api/jobs',timeout=5) as response:jobs=json.load(response)
    assert not any(j['status'] in ('running','stopping') for j in jobs),'Do not verify idle baseline during active job'
    posts=[];external=[];api=[];errors=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome',headless=True)
        try:
            page=browser.new_page(viewport={'width':1440,'height':1050})
            page.on('pageerror',lambda e:errors.append(str(e)))
            def guard(route):
                request=route.request
                if request.method!='GET':posts.append({'url':request.url,'method':request.method});route.abort();return
                if not request.url.startswith(BASE+'/'):external.append(request.url);route.abort();return
                if '/api/' in request.url:api.append(request.url)
                route.continue_()
            page.route('**/*',guard)
            page.goto(BASE);page.wait_for_function('document.getElementById("rows").children.length===10')
            self_count=page.locator('#rows tr').count();assert self_count==10
            assert page.locator('#provider-tabs [role=tab]').all_text_contents()==['Яндекс','Google','2ГИС','Авито','Telegram']
            assert page.locator('#provider-tabs #open-mailings').count()==0
            page.locator('#view-history').click();first=page.locator('#all-history-rows input[type=checkbox]').first;first.check()
            selected=page.locator('#history-selected-count').inner_text()
            page.locator('#query').fill('TESTONLY unsent draft');page.locator('#city').fill('Москва')
            initial_api=list(api)
            page.locator('#provider-telegram').click()
            assert page.locator('#provider-title').inner_text()=='Telegram'
            assert page.locator('#provider-placeholder').is_visible()
            assert 'В разработке' in page.locator('#provider-placeholder').inner_text()
            assert page.locator('#start').is_disabled()
            page.locator('#open-mailings').click()
            assert page.locator('#mailings').evaluate('(node)=>node.open')
            assert 'Сообщения не отправляются' in page.locator('#mailings').inner_text()
            assert page.locator('#provider-telegram').get_attribute('aria-selected')=='true'
            assert page.evaluate('localStorage.getItem("repustar.simple.provider")')=='telegram'
            page.keyboard.press('Escape')
            assert not page.locator('#mailings').evaluate('(node)=>node.open')
            assert page.locator('#open-mailings').evaluate('(node)=>node===document.activeElement')
            page.locator('#provider-yandex').click()
            assert page.locator('#query').input_value()=='TESTONLY unsent draft'
            assert page.locator('#history-selected-count').inner_text()==selected
            assert page.locator('#all-history-rows input[type=checkbox]').first.is_checked()
            page.locator('#provider-telegram').click();page.reload()
            page.wait_for_function('document.getElementById("provider-telegram").getAttribute("aria-selected")==="true"')
            widths=[]
            for width in (320,390,768,1024,1440):
                page.set_viewport_size({'width':width,'height':1050})
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),width
                assert page.locator('#provider-telegram').bounding_box()['height']>=44
                assert page.locator('#open-mailings').bounding_box()['height']>=44
                page.locator('#open-mailings').click()
                assert page.locator('#mailings').is_visible()
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),width
                page.locator('#mailings-close').click();widths.append(width)
            assert not posts and not external and not errors,(posts,external,errors)
            assert all(url==BASE+'/api/jobs' for url in api),api
            page.set_viewport_size({'width':1440,'height':1050});page.screenshot(path=str(ROOT/'scratch/telegram-source-production.png'),full_page=True)
            page.locator('#open-mailings').click();page.screenshot(path=str(ROOT/'scratch/future-mailings-production.png'),full_page=True)
        finally:browser.close()
    after=fingerprint();assert after==before,'UI navigation mutated stored data'
    proof={'verified':True,'source_tabs':['Яндекс','Google','2ГИС','Авито','Telegram'],'mailings_separate':True,'telegram_placeholder_not_connector':True,'mailings_placeholder_no_dispatch':True,'post_requests':posts,'external_requests':external,'page_errors':errors,'draft_and_selection_preserved':True,'provider_restore_verified':True,'escape_focus_restore_verified':True,'widths_without_overflow':widths,'history_unchanged':{k:len(v) for k,v in after.items()}}
    (ROOT/'scratch/telegram-mailings-nav-production-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(proof,ensure_ascii=False))
if __name__=='__main__':main()
