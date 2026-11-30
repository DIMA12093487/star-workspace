"""Production acceptance of the user's current ten and polished interface."""
import json
from pathlib import Path
from playwright.sync_api import sync_playwright
BASE='http://127.0.0.1:8766';ROOT=Path(__file__).resolve().parent
with sync_playwright() as pw:
    browser=pw.chromium.launch(channel='chrome',headless=True)
    try:
        p=browser.new_page(viewport={'width':1440,'height':1050});errors=[];forbidden=[]
        p.on('pageerror',lambda e:errors.append(str(e)))
        def guard(route):
            r=route.request
            if r.method!='GET' or not r.url.startswith(BASE+'/'):forbidden.append(r.url);route.abort()
            else:route.continue_()
        p.route('**/*',guard);p.add_init_script("localStorage.setItem('repustar.simple.provider','yandex')")
        p.goto(BASE);p.wait_for_function('document.querySelectorAll("#rows tr").length===10')
        facts=[]
        for name,count,weak in [('Диана',86,34),('Белфан',8,1),('Rss',1,1),('Sigmatic tattoo',1,1)]:
            row=p.locator('#rows tr').filter(has=p.get_by_role('button',name=name,exact=True))
            assert row.count()==1,name
            assert row.locator('.branch-count').inner_text()=='Найдено '+str(count)
            assert row.locator('.rating-point').count()==weak,(name,weak)
            facts.append({'name':name,'found':count,'displayed_weak_points':weak})
        assert p.locator('.problem-more').count()==0
        assert p.locator('#rows tr').filter(has=p.get_by_role('button',name='Белфан',exact=True)).locator('.rating-point strong').inner_text()=='4,1'
        text=p.locator('body').inner_text()
        for value in ['Не найдены','Контакты необязательны для поиска','Без рейтинга — не исключение из остальных условий','Можно выбрать несколько · лимит общий','Enter или «Добавить»']:assert value not in text,value
        assert p.locator('#rows .contact-value').evaluate_all('(es)=>es.every(e=>e.firstElementChild?.tagName.toLowerCase()==="svg"&&e.getAttribute("aria-label"))')
        assert p.evaluate("SimpleParser.buildSettings({query:'TESTONLY',city:'Москва'}).include_moscow_region") is True
        widths=[]
        for w in (320,390,768,1024,1440):
            p.set_viewport_size({'width':w,'height':1050});assert p.evaluate('document.documentElement.scrollWidth<=innerWidth+1');widths.append(w)
        p.screenshot(path=str(ROOT/'scratch/polished-workspace-production.png'),full_page=True)
        assert not errors and not forbidden,(errors,forbidden)
        proof={'verified':True,'companies':facts,'all_weak_points_in_table':True,'missing_contacts_hidden':True,'icons_verified':True,'header_groups_verified':p.locator('#header-actions #google-auth-connect').count()==1,'moscow_region_default_verified':True,'widths':widths,'errors':errors,'side_effect_requests':forbidden}
        (ROOT/'scratch/polished-workspace-production-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(proof,ensure_ascii=False))
    finally:browser.close()
