"""Staged assets, real shared shell, loopback-only in-memory fixtures. No live DB/providers."""
import json
import mimetypes
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parent
STAGE = ROOT / '.staging/mailings-cleanup/web'
EVIDENCE = Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch/mailings-cleanup-evidence')

def point(key, name, **kw):
    return dict(key=key, org_id=key.split(':')[-1], name=name, source='yandex', address='Москва, Тестовая, 1', city='Москва', category='Мебель', rating=4.2, reviews=7, branches_min=2, branch_scope='city', branches_exact=True, phones=['+79990000001'], emails=['fixture@example.test'], telegram=['https://t.me/fixture'], whatsapp=['https://wa.me/79990000001'], **kw)

class MailingsCleanup(unittest.TestCase):
    def setUp(self):
        self.writes=[]; self.errors=[]; self.external=[]; self.templates=[]; self.unavailable=False
        self.jobs=[dict(id='a'*32,kind='maps',status='completed',created_at='2026-11-10T09:00:00Z',settings={'city':'Москва','query':'Мебель'},results=[point('org:1','TESTONLY Альфа'),point('org:2','TESTONLY Бета')]),dict(id='b'*32,kind='maps',status='completed',created_at='2026-10-01T09:00:00Z',settings={'city':'Москва'},results=[point('org:1','TESTONLY Альфа старая'),point('org:3','TESTONLY Гамма')]),dict(id='c'*32,kind='google_maps',status='completed',created_at='2026-11-09T09:00:00Z',settings={},results=[point('google:g1','TESTONLY Google')|{'source':'google','rating':0,'reviews':0,'branch_scope':'unknown'}]),dict(id='d'*32,kind='dgis',status='completed',created_at='2026-11-08T09:00:00Z',settings={},results=[point('2gis:44','TESTONLY 2ГИС')|{'source':'2gis'}])]
        self.lead=dict(id='lead1',provider='yandex',point_key='org:1',facts=self.jobs[0]['results'][0],status='new',priority=0,reply={'state':'not_checked'},channels={'telegram':['https://t.me/fixture'],'email':['fixture@example.test']},threads=[],occurrences=[{'job_id':'a'*32,'search_date':'2026-11-10','settings':{'city':'Москва'}}],search_date='2026-11-10',draft='PRIVATE COMPANY DRAFT',notes='',revision=1,bind_available=False,sync_available=False)
        owner=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*a): pass
            def respond(self,code,data,mime='application/json'):
                body=json.dumps(data,ensure_ascii=False).encode() if mime=='application/json' else data if isinstance(data,bytes) else data.encode()
                self.send_response(code);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(body)));self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' blob:; object-src 'none'; base-uri 'none'; form-action 'self'");self.end_headers();self.wfile.write(body)
            def do_GET(self):
                path=urlsplit(self.path).path
                if path=='/api/jobs':return self.respond(200,owner.jobs)
                if path.startswith('/api/mailings/'):
                    if owner.unavailable:return self.respond(503,{'message':'TESTONLY API недоступен'})
                    if path.endswith('/accounts'):return self.respond(200,{'items':[dict(id=c+'1',provider=c,label='TESTONLY '+c,phase='connected',connected=True,outbound_allowed=False) for c in ('telegram','whatsapp','email')]+[dict(id='telegram2',provider='telegram',label='TESTONLY second Telegram',phase='connected',connected=True,outbound_allowed=False)]})
                    return self.respond(200,{'items':[t for t in owner.templates if 'channel='+t['channel'] in self.path]})
                if path=='/api/lead-workspace/leads':return self.respond(200,{'items':[owner.lead]})
                if path=='/api/lead-workspace/leads/lead1':return self.respond(200,owner.lead)
                if path=='/api/lead-workspace/accounts' or path=='/api/lead-workspace/legacy':return self.respond(200,{'items':[]})
                if path.startswith('/api/'):
                    return self.respond(200,{'connected':False,'phase':'disconnected','items':[],'jobs':[]})
                shell_routes={'/','/mailings','/workspace','/crm','/connections/telegram','/connections/whatsapp','/connections/email'}
                for source in ('yandex-maps-parser','google-maps-parser','2gis-parser','avito-parser','telegram-parser'):
                    shell_routes.update('/'+source+suffix for suffix in ('','/history','/console'))
                file=ROOT/'web'/('simple-parser.html' if path in shell_routes else path.lstrip('/'))
                if path in ('/leads-workspace.js','/leads-workspace.css'):file=STAGE/path[1:]
                if file.is_file():return self.respond(200,file.read_bytes(),mimetypes.guess_type(str(file))[0] or 'application/octet-stream')
                return self.respond(404,{})
            def do_POST(self):
                data=json.loads(self.rfile.read(int(self.headers.get('Content-Length','0'))));owner.writes.append((self.path,data))
                if self.path=='/api/mailings/templates':
                    item=data|{'id':str(len(owner.templates)+1),'revision':1,'last_used_at':None};owner.templates.append(item);return self.respond(200,item)
                if self.path.endswith('/delete'):
                    ident=self.path.split('/')[-2];owner.templates[:]=[t for t in owner.templates if t['id']!=ident];return self.respond(200,{'id':ident,'deleted':True})
                if self.path.endswith('/use'):
                    item=next(t for t in owner.templates if t['id']==self.path.split('/')[-2]);item['last_used_at']='2026-11-11T12:00:00Z';return self.respond(200,item)
                if self.path=='/api/mailings/preview':return self.respond(200,{'eligible':data['selection'],'skipped':[],'counts':{'selected':len(data['selection']),'eligible':len(data['selection']),'skipped':0},'outbound_allowed':False,'reason':'Адаптер отправки не подключён'})
                if self.path=='/api/mailings/campaigns':return self.respond(409,{'message':'Адаптер отправки не подключён'})
                return self.respond(409,{'message':'Unexpected mutation blocked'})
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler);self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.addCleanup(self.stop_server)
        self.pw=sync_playwright().start();self.addCleanup(self.pw.stop)
        self.browser=self.pw.chromium.launch(channel='chrome',headless=True);self.addCleanup(self.browser.close)
        self.p=self.browser.new_page(viewport={'width':1440,'height':1100});self.p.set_default_timeout(6000)
        self.url='http://127.0.0.1:'+str(self.server.server_port)+'/'
        def guard(route):
            if route.request.url.startswith(self.url):route.continue_()
            else:self.external.append(route.request.url);route.abort()
        self.p.route('**/*',guard);self.p.on('pageerror',lambda e:self.errors.append(str(e)))
    def stop_server(self):self.server.shutdown();self.server.server_close();self.thread.join()
    def open(self):
        self.p.goto(self.url+'#/mailings');self.p.locator('.lw-row').first.wait_for();return self.p
    def test_cleanup_copy_inline_filters_and_stale_account(self):
        p=self.open()
        p.evaluate('''()=>{localStorage.setItem('repustar.mailings.workspace.v1',JSON.stringify({archive:'KEEP'}));localStorage.setItem('repustar.mailings.history-view.v1',JSON.stringify({filters:{account:'stale-account'}}));}''')
        p.reload();p.locator('.mw-compose').first.wait_for()
        self.assertEqual(p.locator('.lw-heading h1,.mw-channel-number,[name="account"],.lw-legacy,.lw-toolbar button').count(),0)
        self.assertEqual(p.locator('.lw-row').count(),5)
        self.assertEqual(p.locator('.mw-filter-city [name="reply_state"]').count(),1)
        self.assertEqual(p.locator('.mw-filter-city details').count(),0)
        priority=p.locator('.mw-filter-city [name="priority"]').bounding_box(); reply=p.locator('.mw-filter-city [name="reply_state"]').bounding_box()
        self.assertGreater(reply['y'],priority['y'])
        self.assertEqual(p.locator('.mw-filter-city').evaluate('e=>[...e.children].findIndex(n=>n.querySelector("[name=reply_state]"))-[...e.children].findIndex(n=>n.querySelector("[name=priority]"))'),1)
        for text in ['Компании из истории · подготовка обращений по каналам','Сохранённых шаблонов пока нет','можно несколько','Подключение не означает готовность к отправке','Один первый контакт в каждом канале','Сохранить прежнюю очередь','Обновить список']:
            self.assertNotIn(text,p.locator('#leads-workspace').text_content())
        for box in p.locator('.mw-compose').all():
            self.assertEqual(box.locator('[name="template_name"]').get_attribute('placeholder'),'Название нового шаблона')
            self.assertEqual(box.locator('[name="template_name"]').get_attribute('aria-label'),'Название нового шаблона')
            self.assertNotIn('Название нового шаблона',box.locator('.mw-template-box').text_content())
            self.assertTrue(box.locator('[data-action="start"]').is_disabled())
        self.assertEqual(p.evaluate('JSON.parse(localStorage.getItem("repustar.mailings.workspace.v1")).archive'),'KEEP')
        self.assertEqual(self.writes,[])

    def test_delete_template_confirmation_persistence_mru_and_draft_safety(self):
        self.templates=[dict(id=str(i),channel='telegram',name='TESTONLY template '+str(i),text='TEXT '+str(i),last_used_at='2026-11-10' if i==4 else None,revision=1) for i in range(5)]
        p=self.open();box=p.locator('.mw-compose[data-channel="telegram"]')
        choose=box.locator('[data-template-id="4"]');choose.wait_for();choose.click()
        expect(box.locator('textarea')).to_have_value('TEXT 4')
        self.assertEqual(box.locator('.mw-template-notice').text_content(),'')
        remove=box.get_by_role('button',name='Удалить шаблон TESTONLY template 4',exact=True)
        self.assertEqual(remove.evaluate('e=>e.parentElement.querySelector("[data-template-id]").parentElement===e.parentElement'),True)
        self.assertEqual(box.locator('button button').count(),0)
        p.once('dialog',lambda d:d.dismiss());remove.click();self.assertEqual(len(self.templates),5)
        p.locator('.mw-select').first.check();box.locator('[data-account-id]').first.check()
        box.locator('[data-action="preview"]').click();expect(box.locator('.mw-preview')).to_contain_text('Отправка отключена')
        self.assertEqual(self.writes[-1][1]['template_id'],'4')
        p.once('dialog',lambda d:d.accept());remove.click();expect(remove).to_have_count(0)
        expect(box.locator('textarea')).to_have_value('TEXT 4');self.assertTrue(box.locator('[data-action="start"]').is_disabled())
        box.locator('[data-action="preview"]').click();expect(box.locator('.mw-preview')).to_contain_text('Отправка отключена')
        self.assertNotIn('template_id',self.writes[-1][1])
        self.assertIn(('/api/mailings/templates/4/delete',{}),self.writes)
        self.assertEqual(self.lead['draft'],'PRIVATE COMPANY DRAFT')
        p.reload();box.locator('[data-template-id]').first.wait_for();self.assertEqual(box.locator('[data-template-id="4"]').count(),0)
        expect(box.locator('textarea')).to_have_value('TEXT 4')
        self.assertEqual([t['id'] for t in self.templates],['0','1','2','3'])
        self.assertFalse(any('/campaigns' in path or '/leads/' in path for path,_ in self.writes))
        self.assertEqual(self.errors,[])

    def test_template_save_is_quiet_and_delete_error_preserves_selection(self):
        p=self.open();box=p.locator('.mw-compose[data-channel="telegram"]')
        box.locator('textarea').fill('KEEP COMPOSE');box.locator('[name="template_name"]').fill('KEEP NAME')
        box.locator('[data-action="save-template"]').click();box.locator('[data-template-id]').wait_for()
        self.assertEqual(box.locator('.mw-template-notice').text_content(),'')
        box.locator('[data-template-id]').click();expect(box.locator('textarea')).to_have_value('KEEP COMPOSE')
        p.route('**/api/mailings/templates/1/delete',lambda r:r.fulfill(status=503,json={'message':'TESTONLY delete failed'}))
        p.once('dialog',lambda d:d.accept());box.get_by_role('button',name='Удалить шаблон KEEP NAME',exact=True).click()
        expect(box.locator('.mw-template-notice')).to_have_text('TESTONLY delete failed')
        self.assertEqual(len(self.templates),1);expect(box.locator('[data-template-id]')).to_have_attribute('aria-pressed','true')
        expect(box.locator('textarea')).to_have_value('KEEP COMPOSE');self.assertEqual(self.lead['draft'],'PRIVATE COMPANY DRAFT')
        self.assertTrue(box.locator('[data-action="start"]').is_disabled());self.assertEqual(self.errors,[])

    def test_wider_geometry_and_mobile_screenshots(self):
        p=self.open()
        self.templates=[dict(id='wide',channel='telegram',name='Длинное название сохранённого шаблона для проверки переноса',text='TEXT',last_used_at=None)]
        p.reload();p.locator('.mw-compose').first.wait_for()
        geometry=[]
        for width in (1440,390,320):
            p.set_viewport_size({'width':width,'height':1100})
            p.evaluate('document.fonts.ready')
            self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
            card=p.locator('.lw-list-panel').bounding_box();filters=p.locator('.lw-filters').bounding_box();compose=p.locator('.mw-compose').first.bounding_box()
            if width==1440:
                self.assertGreaterEqual(card['width'],340);self.assertLessEqual(card['width'],380)
                self.assertLessEqual(card['x'],292);self.assertLessEqual(width-(filters['x']+filters['width']),20)
                self.assertGreaterEqual(compose['width'],225)
            else:
                self.assertGreaterEqual(compose['width'],240)
            for target in ['.mw-template-remove','.mw-filter-city [name="reply_state"]']:
                rect=p.locator(target).first.bounding_box();self.assertGreaterEqual(rect['height'],44);self.assertLessEqual(rect['x']+rect['width'],width)
            geometry.append(dict(width=width,card=card,filters=filters,composer=compose))
            EVIDENCE.mkdir(parents=True,exist_ok=True);p.screenshot(path=str(EVIDENCE/f'cleanup-{width}.png'),full_page=True)
        (EVIDENCE/'geometry.json').write_text(json.dumps(geometry,indent=2),encoding='utf-8')
        self.assertEqual(self.errors,[]);self.assertEqual(self.external,[]);self.assertEqual(self.writes,[])

    def test_operating_layout_checkboxes_and_responsive(self):
        p=self.open();self.assertEqual(p.locator('.mw-compose').count(),3)
        self.assertTrue(p.locator('#workspace-sidebar').is_visible())
        p.locator('.mw-select').first.check();self.assertFalse(p.locator('.lw-workspace').evaluate('e=>e.classList.contains("lw-focused")'))
        p.reload();p.locator('.mw-select').first.wait_for();self.assertTrue(p.locator('.mw-select').first.is_checked())
        for width in (1440,390,320):
            p.set_viewport_size({'width':width,'height':1100});self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
            EVIDENCE.mkdir(parents=True,exist_ok=True);p.screenshot(path=str(EVIDENCE/f'mailings-{width}.png'),full_page=True)
        self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[]);self.assertEqual(self.external,[])
    def test_full_ordered_history_parity(self):
        p=self.open()
        cases=[{},*({'source':s} for s in ('yandex','google','2gis')),{'date_to':'2026-10-02'}, {'date_from':'2026-11-09'}, {'rating_enabled':True,'rating_min':4,'rating_max':None}, {'reviews_enabled':True,'reviews_min':0,'reviews_max':None},{'branches_enabled':True,'branches_min':2,'branches_max':2},{'city':'Москва'},{'telegram_required':True,'email_required':True,'message_match':'all'},{'niches':['Мебель']},{'site_enabled':True}]
        cases += [dict(sort_by=k,sort_dir=d) for k in ('name','date','rating','branches','contacts') for d in ('asc','desc')]
        for case in cases:
            p.evaluate('(f)=>localStorage.setItem("repustar.mailings.history-view.v1",JSON.stringify({filters:{...SimpleParser.historyFilterDefaults,...f}}))',case);p.reload();p.locator('.lw-count').filter(has_text='Компаний:').wait_for()
            expected=p.evaluate('''([jobs,f])=>{const h=SimpleParser,kind={yandex:'maps',google:'google_maps','2gis':'dgis'}[f.source];f={...h.historyFilterDefaults,...f};return h.sortHistory(h.historyCompanies(kind?jobs.filter(j=>j.kind===kind):jobs,f).filter(e=>h.historyMatches(e,f)),f).map(e=>[e.row.key,e.jobId])}''',[self.jobs,case])
            self.assertEqual(p.locator('.lw-row').evaluate_all('(es)=>es.map(e=>[e.dataset.pointKey,e.dataset.jobId])'),expected,case)
        self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])
    def test_readonly_company_detail_return_reload_and_drafts(self):
        p=self.open();p.locator('.lw-row[data-point-key="org:1"] .mw-open').click();p.locator('[data-field="draft"]').wait_for()
        self.assertFalse(p.locator('.lw-list-panel').is_visible());self.assertFalse(p.locator('.mw-compose-grid').is_visible());self.assertEqual(p.locator('[data-field="draft"]').input_value(),'PRIVATE COMPANY DRAFT')
        p.reload();p.locator('[data-field="draft"]').wait_for();p.keyboard.press('Escape');self.assertTrue(p.locator('.lw-list-panel').is_visible());self.assertEqual(self.writes,[])
        p.locator('.lw-row[data-point-key="google:g1"] .mw-open').click();p.locator('.lw-conversation h2').filter(has_text='TESTONLY Google').wait_for();self.assertFalse(p.locator('.lw-list-panel').is_visible());self.assertEqual(self.writes,[])
    def test_templates_preview_gate_persistence_and_unavailable(self):
        p=self.open();box=p.locator('[data-channel="telegram"].mw-compose');box.locator('textarea').fill('TESTONLY channel draft')
        box.locator('[name="template_name"]').fill('TESTONLY named template');box.locator('[data-action="save-template"]').click();box.locator('[data-template-id]').wait_for();self.assertEqual(self.templates[0]['text'],'TESTONLY channel draft')
        box.locator('textarea').fill('CHANGED');box.locator('[data-template-id]').click();expect(box.locator('textarea')).to_have_value('TESTONLY channel draft')
        p.locator('.mw-select').first.check();box.locator('[data-account-id]').first.check();box.locator('[data-action="preview"]').click();box.locator('.mw-preview').filter(has_text='Адаптер').wait_for();self.assertTrue(box.locator('[data-action="start"]').is_disabled())
        preview=next(body for path,body in self.writes if path.endswith('/preview'));self.assertEqual(preview['channel'],'telegram');self.assertEqual(len(preview['selection']),1);self.assertEqual(preview['account_ids'],['telegram1'])
        p.reload();p.locator('.mw-compose').first.wait_for();self.assertEqual(box.locator('textarea').input_value(),'TESTONLY channel draft');self.assertEqual(self.lead['draft'],'PRIVATE COMPANY DRAFT')
        self.unavailable=True;p.reload();p.locator('.mw-account-notice').filter(has_text='недоступен').first.wait_for();self.assertTrue(box.locator('[data-action="start"]').is_disabled());self.assertEqual(self.errors,[]);self.assertEqual(self.external,[])

    def test_template_catalog_mru_multi_accounts_and_stale_preview(self):
        self.templates=[dict(id=str(i),channel='telegram',name='TESTONLY template '+str(i),text='TEXT '+str(i),last_used_at='2026-11-10' if i==4 else None,revision=1) for i in range(5)]
        p=self.open();box=p.locator('.mw-compose[data-channel="telegram"]');box.locator('[data-template-id]').first.wait_for()
        self.assertEqual(box.locator('[data-template-id]').count(),3);self.assertEqual(box.locator('[data-template-id]').first.get_attribute('data-template-id'),'4')
        box.locator('[data-action="toggle-templates"]').click();self.assertEqual(box.locator('[data-template-id]').count(),5)
        box.locator('[data-template-id="1"]').click();expect(box.locator('textarea')).to_have_value('TEXT 1');self.assertEqual(box.locator('[data-template-id]').first.get_attribute('data-template-id'),'1')
        p.locator('.mw-select').first.check();box.locator('[data-account-id="telegram1"]').check();box.locator('[data-account-id="telegram2"]').check();held=[];p.route('**/api/mailings/preview',lambda r:held.append(r));box.locator('[data-action="preview"]').click();p.wait_for_timeout(80);self.assertEqual(len(held),1);self.assertEqual(held[0].request.post_data_json['account_ids'],['telegram1','telegram2'])
        box.locator('textarea').fill('NEW TEXT invalidates preview');held[0].fulfill(json={'eligible':[], 'skipped':[], 'counts':{'selected':1,'eligible':1,'skipped':0},'outbound_allowed':True})
        p.wait_for_timeout(80);self.assertTrue(box.locator('[data-action="start"]').is_disabled());self.assertEqual(self.errors,[])
    def test_history_filter_ui_reload_reset_and_company_back(self):
        p=self.open();p.locator('[name="source"]').select_option('google');expect(p.locator('.lw-row')).to_have_count(1)
        p.locator('[name="rating_enabled"]').check();p.locator('[name="rating_min"]').fill('4');expect(p.locator('.lw-row')).to_have_count(0)
        p.get_by_role('button',name='Сбросить фильтры',exact=True).click();expect(p.locator('.lw-row')).to_have_count(1)
        self.assertEqual(p.locator('[name="source"]').input_value(),'google');p.locator('.lw-row').click(position={'x':100,'y':90});p.locator('.lw-conversation h2').wait_for();p.reload();p.locator('.lw-conversation h2').wait_for()
        self.assertEqual(p.locator('.lw-row').first.get_attribute('data-job-id'),'c'*32)
        p.keyboard.press('Escape');self.assertEqual(p.locator('[name="source"]').input_value(),'google');self.assertTrue(p.locator('.lw-list-panel').is_visible())
        for width in (1440,390,320):
            p.set_viewport_size({'width':width,'height':1000});p.locator('.mw-open').click();self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'));p.keyboard.press('Escape')
        self.assertEqual(self.writes,[]);self.assertEqual(self.external,[]);self.assertEqual(self.errors,[])

    def test_shared_routes_remain_readonly(self):
        p=self.p
        for route,selector in [('/', '#settings'),('/#/mailings','.mw-compose'),('/#/connections?provider=email','#account-connections')]:
            p.goto(self.url.rstrip('/')+route);p.locator(selector).first.wait_for();self.assertTrue(p.locator('#workspace-sidebar').is_visible())
        self.assertEqual(self.writes,[]);self.assertEqual(self.external,[]);self.assertEqual(self.errors,[])

if __name__=='__main__':unittest.main()
