"""Full guarded panel + staged shared shell; no production data or providers."""
import json
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import patch
import server
from account_registry import AccountRegistry
from test_account_multi_http import FakeService

ROOT=Path(__file__).resolve().parent

class UnifiedWorkspaceShell(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=server.Store(self.temp.name);self.addCleanup(self.store.close)
        self.manager=server.Manager(self.store);self.addCleanup(self.manager.close)
        self.http=server.make_server(self.manager,port=0)
        self.http._accounts=AccountRegistry(Path(self.temp.name)/'accounts',factory=lambda *a:FakeService(),include_legacy=True)
        self.http._google_auth=types.SimpleNamespace(status=lambda:dict(phase='disconnected',connected=False),close=lambda:None)
        staged=ROOT/'.staging/workspace-unification/web'
        replacements={}
        for name,mime in [('simple-parser.html','text/html; charset=utf-8'),('simple-parser.js','text/javascript'),('account-workspace.js','text/javascript'),('account-workspace.css','text/css')]:
            if (staged/name).exists():replacements['/' if name.endswith('.html') else '/'+name]=('../.staging/workspace-unification/web/'+name,mime)
        self.routes=patch.dict(server.STATIC_ROUTES,replacements);self.routes.start();self.addCleanup(self.routes.stop)
        self.thread=threading.Thread(target=self.http.serve_forever);self.thread.start()
        self.addCleanup(self.stop)
        self.base='http://127.0.0.1:'+str(self.http.server_port)
        self.job=self.store.create({'kind':'google_maps','settings':{'city':'Москва','limit':1}})
        self.row=dict(key='google:42',source='google',name='TESTONLY Company',city='Москва',address='Москва, Тестовая 1',categories=['Мебель'],emails=['hello@example.test'],telegram=['https://t.me/testonly'],whatsapp=[],phones=[],rating=4.2,reviews=12)
        self.job=self.store.update(self.job['id'],{'status':'completed','results':[self.row]})
        self.lead=self.http.lead_workspace_api.repository.import_selected(self.job,[self.row['key']])[0]
        from playwright.sync_api import sync_playwright
        self.pw=sync_playwright().start();self.browser=self.pw.chromium.launch(channel='chrome',headless=True)
        self.addCleanup(self.stop_browser)
    def stop(self):
        self.http.shutdown();self.http.server_close();self.thread.join(3)
    def stop_browser(self):
        self.browser.close();self.pw.stop()
    def context(self,width=1440):
        ctx=self.browser.new_context(viewport={'width':width,'height':960})
        ctx.route('**/*',lambda r:r.continue_() if r.request.url.startswith(self.base+'/') else r.abort())
        return ctx

    def test_legacy_route_mounts_actual_workspace_with_shared_shell_and_persistence(self):
        ctx=self.context();page=ctx.new_page();errors=[];writes=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.on('request',lambda r:writes.append(r.url) if r.method not in ('GET','HEAD') else None)
        try:
            page.goto(self.base+'/#/mailings?job='+self.job['id'])
            page.locator('#leads-workspace .lw-row').wait_for(timeout=4000)
            self.assertEqual(page.locator('#workspace-sidebar').count(),1)
            self.assertEqual(page.locator('#mailings-prepare').count(),0)
            self.assertEqual(writes,[])
            page.locator('.lw-row').first.click()
            page.locator('[data-field=notes]').fill('TESTONLY integrated save')
            page.get_by_role('button',name='Сохранить карточку',exact=True).click()
            page.get_by_text('Сохранено локально',exact=True).wait_for(timeout=4000)
            self.assertEqual(self.http.lead_workspace_api.repository.get(self.lead)['notes'],'TESTONLY integrated save')
            self.assertEqual(self.store.get(self.job['id']),self.job)
            page.reload();page.locator('#leads-workspace').wait_for()
            self.assertEqual(errors,[])
        finally:ctx.close()

    def test_limited_maps_source_is_not_a_green_connection_claim(self):
        self.manager.google_maps_auth._state.update(phase='connected',connected=True,health='verified',checked_at=1000,source_access='limited',source_notice='TESTONLY restriction')
        ctx=self.context();ctx.add_init_script("localStorage.setItem('repustar.simple.provider','google')")
        page=ctx.new_page()
        try:
            page.goto(self.base+'/')
            page.locator('#google-maps-header-state[data-phase=limited]').wait_for(timeout=4000)
            self.assertIn('ограничена',page.locator('#google-maps-header-state').inner_text())
            self.assertIn('Google ограничивает выдачу',page.locator('#google-maps-auth-status').inner_text())
        finally:ctx.close()

    def test_direct_leads_route_responsive_and_account_navigation_survives(self):
        for width in (1440,390,320):
            ctx=self.context(width);page=ctx.new_page();errors=[]
            page.on('pageerror',lambda e:errors.append(str(e)))
            try:
                page.goto(self.base+'/#/leads')
                page.locator('#leads-workspace .lw-row').wait_for(timeout=4000)
                self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),width)
                page.locator('.lw-row').first.click()
                if width < 701:
                    page.get_by_role('button',name='О компании',exact=True).click()
                page.locator('[data-field=notes]').wait_for(timeout=4000)
                self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),width)
                if width==1440:
                    out=ROOT/'scratch/workspace-unified-1440.png';out.parent.mkdir(exist_ok=True);page.screenshot(path=str(out),full_page=True)
                page.goto(self.base+'/#/connections?provider=email')
                page.locator('#account-connections').wait_for(timeout=4000)
                self.assertEqual(page.locator('#workspace-sidebar').count(),1)
                self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),width)
                self.assertEqual(errors,[])
            finally:ctx.close()

if __name__=='__main__':unittest.main()
