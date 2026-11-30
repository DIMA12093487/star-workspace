"""Real shell/API GETs; staged static assets only. No server, fixtures, or writes.
Run: python -m unittest test_glass_polish_readonly_browser -v
Baseline capture: GLASS_CAPTURE_ONLY=1 GLASS_LABEL=baseline python -m unittest test_glass_polish_readonly_browser -v
"""
import json
import os
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
STAGE = ROOT / '.staging/glass-polish/web'
EVIDENCE = ROOT / '.staging/glass-polish/evidence'
ORIGIN = 'http://127.0.0.1:8766'

class GlassPolishReadonly(unittest.TestCase):
    def test_staged_real_shell(self):
        EVIDENCE.mkdir(parents=True, exist_ok=True)
        blocked = []; errors = []; gets = []
        label = os.environ.get('GLASS_LABEL', 'polished')
        capture_only = os.environ.get('GLASS_CAPTURE_ONLY') == '1'
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='chrome', headless=True)
            context = browser.new_context(viewport={'width':1440,'height':1100}, service_workers='block')
            page = context.new_page()
            page.set_default_timeout(15000)
            def guard(route):
                req = route.request; url = urlsplit(req.url)
                if req.method != 'GET' or f'{url.scheme}://{url.netloc}' != ORIGIN:
                    blocked.append([req.method,req.url]); return route.abort()
                if url.path.startswith('/api/'):
                    gets.append(url.path); return route.continue_()
                if req.resource_type == 'document':
                    return route.fulfill(path=str(STAGE/'simple-parser.html'),content_type='text/html')
                asset = (STAGE/url.path.lstrip('/')).resolve()
                if asset.is_relative_to(STAGE.resolve()) and asset.is_file():
                    return route.fulfill(path=str(asset))
                return route.abort()
            context.route('**/*', guard)
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.goto(ORIGIN+'/yandex-maps-parser')
            page.locator('#settings').wait_for()
            page.evaluate('document.fonts.ready'); page.wait_for_timeout(1100)
            page.screenshot(path=str(EVIDENCE/f'{label}-search-1440.png'), full_page=True)
            # Exact bytes of each stylesheet were supplied by the static-only route.
            for name in ('simple-parser.css','account-workspace.css','leads-workspace.css'):
                self.assertEqual(page.evaluate('(n)=>fetch("/"+n).then(r=>r.text())',name),(STAGE/name).read_text(encoding='utf-8'))
            if capture_only:
                self.assertEqual(blocked, []); self.assertEqual(errors, []); return
            self.assertEqual(page.locator('body').evaluate('e=>getComputedStyle(e).getPropertyValue("--bg").trim()'), '#0d121b')
            report = {'api_gets':gets,'checks':[]}
            def style(selector, pseudo=None):
                return page.locator(selector).first.evaluate('''(e,p)=>{let s=getComputedStyle(e,p);return Object.fromEntries(['color','backgroundColor','backgroundImage','boxShadow','animationName','transform','opacity','pointerEvents','outlineStyle','outlineWidth','width','height','filter'].map(k=>[k,s[k]]))}''',pseudo)
            # All glass-bearing ancestors stay stable; only inner content moves.
            self.assertEqual(page.locator('#settings').evaluate('''e=>{let a=[];for(let n=e;n;n=n.parentElement){let s=getComputedStyle(n);if(s.animationName!=='none'||s.transform!=='none'||s.opacity!=='1')a.push(n.id||n.tagName)}return a}'''), [])
            for pseudo in ('::before','::after'):
                self.assertEqual(style('body',pseudo)['pointerEvents'],'none')
                self.assertEqual(style('body',pseudo)['filter'],'none')
            # Shared accents cannot regress to provider-specific Google gold.
            colors = []
            for provider in ('yandex','google','2gis','avito','telegram'):
                page.evaluate('(v)=>document.body.dataset.provider=v',provider)
                page.wait_for_timeout(220)
                colors.append(style('#start')['backgroundImage'])
            self.assertEqual(len(set(colors)),1)
            page.evaluate("document.body.dataset.provider='yandex'")
            # Keyboard focus and pointer hit testing through the decorative layers.
            page.locator('#query').focus(); page.wait_for_timeout(250)
            self.assertNotEqual(style('#query')['outlineStyle'],'none')
            for selector in ('#query','#query-add','#sources-toggle','#start'):
                page.locator(selector).scroll_into_view_if_needed()
                self.assertTrue(page.locator(selector).evaluate('''e=>{let r=e.getBoundingClientRect(),t=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);return t===e||e.contains(t)}'''),selector)
            page.locator('#sources-toggle').click()
            page.locator('#provider-yandex').click()
            page.locator('#view-history').click(); page.wait_for_timeout(650)
            page.screenshot(path=str(EVIDENCE/'polished-history-1440.png'),full_page=True)
            names = page.locator('.company-name:visible')
            if names.count():
                button = names.first
                for provider in ('yandex','google','2gis','avito','telegram'):
                    page.evaluate('(v)=>document.body.dataset.provider=v',provider)
                    for state in ('default','hover','focus'):
                        if state == 'default': page.mouse.move(0,0)
                        if state == 'hover': button.hover()
                        if state == 'focus': button.focus()
                        page.wait_for_timeout(210)
                        st = style('.company-name:visible')
                        self.assertEqual([st['backgroundColor'],st['backgroundImage'],st['boxShadow']],['rgba(0, 0, 0, 0)','none','none'],(provider,state))
                page.evaluate("document.body.dataset.provider='yandex'")
                button.focus(); page.keyboard.press('Enter'); page.locator('#details[open]').wait_for()
                page.wait_for_timeout(320)
                page.screenshot(path=str(EVIDENCE/'polished-company-dialog-1440.png'))
                self.assertTrue(page.locator('#details-close').evaluate('''e=>{let r=e.getBoundingClientRect();return e.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))}'''))
                page.locator('#details-close').click()
            report['checks'].append({'real_company_actions':names.count()})
            # Text WCAG contrast against the brightest solid panel composite.
            def luminance(rgb):
                v=[x/255 for x in rgb]; v=[x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4 for x in v]
                return sum(x*w for x,w in zip(v,(.2126,.7152,.0722)))
            import re
            for token in ('--text','--muted','--accent'):
                color=page.locator('body').evaluate('(e,t)=>{let n=document.createElement("span");n.style.color=`var(${t})`;e.append(n);let c=getComputedStyle(n).color;n.remove();return c}',token)
                rgb=list(map(float,re.findall(r'[\d.]+',color)))[:3]
                contrast=(luminance(rgb)+.05)/(luminance((38,48,62))+.05)
                self.assertGreaterEqual(contrast,4.5,(token,contrast))
                report['checks'].append({token:color,'contrast':contrast})
            for route,ready in (('/yandex-maps-parser','#settings'),('/yandex-maps-parser/history','#history-filter-panel'),('/mailings','.lw-filters'),('/connections/email','.aw-card')):
                for width in (1440,390,320):
                    page.set_viewport_size({'width':width,'height':1100})
                    page.goto(ORIGIN+route); page.locator(ready).first.wait_for(); page.wait_for_timeout(450)
                    if route == '/mailings':
                        page.wait_for_function('''()=>{let n=document.querySelector('.lw-count');return n&&n.textContent&&!n.textContent.includes('Загрузка')}''',timeout=30000)
                    self.assertTrue(page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),(route,width))
                    if route == '/yandex-maps-parser':
                        for icon in page.locator('#settings .contact-filter-icons svg').all():
                            size=icon.evaluate('e=>[getComputedStyle(e).width,getComputedStyle(e).height]')
                            self.assertEqual(size,['16px','16px'])
                        self.assertGreater(page.locator('#settings .contact-filter-icons').count(),0)
                    report['checks'].append({'route':route,'width':width,'overflow':False})
                    if width in (320,1440):
                        page.screenshot(path=str(EVIDENCE/f'polished-{route.strip("/").replace("/","-")}-{width}.png'),full_page=True)
            page.emulate_media(reduced_motion='reduce')
            for pseudo in ('::before','::after'):
                self.assertEqual(style('body',pseudo)['animationName'],'none')
            self.assertEqual(page.evaluate('document.getAnimations().filter(a=>a.playState==="running").length'),0)
            page.emulate_media(media='print')
            self.assertEqual(page.locator('body').evaluate('e=>getComputedStyle(e,"::before").display'),'none')
            report.update(blocked=blocked,errors=errors)
            (EVIDENCE/'readonly-verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            self.assertEqual(blocked,[]); self.assertEqual(errors,[])

if __name__ == '__main__': unittest.main()
