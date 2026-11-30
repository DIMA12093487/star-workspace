"""TESTONLY foreground test-owned loopback server + isolated Chrome; no providers."""
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
from lead_workspace import LeadWorkspace
from lead_workspace_http import LeadWorkspaceAPI
from test_lead_workspace import job

ROOT=Path(__file__).parent
CSP="default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data: blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"

class WorkspaceBrowserTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.repo=LeadWorkspace(Path(self.tmp.name)/'leads.sqlite3')
        self.source=job();self.source['results'][0]['name']='TESTONLY <img src=x onerror=alert(1)> Studio'
        self.source['results'][0]['website']='javascript:alert(1)'
        self.api=LeadWorkspaceAPI(self.repo,lambda key:self.source if key=='job1' else {})
        self.writes=[];self.errors=[]
        owner=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def respond(self,code,data,mime='application/json'):
                if mime=='application/json':data=json.dumps(data,ensure_ascii=False).encode()
                elif isinstance(data,str):data=data.encode()
                self.send_response(code);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(data)))
                self.send_header('Content-Security-Policy',CSP);self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(data)
            def do_GET(self):
                path=urlsplit(self.path).path
                if path=='/':return self.respond(200,'<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/simple-parser.css"><link rel="stylesheet" href="/leads-workspace.css"><body data-provider="yandex"><main id="leads"></main><script src="/leads-workspace.js"></script><script src="/boot.js"></script></body></html>','text/html')
                if path=='/boot.js':return self.respond(200,"window.workspace=RepustarLeads.mount(document,{root:document.querySelector('#leads'),selection:{job_id:'job1',keys:['org:1','org:2']}});",'application/javascript')
                if path in ['/simple-parser.css','/leads-workspace.css','/leads-workspace.js']:
                    file=ROOT/'web'/path[1:]
                    if not file.exists():return self.respond(404,{})
                    return self.respond(200,file.read_bytes(),'text/css' if path.endswith('.css') else 'application/javascript')
                if path.startswith('/fonts/'):
                    file=ROOT/'web'/path[1:]
                    if file.is_file():return self.respond(200,file.read_bytes(),'font/woff2')
                code,data=owner.api.handle('GET',self.path);self.respond(code,data)
            def mutate(self):
                owner.writes.append((self.command,self.path))
                if self.headers.get('X-Repustar-Request')!='1':return self.respond(403,{})
                body=json.loads(self.rfile.read(int(self.headers.get('Content-Length','0'))))
                code,data=owner.api.handle(self.command,self.path,body);self.respond(code,data)
            do_POST=mutate
            do_PATCH=mutate
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.addCleanup(self.stop_server)
        self.pw=sync_playwright().start();self.addCleanup(self.pw.stop)
        self.browser=self.pw.chromium.launch(channel='chrome',headless=True);self.addCleanup(self.browser.close)
        self.page=self.browser.new_page(viewport={'width':1440,'height':1000})
        self.page.on('pageerror',lambda e:self.errors.append(str(e)))
        self.url='http://127.0.0.1:'+str(self.server.server_port)+'/'

    def stop_server(self):
        self.server.shutdown();self.server.server_close();self.thread.join()

    def test_import_edit_filters_reload_local_draft_and_mobile(self):
        p=self.page;p.goto(self.url)
        p.get_by_role('button',name='Добавить выбранные компании',exact=True).click(timeout=3000)
        p.locator('.lw-row').first.wait_for()
        self.assertEqual(p.locator('.lw-row').count(),2)
        self.assertEqual(p.locator('.lw-row img').count(),0)
        p.locator('.lw-row').filter(has_text='<img').click()
        p.locator('[data-field="notes"]').fill('TESTONLY persistent note')
        p.locator('[data-field="draft"]').fill('TESTONLY local draft; never sent')
        p.locator('[data-field="status"]').select_option('client')
        p.get_by_role('button',name='Сохранить карточку',exact=True).click()
        p.get_by_text('Сохранено локально',exact=True).wait_for()
        self.assertEqual(self.repo.list({'status':'client'})[0]['notes'],'TESTONLY persistent note')
        self.assertEqual(p.locator('a[href^="javascript:"]').count(),0)
        self.assertIn('Чтение диалогов не подключено',p.locator('.lw-conversation').text_content())
        p.reload();p.locator('[data-field="notes"]').wait_for()
        self.assertEqual(p.locator('[data-field="draft"]').input_value(),'TESTONLY local draft; never sent')
        p.keyboard.press('Escape')
        self.assertTrue(p.locator('.lw-row').filter(has_text='<img').evaluate('(e)=>e===document.activeElement'))
        p.locator('[name="channels"][value="telegram"]').check()
        p.wait_for_function('()=>document.querySelectorAll(".lw-row").length===1')
        p.reload();p.locator('.lw-row').wait_for()
        self.assertTrue(p.locator('[name="channels"][value="telegram"]').is_checked())
        for width in (1440,390,320):
            p.set_viewport_size({'width':width,'height':1000})
            p.locator('.lw-row').click()
            self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth'))
            folder=ROOT/'scratch'/'lead-workspace-evidence';folder.mkdir(parents=True,exist_ok=True)
            p.screenshot(path=str(folder/f'workspace-{width}.png'),full_page=True)
            p.keyboard.press('Escape')
        self.assertEqual(self.errors,[])
        self.assertFalse(any('/send' in path or '/sync' in path for _,path in self.writes))

    def test_legacy_archive_is_explicit_complete_and_never_clears_browser_storage(self):
        p=self.page;legacy={'version':1,'template':'TESTONLY template','queue':[{'key':'org:old','name':'TESTONLY legacy','status':'replied','proposal':'TESTONLY proposal'}],'blocked':['blocked@example.test']}
        p.goto(self.url)
        p.evaluate('(value)=>localStorage.setItem("repustar.mailings.workspace.v1",JSON.stringify(value))',legacy)
        p.reload()
        self.assertEqual(self.repo.legacy(),[])
        p.get_by_role('button',name='Сохранить прежнюю очередь',exact=True).click(timeout=3000)
        p.get_by_text('Прежняя очередь сохранена отдельно; статусы не подтверждают сообщения.',exact=True).wait_for()
        self.assertEqual(self.repo.legacy()[0]['payload'],legacy)
        self.assertEqual(p.evaluate('JSON.parse(localStorage.getItem("repustar.mailings.workspace.v1"))'),legacy)
        p.get_by_text('Прежняя очередь и шаблоны',exact=True).click()
        self.assertIn('TESTONLY proposal',p.locator('.lw-legacy').text_content())
        self.assertIn('blocked@example.test',p.locator('.lw-legacy').text_content())
        self.assertEqual(self.repo.list(),[])
        p.reload();p.get_by_text('Прежняя очередь и шаблоны',exact=True).click()
        self.assertIn('TESTONLY template',p.locator('.lw-legacy').text_content())
        self.assertEqual(self.errors,[])

    def test_selected_thread_refresh_renders_events_without_losing_unsaved_draft(self):
        ids=self.repo.import_selected(job(),['org:1']);calls=[]
        thread=self.api.threads.bind(ids[0],'telegram','TESTONLY-account','peer1','https://t.me/testonly',True)
        def reader(binding):
            calls.append(binding)
            return {'messages':[dict(id='1',direction='outgoing',timestamp='2026-11-08T10:00:00Z',text='TESTONLY outgoing'),dict(id='2',direction='incoming',timestamp='2026-11-08T11:00:00Z',text='TESTONLY <script> literal incoming')],'coverage':{'complete':False,'checked_at':'2026-11-08T12:00:00Z'}}
        self.api.sync_thread=reader
        p=self.page;p.goto(self.url);p.locator('.lw-row').click()
        self.assertEqual(calls,[])
        p.locator('[data-field="draft"]').fill('TESTONLY unsaved draft')
        p.get_by_role('button',name='Обновить выбранный диалог',exact=True).click(timeout=3000)
        p.get_by_text('TESTONLY <script> literal incoming',exact=True).wait_for()
        self.assertEqual(p.locator('[data-field="draft"]').input_value(),'TESTONLY unsaved draft')
        self.assertEqual(p.locator('.lw-message').count(),2)
        self.assertIn('Есть входящее в сохранённой истории · Актуальность не подтверждена',p.locator('.lw-timeline').text_content())
        self.assertEqual(len(calls),1);self.assertEqual(calls[0]['id'],thread)
        self.assertEqual(p.locator('.lw-message script').count(),0)
        self.assertFalse(any('/send' in path for _,path in self.writes))
        self.assertEqual(self.errors,[])

    def test_explicit_channel_binding_and_bounded_refresh_disposal(self):
        ids=self.repo.import_selected(job(),['org:1']); calls=[]; resolved=[]
        self.api.account_choices=lambda:[dict(id='TESTONLY-account',provider='telegram',label='Рабочий аккаунт',read_available=True)]
        def resolve(provider,account,endpoint):
            resolved.append(endpoint)
            return dict(provider=provider,account_id=account,endpoint=endpoint,peer_id='telegram:7:user:8',self_id='7')
        self.api.resolve_thread=resolve
        def reader(binding):
            calls.append(binding['id'])
            return dict(messages=[],coverage=dict(complete=False))
        self.api.sync_thread=reader
        p=self.page
        p.route('**/*',lambda route:route.continue_() if route.request.url.startswith(self.url) else route.abort())
        p.clock.install();p.goto(self.url);p.locator('.lw-row').click()
        p.get_by_role('button',name='Telegram',exact=True).click()
        p.locator('[name="bind_account"]').select_option('TESTONLY-account')
        p.locator('[name="bind_endpoint"]').select_option('https://t.me/testonly')
        self.assertEqual(calls,[]);self.assertEqual(resolved,[])
        self.assertIn('Рабочий аккаунт',p.locator('[name="bind_account"]').text_content())
        p.get_by_role('button',name='Открыть переписку',exact=True).click()
        p.get_by_text('История обновлена',exact=True).wait_for()
        self.assertEqual(len(resolved),1);self.assertEqual(len(calls),1)
        p.locator('[data-field="draft"]').fill('TESTONLY unsaved')
        p.clock.fast_forward(29999);self.assertEqual(len(calls),1)
        p.clock.fast_forward(2)
        p.wait_for_function('()=>document.querySelector(".lw-sync-notice").textContent==="История обновлена"')
        p.wait_for_timeout(100)
        self.assertEqual(len(calls),2)
        self.assertEqual(p.locator('[data-field="draft"]').input_value(),'TESTONLY unsaved')
        p.get_by_role('button',name='WhatsApp',exact=True).click()
        self.assertTrue(p.get_by_role('button',name='Открыть переписку',exact=True).is_disabled())
        p.clock.fast_forward(60000);self.assertEqual(len(calls),2)
        p.evaluate('workspace.destroy()');p.clock.fast_forward(120000)
        self.assertEqual(len(calls),2);self.assertEqual(self.errors,[])

    def test_failed_bind_does_not_refresh_previously_selected_thread(self):
        ids=self.repo.import_selected(job(),['org:1']);calls=[]
        self.api.threads.bind(ids[0],'telegram','old-account','peer1','https://t.me/testonly',True)
        self.api.account_choices=lambda:[dict(id='new-account',provider='telegram',label='Новый аккаунт',read_available=True)]
        def fail(*args):raise RuntimeError('TESTONLY')
        self.api.resolve_thread=fail
        self.api.sync_thread=lambda binding:calls.append(binding)
        p=self.page;p.goto(self.url);p.locator('.lw-row').click()
        p.locator('[name="bind_account"]').select_option('new-account')
        p.locator('[name="bind_endpoint"]').select_option('https://t.me/testonly')
        p.get_by_role('button',name='Открыть переписку',exact=True).click()
        p.get_by_text('Не удалось подтвердить выбранный контакт и аккаунт.',exact=True).wait_for()
        p.wait_for_timeout(100);self.assertEqual(calls,[])

    def test_refresh_no_overlap_backoff_visibility_and_pagehide(self):
        ids=self.repo.import_selected(job(),['org:1'])
        thread=self.api.threads.bind(ids[0],'telegram','TESTONLY-account','peer1','https://t.me/testonly',True)
        self.api.sync_thread=lambda binding:dict(messages=[],coverage=dict(complete=False))
        p=self.page;p.clock.install();p.goto(self.url);p.locator('.lw-row').click()
        p.locator('[name="thread"]').wait_for();held=[]
        p.route('**/sync',lambda route:held.append(route))
        p.clock.fast_forward(30001);p.wait_for_timeout(50)
        self.assertEqual(len(held),1)
        p.clock.fast_forward(30001);p.wait_for_timeout(50)
        self.assertEqual(len(held),1)
        held[0].fulfill(status=503,json={'message':'TESTONLY failed'})
        p.get_by_text('TESTONLY failed',exact=True).wait_for()
        p.clock.fast_forward(30001);self.assertEqual(len(held),1)
        p.clock.fast_forward(30001);p.wait_for_timeout(50);self.assertEqual(len(held),2)
        held[1].fulfill(json=self.api.detail(ids[0]));p.get_by_text('История обновлена',exact=True).wait_for()
        p.evaluate("Object.defineProperty(document,'hidden',{configurable:true,value:true});document.dispatchEvent(new Event('visibilitychange'))")
        p.clock.fast_forward(90000);self.assertEqual(len(held),2)
        p.evaluate("Object.defineProperty(document,'hidden',{configurable:true,value:false});document.dispatchEvent(new Event('visibilitychange'))")
        p.clock.fast_forward(30001);p.wait_for_timeout(50);self.assertEqual(len(held),3)
        held[2].fulfill(json=self.api.detail(ids[0]));p.get_by_text('История обновлена',exact=True).wait_for()
        p.evaluate("window.dispatchEvent(new Event('pagehide'))")
        p.clock.fast_forward(90000);self.assertEqual(len(held),3)
        self.assertEqual(self.errors,[])

    def test_late_detail_cannot_replace_new_selection_and_back_restores_focus(self):
        ids=self.repo.import_selected(job(),['org:1','org:2'])
        p=self.page;p.goto(self.url);p.locator('.lw-row').first.wait_for()
        held=[]
        p.route('**/api/lead-workspace/leads/'+ids[0],lambda route:held.append(route))
        p.locator('.lw-row[data-id="'+ids[0]+'"]').click()
        p.wait_for_function('()=>document.querySelector(".lw-conversation").textContent.includes("Загрузка")')
        self.assertFalse(p.locator('.lw-list-panel').is_visible())
        p.keyboard.press('Escape')
        self.assertTrue(p.locator('.lw-list-panel').is_visible())
        p.locator('.lw-row[data-id="'+ids[1]+'"]').click()
        p.locator('.lw-inspector').get_by_text('Second branch',exact=True).wait_for()
        held[0].fulfill(json=self.api.detail(ids[0]))
        p.wait_for_timeout(80)
        self.assertIn('Second branch',p.locator('.lw-inspector').text_content())
        self.assertNotIn('First branch',p.locator('.lw-inspector').text_content())
        p.keyboard.press('Escape')
        self.assertTrue(p.locator('.lw-row[data-id="'+ids[1]+'"]').evaluate('(e)=>e===document.activeElement'))
        p.locator('[name="q"]').fill('nothing matches')
        p.wait_for_function('()=>document.querySelectorAll(".lw-row").length===0')
        p.get_by_role('button',name='Сбросить фильтры',exact=True).click()
        p.wait_for_function('()=>document.querySelectorAll(".lw-row").length===2')
        p.emulate_media(reduced_motion='reduce')
        self.assertEqual(p.locator('.lw-row').first.evaluate('(e)=>getComputedStyle(e).animationName'),'none')
        self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])

if __name__=='__main__':unittest.main()
