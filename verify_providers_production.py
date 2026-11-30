"""Read-only production verification of source tabs and coverage UI."""
import json
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
OUT=Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch')
proof=[];posts=[];errors=[]
with sync_playwright() as pw:
    browser=pw.chromium.launch(channel='chrome',headless=True)
    try:
        page=browser.new_page(viewport={'width':1440,'height':1040},reduced_motion='reduce')
        page.on('pageerror',lambda e:errors.append(str(e)))
        def guard(route):
            assert route.request.url.startswith('http://127.0.0.1:8766/')
            if route.request.method!='GET':posts.append(route.request.url);route.abort();return
            route.continue_()
        page.route('**/*',guard);page.goto('http://127.0.0.1:8766',wait_until='networkidle')
        assert 'Сбор организаций с Яндекс.Карт' not in page.locator('body').inner_text()
        for provider in ('yandex','google','2gis','avito'):
            page.locator('#provider-'+provider).click()
            expect(page.locator('#provider-'+provider)).to_have_attribute('aria-selected','true')
            if provider!='yandex':
                expect(page.locator('#provider-placeholder')).to_be_visible();expect(page.locator('#yandex-screen')).to_be_hidden();expect(page.locator('#job-status')).to_have_text('В разработке')
            else:expect(page.locator('#yandex-screen')).to_be_visible()
            for width in (1440,768,390,320):
                page.set_viewport_size({'width':width,'height':1040})
                values=page.locator('#provider-tabs button').evaluate_all('es=>es.map(e=>({width:e.getBoundingClientRect().width,height:e.getBoundingClientRect().height}))')
                assert max(v['width'] for v in values)-min(v['width'] for v in values)<1,values
                assert len(set(v['height'] for v in values))==1,values
                assert page.evaluate('document.documentElement.scrollWidth<=document.documentElement.clientWidth+1')
            page.set_viewport_size({'width':1440,'height':1040})
            colors=page.locator('#provider-'+provider).evaluate('e=>({background:getComputedStyle(e).backgroundColor,color:getComputedStyle(e).color,border:getComputedStyle(e).borderColor})')
            page.screenshot(path=str(OUT/f'parser-production-{provider}.png'),full_page=True)
            proof.append({'provider':provider,'colors':colors,'widths':[1440,768,390,320]})
        page.locator('#provider-yandex').click();expect(page.locator('#discovery-passes')).to_have_value('6')
        assert not posts,posts;assert not errors,errors
    finally:browser.close()
(OUT/'parser-production-providers-proof.json').write_text(json.dumps({'providers':proof,'posts':posts,'errors':errors},ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'providers':proof,'posts':posts,'errors':errors},ensure_ascii=False))
