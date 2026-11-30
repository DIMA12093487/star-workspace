"""Independent actual-shell acceptance: mailings must equal parser saved-point history.
Only synthetic fixtures and a temporary real DB; no production or provider access.
"""
import unittest
from unittest.mock import patch
import server
import test_workspace_unified_shell as fixtures

class MailingsReadonlyParity(unittest.TestCase):
    setUp=fixtures.UnifiedWorkspaceShell.setUp
    stop=fixtures.UnifiedWorkspaceShell.stop
    stop_browser=fixtures.UnifiedWorkspaceShell.stop_browser
    context=fixtures.UnifiedWorkspaceShell.context

    def prepare(self):
        # Do not accidentally test historical staged assets instead of production files.
        overrides={'/':('simple-parser.html','text/html; charset=utf-8')}
        overrides.update({'/'+n:(n,'text/javascript' if n.endswith('.js') else 'text/css') for n in ('simple-parser.js','account-workspace.js','account-workspace.css')})
        p=patch.dict(server.STATIC_ROUTES,overrides);p.start();self.addCleanup(p.stop)
        self.saved_jobs=[]
        for i,(source,kind) in enumerate((('yandex','maps'),('google','google_maps'),('2gis','dgis'))):
            points=[]
            for n in range(3):
                key=(('org:' if source=='yandex' else source+':')+str(9000+i*10+n))
                points.append(dict(key=key,source=source,org_id=str(9000+i*10+n) if source=='yandex' else None,name='TESTONLY '+source+' '+str(n),address='Москва, Тестовая '+str(n+1),city='Москва',category='Мебель; Кухни' if n<2 else 'Офис компании',rating=[3.7,4.9,None][n],reviews=[12,80,None][n],branch_scope='city',branches_min=n+1,branches_exact=n==1,site_present=[False,True,None][n],site='https://example.test' if n==1 else '',phones=['+79991234567'] if n<2 else [],emails=['fixture@example.test'] if n==0 else [],telegram=['https://t.me/testonly'] if n==0 else [],whatsapp=['https://wa.me/79991234567'] if n==1 else [],vk=['https://vk.com/testonly'] if n==0 else []))
            job=self.store.create({'kind':kind,'settings':{'city':'Москва','query':'Не использовать как категорию'}})
            job=self.store.update(job['id'],{'status':'completed','created_at':'2026-11-08T10:00:00Z','results':points})
            self.saved_jobs.append(job)
        # A newer same-point snapshot must not hide an older occurrence inside date range.
        latest=self.store.create({'kind':'google_maps','settings':{'city':'Москва'}})
        self.store.update(latest['id'],{'status':'completed','created_at':'2026-11-10T10:00:00Z','results':[{**self.saved_jobs[1]['results'][0],'name':'TESTONLY changed later','rating':4.8,'emails':[]}]})
        self.before=self.store.jobs()

    def expected(self,p,filters,source):
        return p.evaluate('''async ({filters,source})=>{const jobs=await (await fetch('/api/jobs')).json();const kinds={yandex:'maps',google:'google_maps','2gis':'dgis'};const a=source?jobs.filter(j=>(j.kind||'maps')===kinds[source]):jobs;return SimpleParser.sortHistory(SimpleParser.historyCompanies(a,filters).filter(e=>SimpleParser.historyMatches(e,filters)),filters).map(e=>e.row.key);}''',{'filters':filters,'source':source})

    def shown(self,p):
        return p.locator('.lw-row[data-point-key]').evaluate_all('(a)=>a.map(e=>e.dataset.pointKey)')

    def assert_parity(self,p,filters,source):
        expected=self.expected(p,filters,source)
        p.wait_for_function('(keys)=>JSON.stringify([...document.querySelectorAll(".lw-row[data-point-key]")].map(e=>e.dataset.pointKey))===JSON.stringify(keys)',arg=expected,timeout=4000)
        self.assertEqual(self.shown(p),expected)
        return expected

    def test_unimported_points_source_scoped_exact_ids_and_order_no_writes(self):
        self.prepare();ctx=self.context();p=ctx.new_page();writes=[];errors=[]
        p.on('request',lambda r:writes.append(r.url) if r.method not in ('GET','HEAD') else None)
        p.on('pageerror',lambda e:errors.append(str(e)))
        try:
            p.goto(self.base+'/#/mailings');p.locator('.lw-filters').wait_for()
            for source in ('google','2gis','yandex',''):
                p.locator('[name=source]').select_option(source)
                keys=self.assert_parity(p,{},source)
                self.assertGreaterEqual(len(keys),3)
            self.assertEqual(writes,[]);self.assertEqual(errors,[])
            self.assertEqual(self.store.jobs(),self.before)
            self.assertEqual(len(self.http.lead_workspace_api.repository.list()),1)
        finally:ctx.close()

if __name__=='__main__':unittest.main()
