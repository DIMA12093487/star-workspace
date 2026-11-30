"""TESTONLY real production assets, isolated browser and temporary local lead DB."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
from lead_workspace import LeadWorkspace
from lead_workspace_http import LeadWorkspaceAPI
from test_lead_workspace import job

ROOT = Path(__file__).parent

class MailingsHistoryParityTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.repo = LeadWorkspace(Path(self.tmp.name)/'test.sqlite3')
        a = job(); a['id']='a'*32; a['kind']='maps'; a['created_at']='2026-11-01T12:00:00Z'
        b = json.loads(json.dumps(a)); b['id']='b'*32; b['created_at']='2026-11-08T12:00:00Z'
        b['results']=b['results'][:1]
        b['results'][0]['name']='TESTONLY newest'
        for j in [a,b]:
            for r in j['results']:
                r.update(source='yandex', category='Мебель', address='Москва, Тестовая улица', site_present=False, rating=3.5, reviews=12)
        self.jobs=[a,b]; self.writes=[]; self.errors=[]
        self.api=LeadWorkspaceAPI(self.repo, lambda key: next((j for j in self.jobs if j['id']==key), {}))
        owner=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def reply(self,code,data,mime='application/json'):
                if mime=='application/json': data=json.dumps(data,ensure_ascii=False).encode()
                elif isinstance(data,str): data=data.encode()
                self.send_response(code); self.send_header('Content-Type',mime)
                self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data: blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
                self.end_headers(); self.wfile.write(data)
            def do_GET(self):
                path=urlsplit(self.path).path
                if path=='/api/jobs': return self.reply(200,owner.jobs)
                if path.startswith('/api/jobs/'): return self.reply(200,next(j for j in owner.jobs if j['id']==path.split('/')[-1]))
                file=ROOT/'web'/('simple-parser.html' if path=='/' else path.lstrip('/'))
                if file.is_file(): return self.reply(200,file.read_bytes(),'text/html' if path=='/' else 'text/css' if path.endswith('.css') else 'application/javascript' if path.endswith('.js') else 'application/octet-stream')
                code,data=owner.api.handle('GET',self.path); self.reply(code,data)
            def mutate(self):
                body=json.loads(self.rfile.read(int(self.headers.get('Content-Length','0'))))
                owner.writes.append((self.command,self.path,body))
                code,data=owner.api.handle(self.command,self.path,body); self.reply(code,data)
            do_POST=mutate
            do_PATCH=mutate
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.addCleanup(self.server.server_close); self.addCleanup(self.server.shutdown)
        self.pw=sync_playwright().start(); self.addCleanup(self.pw.stop)
        self.browser=self.pw.chromium.launch(channel='chrome',headless=True); self.addCleanup(self.browser.close)
        self.page=self.browser.new_page(viewport={'width':1440,'height':1000})
        self.page.on('pageerror',lambda e:self.errors.append(str(e)))
        self.url=f'http://127.0.0.1:{self.server.server_port}/'
        self.page.route('**/*',lambda route:route.continue_() if route.request.url.startswith(self.url) else route.abort())

    def test_all_saved_points_match_history_without_automatic_import(self):
        p=self.page; p.goto(self.url+'#/mailings')
        p.wait_for_timeout(1000)
        self.assertEqual(p.locator('[data-point-key]').count(),2,'Mailings must show all saved accepted history points, not only imported leads')
        actual=p.locator('[data-point-key]').evaluate_all('(nodes)=>nodes.map(n=>[n.dataset.jobId,n.dataset.pointKey])')
        expected=p.evaluate('(jobs)=>SimpleParser.sortHistory(SimpleParser.historyCompanies(jobs,{}),{}).map(e=>[e.jobId,e.row.key])',self.jobs)
        self.assertEqual(actual,expected); self.assertEqual(self.repo.list(),[]); self.assertEqual(self.writes,[])
        self.assertEqual(self.errors,[])

    def test_history_filters_sort_and_separate_storage(self):
        p=self.page; p.goto(self.url+'#/mailings'); p.locator('[data-point-key]').first.wait_for()
        for name in ['city','queries','date_from','date_to','rating_enabled','rating_min','rating_max','include_unrated','reviews_enabled','reviews_min','reviews_max','branches_enabled','branches_min','branches_max','site_enabled','phone_required','telegram_required','whatsapp_required','vk_required','email_required','message_match','sort_by','sort_dir','status','priority','reply_state','account','source']:
            self.assertEqual(p.locator(f'[name="{name}"]').count(),1,name)
        self.assertEqual(p.locator('[name="sort_by"] option').evaluate_all('(nodes)=>nodes.map(n=>n.value)'),['date','name','branches','rating','contacts','status','priority','last_contact'])
        p.locator('[name="rating_enabled"]').check(); p.locator('[name="rating_max"]').fill('2')
        p.wait_for_timeout(450); self.assertEqual(p.locator('[data-point-key]').count(),0)
        p.locator('[name="rating_max"]').fill('5'); p.wait_for_timeout(450)
        self.assertEqual(p.locator('[data-point-key]').count(),2)
        p.locator('[name="sort_by"]').select_option('name'); p.locator('[name="sort_dir"]').select_option('asc'); p.wait_for_timeout(450)
        expected=p.evaluate('(jobs)=>SimpleParser.sortHistory(SimpleParser.historyCompanies(jobs),{sort_by:"name",sort_dir:"asc"}).map(e=>e.row.key)',self.jobs)
        self.assertEqual(p.locator('[data-point-key]').evaluate_all('(nodes)=>nodes.map(n=>n.dataset.pointKey)'),expected)
        self.assertIsNone(p.evaluate('localStorage.getItem("repustar.simple.history-filters.v1")'))
        p.reload(); p.locator('[data-point-key]').first.wait_for()
        self.assertEqual(p.locator('[name="sort_by"]').input_value(),'name')
        self.assertEqual(self.writes,[]); self.assertEqual(self.errors,[])

    def test_explicit_write_opens_local_draft_hides_list_all_widths_and_preserves_edits(self):
        p=self.page; p.goto(self.url+'#/mailings'); p.locator('[data-point-key]').first.wait_for()
        write=p.locator('[data-point-key]').first.get_by_role('button',name='Написать',exact=True)
        self.assertEqual(write.count(),1,'Each history point needs an explicit Write action')
        write.click(); p.locator('[data-field="draft"]').wait_for()
        self.assertEqual(len(self.repo.list()),1)
        self.assertEqual(self.writes[0][1],'/api/lead-workspace/import')
        self.assertEqual(self.writes[0][2],{'job_id':self.jobs[1]['id'],'keys':[self.jobs[1]['results'][0]['key']]})
        for width in (1440,1000,390,320):
            p.set_viewport_size({'width':width,'height':1000})
            self.assertFalse(p.locator('.lw-list-panel').is_visible(),f'Focused list must be absent at {width}')
            self.assertTrue(p.locator('.lw-conversation').is_visible())
            self.assertTrue(p.evaluate('()=>document.documentElement.scrollWidth<=innerWidth'))
        p.locator('[data-field="draft"]').fill('TESTONLY preserved draft')
        p.get_by_role('button',name='О компании',exact=True).click()
        p.locator('[data-field="notes"]').fill('TESTONLY preserved note')
        p.get_by_role('button',name='Сохранить карточку',exact=True).click()
        p.get_by_text('Сохранено локально',exact=True).wait_for()
        p.keyboard.press('Escape');p.set_viewport_size({'width':1440,'height':1000})
        p.locator('[data-point-key]').first.get_by_role('button',name='Написать',exact=True).click()
        p.locator('[data-field="draft"]').wait_for()
        self.assertEqual(p.locator('[data-field="draft"]').input_value(),'TESTONLY preserved draft')
        self.assertEqual(p.locator('[data-field="notes"]').input_value(),'TESTONLY preserved note')
        self.assertEqual(len([w for w in self.writes if w[1].endswith('/import')]),1)
        self.assertFalse(any('/sync' in w[1] or '/send' in w[1] or '/bind' in w[1] for w in self.writes))
        self.assertEqual(self.errors,[])

    def test_write_imports_selected_new_occurrence_preserving_crm_and_threads(self):
        old,new=self.jobs; key=old['results'][0]['key']
        new['results'][0].update(address='TESTONLY new address',emails=['new@example.test'],telegram=['https://t.me/testonly_new'])
        lead=self.repo.import_selected(old,[key])[0]
        self.repo.update(lead,1,dict(status='client',priority=3,notes='TESTONLY note',draft='TESTONLY draft'))
        self.api.threads.bind(lead,'telegram','TESTONLY-account','peer1','https://t.me/testonly',True)
        before=self.api.detail(lead); audit=self.repo.audit(lead)
        p=self.page;p.goto(self.url+'#/mailings');p.locator('[data-point-key]').first.wait_for()
        self.assertEqual(self.writes,[])
        row=p.locator('[data-point-key="'+key+'"]')
        row.get_by_role('button',name='Написать',exact=True).click();p.locator('[data-field="draft"]').wait_for()
        self.assertEqual(p.locator('.lw-dialog-heading h2').inner_text(),new['results'][0]['name'])
        self.assertIn('new@example.test',p.locator('.lw-inspector').inner_text())
        self.assertIn('TESTONLY new address',p.locator('.lw-inspector').inner_text())
        self.assertIn('08.11.2026',p.locator('.lw-inspector').inner_text())
        self.assertEqual(p.locator('.lw-inspector details summary').inner_text(),'История поиска · 2')
        after=self.api.detail(lead)
        for field in ('status','priority','notes','draft','revision','created_at','updated_at','threads'):
            self.assertEqual(after[field],before[field],field)
        self.assertEqual(after['facts'],new['results'][0])
        self.assertEqual(len(self.repo.audit(lead)),len(audit)+1)
        p.keyboard.press('Escape');row.get_by_role('button',name='Написать',exact=True).click();p.locator('[data-field="draft"]').wait_for()
        self.assertEqual(self.api.detail(lead),after)
        self.assertEqual(len(self.repo.audit(lead)),len(audit)+1)
        self.assertEqual(len(self.writes),1)
        self.assertEqual(self.errors,[])

    def test_write_older_date_filtered_occurrence_shows_selected_saved_facts(self):
        old,new=self.jobs;key=old['results'][0]['key']
        old['results'][0].update(name='TESTONLY selected old',emails=['old@example.test'])
        new['results'][0].update(emails=['new@example.test'])
        lead=self.repo.import_selected(new,[key])[0]
        p=self.page;p.goto(self.url+'#/mailings');p.locator('[data-point-key]').first.wait_for()
        p.locator('[name="date_to"]').fill('2026-11-02');p.wait_for_timeout(350)
        self.assertEqual(self.writes,[])
        p.locator('[data-point-key="'+key+'"]').get_by_role('button',name='Написать',exact=True).click();p.locator('[data-field="draft"]').wait_for()
        for reload in (False,True):
            if reload:
                p.reload();p.locator('[data-field="draft"]').wait_for()
            self.assertEqual(p.locator('.lw-dialog-heading h2').inner_text(),'TESTONLY selected old')
            text=p.locator('.lw-inspector > .lw-facts').inner_text()
            self.assertIn('old@example.test',text);self.assertNotIn('new@example.test',text)
            self.assertIn('01.11.2026',text)
            self.assertEqual(p.locator('.lw-inspector details summary').inner_text(),'История поиска · 2')
        self.assertEqual(self.repo.get(lead)['facts'],new['results'][0])
        self.assertEqual(len(self.writes),1);self.assertEqual(self.errors,[])

    def test_explicit_write_imports_legacy_job_without_kind(self):
        self.jobs=self.jobs[:1];self.jobs[0].pop('kind')
        p=self.page;p.goto(self.url+'#/mailings');p.locator('[data-point-key]').first.wait_for()
        self.assertEqual(self.repo.list(),[]);self.assertEqual(self.writes,[])
        p.locator('[data-point-key]').first.get_by_role('button',name='Написать',exact=True).click()
        p.locator('[data-field="draft"]').wait_for(timeout=3000)
        self.assertEqual(len(self.repo.list()),1)
        self.assertEqual(self.repo.list()[0]['provider'],'yandex')
        self.assertEqual(len(self.writes),1);self.assertEqual(self.errors,[])

    def test_history_facts_niches_business_filters_and_sort(self):
        ids=self.repo.import_selected(self.jobs[0],[self.jobs[0]['results'][1]['key']])
        self.repo.update(ids[0],1,{'status':'client','priority':3})
        p=self.page; p.goto(self.url+'#/mailings');p.locator('[data-point-key]').first.wait_for()
        self.assertEqual(p.locator('.lw-table-head').inner_text().splitlines(),['Компания / ниша','Рейтинг / отзывы','Филиалы','Контакты','Работа с компанией','Действие'])
        self.assertEqual(p.locator('.lw-row .lw-rating').count(),2)
        self.assertEqual(p.locator('.lw-niches [data-niche]').count(),1)
        p.locator('.lw-niches [data-niche]').click();p.wait_for_timeout(350)
        self.assertEqual(p.locator('[data-point-key]').count(),2)
        p.locator('summary').filter(has_text='Работа с компаниями').click()
        p.locator('[name="status"]').select_option('client');p.wait_for_timeout(350)
        self.assertEqual(p.locator('[data-point-key]').count(),1)
        self.assertEqual(p.locator('[data-point-key]').get_attribute('data-point-key'),self.jobs[0]['results'][1]['key'])
        p.locator('[name="status"]').select_option('');p.locator('[name="sort_by"]').select_option('priority');p.wait_for_timeout(350)
        self.assertEqual(p.locator('[data-point-key]').first.get_attribute('data-point-key'),self.jobs[0]['results'][1]['key'])
        self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])

    def test_first_visit_seeds_history_then_resets_independently(self):
        p=self.page;p.add_init_script('localStorage.setItem("repustar.simple.history-filters.v1",JSON.stringify({rating_enabled:true,rating_max:2,sort_by:"name",sort_dir:"asc"}));localStorage.setItem("repustar.simple.provider","yandex")')
        p.goto(self.url+'#/mailings');p.locator('[name="rating_max"]').wait_for()
        self.assertEqual(p.locator('[name="rating_max"]').input_value(),'2')
        self.assertEqual(p.locator('[name="source"]').input_value(),'yandex')
        p.get_by_role('button',name='Сбросить фильтры',exact=True).click();p.locator('[data-point-key]').first.wait_for()
        self.assertEqual(p.evaluate('()=>JSON.parse(localStorage.getItem("repustar.simple.history-filters.v1")).rating_max'),2)
        p.reload();p.locator('[data-point-key]').first.wait_for()
        self.assertFalse(p.locator('[name="rating_enabled"]').is_checked())
        self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])

    def test_first_visit_uses_active_source_not_legacy_queue_source(self):
        google=json.loads(json.dumps(self.jobs[0]));google['id']='c'*32;google['kind']='google_maps'
        for n,row in enumerate(google['results']):
            row.update(key='google:TESTONLY-'+str(n),source='google',org_id=None)
        self.jobs.append(google)
        p=self.page
        p.add_init_script('''if(!localStorage.getItem('TESTONLY-seeded')){
            localStorage.setItem('repustar.leads.view.v1',JSON.stringify({filters:{source:'yandex'}}));
            localStorage.setItem('repustar.simple.provider','google');
            localStorage.setItem('TESTONLY-seeded','1');
        }''')
        p.goto(self.url+'#/mailings');p.locator('.lw-row[data-point-key]').first.wait_for()
        self.assertEqual(p.locator('[name="source"]').input_value(),'google')
        self.assertEqual(p.locator('.lw-row[data-point-key]').evaluate_all('(nodes)=>nodes.map(n=>n.dataset.pointKey)'),[r['key'] for r in google['results']])
        p.locator('[name="source"]').select_option('');p.wait_for_timeout(350)
        self.assertEqual(p.locator('.lw-row[data-point-key]').count(),4)
        p.evaluate("localStorage.setItem('repustar.simple.provider','yandex')")
        p.reload();p.locator('.lw-row[data-point-key]').first.wait_for()
        self.assertEqual(p.locator('[name="source"]').input_value(),'','An explicit All sources selection must survive provider changes')
        self.assertEqual(p.locator('.lw-row[data-point-key]').count(),4)
        self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])

    def test_opening_existing_thread_never_schedules_provider_read(self):
        ids=self.repo.import_selected(self.jobs[1],[self.jobs[1]['results'][0]['key']])
        self.api.threads.bind(ids[0],'telegram','TESTONLY-account','peer1','https://t.me/testonly',True)
        calls=[]; self.api.sync_thread=lambda binding:calls.append(binding)
        p=self.page;p.clock.install();p.goto(self.url+'#/mailings');p.locator('[data-point-key]').first.wait_for()
        p.locator('[data-point-key]').first.get_by_role('button',name='Написать',exact=True).click();p.locator('[data-field="draft"]').wait_for()
        p.clock.fast_forward(90000);p.wait_for_timeout(100)
        self.assertEqual(calls,[],'Opening a local draft must not trigger automatic provider reads')
        self.assertEqual(self.writes,[])
        p.locator('[data-field="status"]').select_option('client');p.get_by_role('button',name='Сохранить карточку',exact=True).click();p.get_by_text('Сохранено локально',exact=True).wait_for()
        p.keyboard.press('Escape')
        self.assertIn('Клиент',p.locator('[data-point-key]').first.locator('.lw-row-business').inner_text())

    def test_date_before_dedup_unknown_branches_literal_niches_and_contact_modes(self):
        old=self.jobs[0]['results'][0];new=self.jobs[1]['results'][0]
        old.update(name='TESTONLY old point',category='Мебель',rating=4.5,branch_scope='city',branches_min=3,branches_exact=False,vk=['https://vk.com/testonly'],telegram=[])
        new.update(name='TESTONLY <img src=x onerror=alert(1)>',category='Ремонт',rating=None,branch_scope='city',branches_min=1,branches_exact=False,vk=[],telegram=['javascript:alert(1)'])
        p=self.page;p.goto(self.url+'#/mailings');p.locator('[data-point-key]').first.wait_for()
        cases=[{'date_to':'2026-11-02'},{'branches_enabled':True,'branches_min':1,'branches_max':4},{'niches':['Мебель']},{'queries':['Мебель']},{'rating_enabled':True,'rating_min':0,'rating_max':5},{'vk_required':True,'date_to':'2026-11-02'},{'vk_required':True,'telegram_required':True,'message_match':'all'},{'city':'Казань'},{'sort_by':'contacts','sort_dir':'asc'}]
        for filters in cases:
            p.evaluate('(filters)=>localStorage.setItem("repustar.mailings.history-view.v1",JSON.stringify({filters}))',filters);p.reload();p.locator('.lw-count').wait_for();p.wait_for_timeout(250)
            expected=p.evaluate('({jobs,filters})=>SimpleParser.sortHistory(SimpleParser.historyCompanies(jobs,filters).filter(e=>SimpleParser.historyMatches(e,filters)),filters).map(e=>[e.jobId,e.row.key])',{'jobs':self.jobs,'filters':filters})
            actual=p.locator('[data-point-key]').evaluate_all('(nodes)=>nodes.map(n=>[n.dataset.jobId,n.dataset.pointKey])')
            self.assertEqual(actual,expected,filters)
            self.assertEqual(p.locator('.lw-row img, .lw-row a[href^="javascript:"]').count(),0)
        self.assertEqual(self.writes,[]);self.assertEqual(self.repo.list(),[]);self.assertEqual(self.errors,[])

    def test_all_sources_and_history_sort_directions_match_canonical_points(self):
        for source,kind,ident in [('google','google_maps','c'),('2gis','dgis','d')]:
            saved=json.loads(json.dumps(self.jobs[0]));saved.update(id=ident*32,kind=kind)
            for n,row in enumerate(saved['results']):
                row.update(key=source+':TESTONLY-'+str(n),source=source,org_id=None,
                           name='TESTONLY '+source+' '+str(n),rating=3+n,reviews=10+n,
                           branch_scope='city',branches_min=n+1,branches_exact=True)
            self.jobs.append(saved)
        p=self.page;p.goto(self.url+'#/mailings');p.locator('.lw-row[data-point-key]').first.wait_for()
        for source in ('yandex','google','2gis',''):
            p.locator('[name="source"]').select_option(source)
            for sort in ('date','name','branches','rating','contacts'):
                p.locator('[name="sort_by"]').select_option(sort)
                for direction in ('asc','desc'):
                    p.locator('[name="sort_dir"]').select_option(direction)
                    filters={'source':source,'sort_by':sort,'sort_dir':direction}
                    expected=p.evaluate('''({jobs,filters})=>{
                        const kind={yandex:'maps',google:'google_maps','2gis':'dgis'}[filters.source];
                        const scoped=kind?jobs.filter(j=>(j.kind||'maps')===kind):jobs;
                        return SimpleParser.sortHistory(SimpleParser.historyCompanies(scoped,filters).filter(e=>SimpleParser.historyMatches(e,filters)),filters).map(e=>[e.jobId,e.row.key]);
                    }''',{'jobs':self.jobs,'filters':filters})
                    p.wait_for_function('''expected=>JSON.stringify([...document.querySelectorAll('.lw-row[data-point-key]')].map(n=>[n.dataset.jobId,n.dataset.pointKey]))===JSON.stringify(expected)''',arg=expected)
                    self.assertEqual(p.locator('.lw-row[data-point-key]').evaluate_all('(nodes)=>nodes.map(n=>[n.dataset.jobId,n.dataset.pointKey])'),expected,filters)
        self.assertEqual(self.repo.list(),[]);self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])

    def test_niche_catalog_starts_compact_expands_and_keeps_selected_tail(self):
        for job in self.jobs:
            for row in job['results']:
                row['categories']=['TESTONLY category '+str(n) for n in range(15)]
        p=self.page;p.goto(self.url+'#/mailings');p.locator('.lw-row[data-point-key]').first.wait_for()
        self.assertEqual(p.locator('.lw-niches [data-niche]').count(),8)
        toggle=p.locator('[data-action=toggle-niches]')
        self.assertEqual(toggle.get_attribute('aria-expanded'),'false')
        total=p.evaluate('jobs=>SimpleParser.historyNicheCounts(SimpleParser.historyCompanies(jobs,{}),{}).length',self.jobs)
        toggle.click()
        self.assertEqual(p.locator('.lw-niches [data-niche]').count(),total)
        self.assertEqual(toggle.get_attribute('aria-expanded'),'true')
        tail=p.locator('.lw-niches [data-niche]').last.get_attribute('data-niche')
        p.locator('.lw-niches [data-niche]').last.click()
        toggle.click()
        self.assertEqual(toggle.get_attribute('aria-expanded'),'false')
        self.assertEqual(p.locator('.lw-niches [data-niche]').count(),9)
        self.assertEqual(p.locator('.lw-niches [aria-pressed=true]').get_attribute('data-niche'),tail)
        self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])

    def test_migrated_selection_stays_closed_after_explicit_back(self):
        ids=self.repo.import_selected(self.jobs[1],[self.jobs[1]['results'][0]['key']])
        p=self.page;p.add_init_script('localStorage.setItem("repustar.leads.view.v1",JSON.stringify({selected:'+json.dumps(ids[0])+',filters:{}}))')
        p.goto(self.url+'#/mailings');p.locator('[data-field="draft"]').wait_for();p.keyboard.press('Escape');p.reload();p.locator('[data-point-key]').first.wait_for(state='attached');p.wait_for_timeout(250)
        self.assertFalse(p.locator('#leads-workspace').evaluate('(node)=>node.classList.contains("lw-focused")'))

if __name__=='__main__': unittest.main()
