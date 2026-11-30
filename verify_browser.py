"""Finite actual Chromium workflow on a backup of real local leads, no fixtures/accounts."""
import json
import sqlite3
import threading
from pathlib import Path
from datetime import datetime
from playwright.sync_api import sync_playwright
import server

ROOT=Path(__file__).resolve().parent

def main():
    tag=datetime.now().strftime('%Y%m%d-%H%M%S')
    directory=ROOT/'backups'/('browser-real-snapshot-'+tag)
    directory.mkdir(parents=True)
    with sqlite3.connect(ROOT/'.runtime/workspace.sqlite3') as src,sqlite3.connect(directory/'workspace.sqlite3') as dst: src.backup(dst)
    store=server.Store(directory); manager=server.Manager(store); http=server.make_server(manager,0)
    thread=threading.Thread(target=http.serve_forever); thread.start()
    origin='http://127.0.0.1:'+str(http.server_port)
    proof={'data':'real_local_snapshot_no_fixtures','google_writes':False,'messages_sent':0,'widths':[],'errors':[]}
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chrome',headless=True)
            try:
                for width in (1440,390):
                    page=browser.new_page(viewport={'width':width,'height':960})
                    page.on('pageerror',lambda e:proof['errors'].append(type(e).__name__))
                    page.goto(origin,wait_until='networkidle')
                    page.locator('#nav-leads').click()
                    page.locator('#rows tr').first.wait_for()
                    count=page.locator('#rows tr').count()
                    page.screenshot(path=str(ROOT/'evidence'/('morning-browser-'+str(width)+'.png')),full_page=True)
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'page overflow'
                    page.locator('#rows tr').first.get_by_role('button',name='Подробнее').click()
                    page.locator('#lead-next-action').fill('Проверить потребность и публичную роль контакта до обращения')
                    page.locator('#lead-note').fill('Роль ЛПР не установлена. Наличие карточки не подтверждает спрос.')
                    page.locator('#qualification-form button').click()
                    page.locator('#qualification-form').wait_for()
                    page.wait_for_function("() => document.querySelector('#lead-note')?.value === '' && [...document.querySelectorAll('#drawer-content li')].some(e=>e.textContent.includes('Роль ЛПР не установлена.'))")
                    page.locator('#qualification-form').scroll_into_view_if_needed()
                    page.screenshot(path=str(ROOT/'evidence'/('morning-drawer-'+str(width)+'.png')))
                    assert page.locator('#drawer').evaluate('(e)=>e.scrollWidth<=e.clientWidth'), 'drawer overflow'
                    page.locator('#drawer').evaluate('(e)=>e.scrollTop=0')
                    page.locator('#close-drawer').click()
                    # No connection probe here: passive snapshot only, no account access.
                    status=page.evaluate("async()=>await(await fetch('/api/connections')).json()")
                    assert not status['outbound_allowed'] and not status['conversations_allowed']
                    page.reload(wait_until='networkidle'); page.locator('#nav-leads').click()
                    assert page.locator('#rows tr').count()==count
                    page.locator('#rows tr').first.get_by_role('button',name='Подробнее').click()
                    assert page.locator('#lead-next-action').input_value().startswith('Проверить потребность')
                    page.locator('#drawer').evaluate('(e)=>e.scrollTop=0');page.locator('#close-drawer').click()
                    contact_index=next(i for i,lead in enumerate(store.leads()) if lead.get('telegram') or lead.get('whatsapp'))
                    page.locator('#rows tr').nth(contact_index).get_by_role('button',name='Подробнее').click()
                    page.locator('#draft-text').fill('Здравствуйте! Подскажите, кто у вас отвечает за обратную связь клиентов и репутацию?')
                    with page.expect_response(lambda r:r.url.endswith('/api/workspace/draft') and r.request.method=='POST') as response:
                        page.locator('#draft-form button[type=submit]').click()
                    saved=response.value.json();assert saved['draft']['sent'] is False and saved['draft']['state']=='local_only'
                    page.wait_for_function('() => !document.querySelector("#draft-form button[type=submit]").disabled')
                    assert page.locator('#draft-send').is_disabled()
                    page.locator('#draft-form').scroll_into_view_if_needed()
                    page.screenshot(path=str(ROOT/'evidence'/('morning-composer-'+str(width)+'.png')))
                    assert page.locator('#drawer').evaluate('(e)=>e.scrollWidth<=e.clientWidth')
                    proof['widths'].append({'width':width,'rows':count,'reload_retained':True,'qualification_saved':True,'local_draft_saved':True,'send_disabled':True,'page_overflow':False,'drawer_overflow':False})
                    page.close()
            finally: browser.close()
        assert not proof['errors']
        leads=store.leads(); proof['history_events']=sum(len(l.get('history',[])) for l in leads)
    finally:
        http.shutdown();http.server_close();thread.join(5);manager.close();store.close()
        proof['server_stopped']=not thread.is_alive()
        (ROOT/'evidence'/'browser-morning.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(proof,ensure_ascii=False,indent=2))

if __name__=='__main__': main()
