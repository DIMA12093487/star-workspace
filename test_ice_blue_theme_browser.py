"""Ice-blue theme: isolated real-shell fixtures; fresh headless Chrome, no production mutations."""
import json
import unittest
from pathlib import Path
import test_mailings_cleanup_browser as harness

ROOT = Path(__file__).resolve().parent
STAGE = ROOT / '.staging/ice-blue-theme/web/leads-workspace.css'
EVIDENCE = ROOT / '.staging/ice-blue-theme/evidence'

class IceBlueTheme(unittest.TestCase):
    stop_server = harness.MailingsCleanup.stop_server
    open = harness.MailingsCleanup.open

    def setUp(self):
        harness.STAGE = ROOT / 'web'
        harness.MailingsCleanup.setUp(self)
        self.baseline=False
        self.p.route('**/leads-workspace.css', lambda r:r.fulfill(body=STAGE.read_bytes().split(b'/* Star WorkSpace')[0] if self.baseline else STAGE.read_bytes(),content_type='text/css'))
        self.p.route('**/api/**', self.readonly)
        # The production router now uses clean document URLs; the fixture
        # server only resolves '/' itself. Keep reloads on the same real shell.
        self.p.route('**/*', lambda r:r.fulfill(body=(ROOT/'web/simple-parser.html').read_bytes(),content_type='text/html') if r.request.resource_type=='document' and r.request.url.startswith(self.url) else r.fallback())
        EVIDENCE.mkdir(parents=True,exist_ok=True)

    def readonly(self,r):
        if r.request.method not in ('GET','HEAD'):
            self.writes.append((r.request.method,r.request.url));r.abort()
        elif '/api/account-connections/' in r.request.url and r.request.url.endswith('/accounts'):
            provider=r.request.url.split('/')[-2]
            r.fulfill(json={'accounts':[{'id':provider+'-fixture','provider':provider,'label':'TESTONLY '+provider,'username':'fixture_identity','phase':'disconnected','connected':False,'outbound_allowed':False}]})
        else:r.fallback()

    def style(self,selector,pseudo=None):
        return self.p.locator(selector).first.evaluate('''(e,p)=>{let s=getComputedStyle(e,p);return Object.fromEntries(['color','backgroundColor','backgroundImage','borderColor','colorScheme','animationName','animationDuration','pointerEvents','zIndex','transform','opacity'].map(k=>[k,s[k]]))}''',pseudo)

    def test_01_unified_dark_blue_palette_every_provider_and_shell(self):
        p=self.p;report=[]
        for route,surface in [('', '#settings'),('#/mailings','.lw-filters'),('#/connections','.aw-card')]:
            p.goto(self.url+route);p.locator(surface).first.wait_for()
            for provider in ('yandex','google','2gis','avito','telegram'):
                p.evaluate('(v)=>document.body.dataset.provider=v',provider)
                p.wait_for_timeout(250)
                body=self.style('body');panel=self.style(surface);nav=self.style('#workspace-sidebar')
                self.assertEqual(body['colorScheme'],'dark',(route,provider,body))
                self.assertEqual(body['color'],'rgb(230, 239, 255)')
                self.assertEqual(panel['backgroundColor'],'rgba(18, 32, 51, 0.88)',(route,provider,panel))
                self.assertEqual(nav['backgroundColor'],'rgba(13, 26, 44, 0.94)')
                button=p.locator('.primary,.aw-primary').first
                if button.count():
                    st=button.evaluate('e=>({bg:getComputedStyle(e).backgroundColor,color:getComputedStyle(e).color})')
                    self.assertEqual(st,{'bg':'rgb(36, 105, 184)','color':'rgb(255, 255, 255)'})
                report.append(dict(route=route,provider=provider,body=body,panel=panel,nav=nav))
        (EVIDENCE/'palette.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])

    def test_02_selection_focus_and_semantics(self):
        p=self.p;p.goto(self.url);p.locator('#settings').wait_for()
        for provider in ('yandex','google','2gis','avito','telegram'):
            p.evaluate('(v)=>document.body.dataset.provider=v',provider)
            p.evaluate('''()=>{let b=document.createElement('button');b.className='selected-niche';b.id='ice-probe-chip';b.setAttribute('aria-pressed','true');b.textContent='TESTONLY selected';document.querySelector('#settings').append(b)}''')
            p.wait_for_timeout(230)
            self.assertEqual(self.style('#ice-probe-chip')['color'],'rgb(150, 202, 255)')
            p.locator('#ice-probe-chip').evaluate('e=>e.remove()')
            p.locator('#query').focus();p.wait_for_timeout(230)
            self.assertEqual(p.locator('#query').evaluate('e=>getComputedStyle(e).outlineColor'),'rgb(120, 183, 255)')
            p.locator('#sources-toggle').click()
            self.assertEqual(self.style('#provider-'+provider)['color'],'rgb(230, 239, 255)' if provider!='yandex' else 'rgb(150, 202, 255)')
            p.keyboard.press('Escape')
        self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])

    def test_03_motion_print_and_unchanged_geometry(self):
        p=self.p;geometry=[]
        routes=[('', ['#settings','.search-query','.search-rules','.search-contacts']),('#/mailings',['.lw-list-panel','.lw-filters','.mw-filter-city','.mw-conditions-column','.mw-contact-column','.mw-filter-origin','.mw-list-sorting','.mw-compose']),('#/connections',['.aw-card','.aw-heading'])]
        for route,selectors in routes:
            for width in (1440,390,320):
                p.set_viewport_size({'width':width,'height':1100})
                measures=[]
                for baseline in (True,False):
                    self.baseline=baseline
                    p.goto('about:blank');p.goto(self.url+route);p.locator(selectors[0]).first.wait_for();p.evaluate('document.fonts.ready');p.wait_for_timeout(650)
                    measures.append({s:p.locator(s).first.bounding_box() for s in selectors})
                    self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),(route,width))
                for selector in selectors:
                    for dimension in ('x','y','width','height'):
                        self.assertAlmostEqual(measures[0][selector][dimension],measures[1][selector][dimension],delta=1,msg=(route,width,selector,dimension,measures))
                if route=='#/mailings' and width==1440:self.assertEqual(measures[1]['.lw-list-panel']['width'],440)
                for pseudo,name in [('::before','ice-aurora-drift'),('::after','ice-aurora-tide')]:
                    st=self.style('body',pseudo);self.assertEqual(st['animationName'],name);self.assertEqual(st['pointerEvents'],'none');self.assertEqual(st['zIndex'],'-1')
                self.assertEqual(p.locator(selectors[0]).first.evaluate('e=>{let out=[];for(let n=e;n;n=n.parentElement){let s=getComputedStyle(n);if(s.animationName!=="none"||s.transform!=="none"||s.opacity!=="1")out.push([n.className,s.animationName,s.transform,s.opacity])}return out}'),[])
                p.screenshot(path=str(EVIDENCE/f'{route[2:] or "search"}-{width}.png'),full_page=True)
                geometry.append(dict(route=route,width=width,baseline=measures[0],staged=measures[1]))
        p.emulate_media(reduced_motion='reduce')
        for pseudo in ('::before','::after'):self.assertEqual(self.style('body',pseudo)['animationName'],'none')
        p.emulate_media(media='print')
        for pseudo in ('::before','::after'):self.assertEqual(p.locator('body').evaluate('(e,p)=>getComputedStyle(e,p).display',pseudo),'none')
        (EVIDENCE/'geometry.json').write_text(json.dumps(geometry,indent=2),encoding='utf-8')
        self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])

    def test_04_contrast_details_and_account_channels(self):
        p=self.p;report=[]
        def contrast(selector):
            value=p.locator(selector).first.evaluate('''e=>{const rgb=s=>s.match(/[\\d.]+/g).map(Number);let fg=rgb(getComputedStyle(e).color),bg=[9,19,34];let chain=[];for(let n=e;n;n=n.parentElement)chain.unshift(n);for(let n of chain){let c=rgb(getComputedStyle(n).backgroundColor),a=c[3]??1;bg=bg.map((v,i)=>v*(1-a)+c[i]*a)}const lum=c=>c.slice(0,3).map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((s,v,i)=>s+v*[.2126,.7152,.0722][i],0);return {fg,bg,ratio:(Math.max(lum(fg),lum(bg))+.05)/(Math.min(lum(fg),lum(bg))+.05),color:getComputedStyle(e).color,surface:getComputedStyle(e).backgroundColor}}''')
            self.assertGreaterEqual(value['ratio'],4.5,(selector,value));report.append(dict(selector=selector,**value))
        p.goto(self.url);p.locator('#settings').wait_for();p.wait_for_timeout(350)
        for selector in ('#query','#settings label','.primary','#workspace-sidebar summary','.sidebar-heading small','.counter strong'):contrast(selector)
        p.locator('.primary').first.hover();p.wait_for_timeout(250);contrast('.primary')
        p.goto(self.url+'#/mailings');p.locator('.lw-row').first.wait_for()
        p.locator('.mw-select').first.check();p.wait_for_timeout(250)
        self.assertEqual(self.style('.lw-row:has(.mw-select:checked)')['backgroundColor'],'rgb(26, 56, 89)')
        for selector in ('.lw-row strong','.lw-row small','.lw-filters label','.mw-compose label','.mw-open'):contrast(selector)
        p.locator('.lw-row[data-point-key="org:1"] .mw-open').click();p.locator('[data-field="draft"]').wait_for()
        for selector in ('.lw-conversation','.lw-inspector','[data-field="draft"]'):contrast(selector)
        p.screenshot(path=str(EVIDENCE/'detail-1440.png'),full_page=True)
        p.set_viewport_size({'width':320,'height':1000});p.screenshot(path=str(EVIDENCE/'detail-320.png'),full_page=True)
        for provider in ('telegram','whatsapp','email'):
            p.set_viewport_size({'width':1440,'height':1100});p.goto(self.url+'#/connections?provider='+provider);p.locator('.aw-card').first.wait_for();p.wait_for_timeout(350)
            for selector in ('.aw-card','.aw-details h2','.aw-details p','.aw-phase'):contrast(selector)
            p.screenshot(path=str(EVIDENCE/f'account-{provider}-1440.png'),full_page=True)
            if provider=='email':
                p.locator('.aw-manual-choice').click();p.locator('.aw-manual-form').wait_for();contrast('.aw-manual-form input');p.screenshot(path=str(EVIDENCE/'account-email-manual-1440.png'),full_page=True)
            p.set_viewport_size({'width':320,'height':1100});self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
            p.screenshot(path=str(EVIDENCE/f'account-{provider}-320.png'),full_page=True)
        (EVIDENCE/'contrast.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])

    def test_05_production_get_only_staged_interceptor(self):
        context=self.browser.new_context(viewport={'width':1440,'height':1000})
        self.addCleanup(context.close);p=context.new_page();blocked=[];errors=[];requests=[]
        p.on('pageerror',lambda e:errors.append(str(e)))
        def guard(r):
            request=r.request
            requests.append([request.method,request.url])
            if request.method not in ('GET','HEAD') or not request.url.startswith('http://127.0.0.1:8766/'):
                blocked.append([request.method,request.url]);return r.abort()
            if request.url.split('?')[0].endswith('/leads-workspace.css'):
                return r.fulfill(body=STAGE.read_bytes(),content_type='text/css')
            r.continue_()
        p.route('**/*',guard)
        for route,target in [('', '#settings'),('#/mailings','.lw-filters'),('#/connections','#account-connections')]:
            for width in (1440,390,320):
                p.set_viewport_size({'width':width,'height':1000});p.goto('about:blank');p.goto('http://127.0.0.1:8766/'+route)
                p.locator(target).first.wait_for();p.evaluate('document.fonts.ready');p.wait_for_timeout(350)
                if route=='#/mailings':
                    p.wait_for_function('()=>!document.querySelector(".lw-count")?.textContent.includes("Загрузка")',timeout=20000)
                self.assertEqual(p.locator('body').evaluate('e=>getComputedStyle(e).colorScheme'),'dark')
                self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),(route,width))
                p.screenshot(path=str(EVIDENCE/f'production-{route[2:] or "search"}-{width}.png'),full_page=True)
        (EVIDENCE/'production-get-only.json').write_text(json.dumps(dict(requests=requests,blocked=blocked,errors=errors),indent=2),encoding='utf-8')
        self.assertEqual(blocked,[]);self.assertEqual(errors,[])

    def test_06_real_provider_tabs_dialog_disabled_export_and_motion(self):
        p=self.p;p.goto(self.url);p.locator('#settings').wait_for()
        for provider in ('google','2gis','avito','telegram','yandex'):
            p.locator('#sources-toggle').click();p.locator('#provider-'+provider).click();p.wait_for_timeout(350)
            self.assertEqual(p.locator('body').get_attribute('data-provider'),provider)
            self.assertEqual(self.style('#workspace-sidebar')['backgroundColor'],'rgba(13, 26, 44, 0.94)')
            self.assertEqual(self.style('#history-export-download')['color'],'rgb(255, 255, 255)')
            self.assertEqual(self.style('#history-export-download')['backgroundImage'],'none')
            self.assertEqual(p.locator('.source-logo:visible').evaluate_all('es=>es.filter(e=>!e.complete||!e.naturalWidth).map(e=>e.src)'),[])
            p.screenshot(path=str(EVIDENCE/f'provider-{provider}-1440.png'),full_page=True)
        p.locator('#details').evaluate('e=>e.showModal()')
        self.assertEqual(self.style('#details')['backgroundColor'],'rgb(18, 32, 51)')
        self.assertEqual(self.style('#details')['color'],'rgb(230, 239, 255)')
        p.screenshot(path=str(EVIDENCE/'dialog-1440.png'),full_page=True)
        p.locator('#details').evaluate('e=>e.close()')
        first=self.style('body','::before')['transform'];p.wait_for_timeout(650);last=self.style('body','::before')['transform'];self.assertNotEqual(first,last)
        p.emulate_media(reduced_motion='reduce');self.assertEqual(self.style('body','::before')['transform'],'none')
        self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])

    def test_07_existing_compact_four_row_layout_regression(self):
        import test_mailings_history_layout_browser as layout
        harness.STAGE=ROOT/'web'
        layout.HistoryLayout.test_three_columns_and_bottom_toolbar(self)

if __name__=='__main__':unittest.main()
