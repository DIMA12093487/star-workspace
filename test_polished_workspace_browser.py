"""Offline real Chrome acceptance; every request intercepted, no accounts or DB."""
import os
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
class PolishedWorkspace(unittest.TestCase):
 def test_polished_workspace(self):
  def branch(i):
   return dict(org_id=str(i),chain_id='chain',address=f'Москва, TESTONLY {i}',maps_url=f'https://yandex.ru/maps/org/{i}/',source_url='https://yandex.ru/maps/213/search/test/',checked_at='2026-10-23T00:00:00Z',status='open',rating=3+i/10,reviews=100+i)
  row=dict(key='org:99',name='TESTONLY',rating=4.1,reviews=9,city='Москва',address='Москва, TESTONLY selected',maps_url='https://yandex.ru/maps/org/99/',chain_id='chain',branch_scope='moscow_region',branches_min=5,phones=['+79990000000'],emails=['test@example.com','bad@example.com?subject=evil'],telegram=['https://t.me/testonly'],whatsapp=['https://wa.me/79990000000'],vk=['https://vk.com/testonly'],branch_evidence=[branch(i) for i in range(1,9)],evidence=[dict(kind='org_identity_from_ssr',url='https://yandex.ru/maps/org/99/',checked_at='2026-10-23T00:00:00Z')])
  job=dict(id='a'*32,status='completed',kind='maps',settings=dict(query='TESTONLY',city='Москва',limit=1,rating_enabled=True,rating_min=0,rating_max=4.3),results=[row,dict(row,key='org:100',name='EMPTY',maps_url='https://yandex.ru/maps/org/100/',phones=[],emails=[],telegram=[],whatsapp=[],vk=[],evidence=[],branch_evidence=[])],errors=[])
  requests=[];errors=[];exports=[];auth=[dict(phase='idle')]
  with sync_playwright() as pw:
   browser=pw.chromium.launch(channel='chrome',headless=True)
   try:
    p=browser.new_page(viewport=dict(width=1440,height=1000));p.on('pageerror',lambda e:errors.append(str(e)))
    def route(r):
     path=urlsplit(r.request.url).path;method=r.request.method;requests.append((method,path))
     if path=='/':r.fulfill(body=(ROOT/'web/simple-parser.html').read_bytes(),content_type='text/html')
     elif path in ['/simple-parser.js','/simple-parser.css']:r.fulfill(body=(ROOT/'web'/path[1:]).read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css')
     elif path=='/api/jobs' and method=='GET':r.fulfill(json=[job])
     elif path=='/api/google/auth/status':r.fulfill(json=auth[0])
     elif path=='/api/google/auth/start':r.fulfill(json=dict(phase='waiting',authorization_url='https://accounts.google.com/o/oauth2/v2/auth?testonly=1'));auth[0]=dict(phase='connected')
     elif r.request.url.startswith('https://accounts.google.com/'):r.fulfill(body='TESTONLY auth fixture',content_type='text/html')
     elif path=='/api/exports/selected':exports.append(r.request.post_data_json);r.fulfill(body='TESTONLY',headers={'Content-Disposition':'attachment; filename="testonly.csv"'})
     else:errors.append('Unexpected '+method+' '+path);r.abort()
    p.context.route('**/*',route);p.goto('http://testonly.invalid/');p.wait_for_function('document.querySelectorAll("#rows tr").length===2')
    if os.environ.get('POLISHED_SCREENSHOT'):p.screenshot(path=os.environ['POLISHED_SCREENSHOT'])
    self.assertEqual(p.locator('#rows tr').first.locator('.rating-point').count(),9)
    self.assertEqual(p.locator('.problem-more').count(),0)
    self.assertIn('TESTONLY selected',p.locator('#rows tr').first.locator('.rating-cell').inner_text())
    self.assertTrue(p.locator('#rows .rating-points').first.evaluate('(e)=>e.clientHeight<=320 && getComputedStyle(e).overflowY==="auto"'))
    self.assertEqual(p.locator('#rows tr').nth(1).locator('.company-contacts').inner_text(),'')
    for text in ['Не найдены','Контакты необязательны для поиска','Без рейтинга — не исключение из остальных условий','Можно выбрать несколько · лимит общий','Enter или «Добавить»']:
     self.assertNotIn(text,p.locator('body').inner_text())
    self.assertTrue(p.locator('#include-unrated').is_visible())
    for channel in ['phone','email','telegram','whatsapp','vk']:
     contact=p.locator('#rows tr').first.locator('[data-contact='+channel+']');self.assertEqual(contact.count(),1)
     self.assertTrue(contact.get_attribute('aria-label'));self.assertTrue(contact.get_attribute('title'))
     self.assertEqual(contact.locator('svg').count(),1)
     self.assertTrue(contact.evaluate('(e)=>e.firstElementChild.tagName.toLowerCase()==="svg"'))
    self.assertEqual(p.locator('#rows .email-link').count(),1);self.assertEqual(p.locator('#rows .email-link').get_attribute('href'),'mailto:test@example.com')
    wa=p.locator('#rows tr').first.locator('[data-contact=whatsapp]');self.assertEqual(wa.inner_text(),'+79990000000');self.assertIn('wa.me/79990000000',wa.get_attribute('href'))
    p.locator('#query').fill('TESTONLY niche');p.locator('#query').press('Enter');p.locator('#query').fill('TESTONLY second');p.locator('#query-add').click();self.assertEqual(p.locator('#selected-niches button').count(),2)
    self.assertFalse(any(m=='POST' for m,s in requests))
    with p.expect_popup() as popup:p.locator('#google-auth-connect').click()
    popup.value.wait_for_url('https://accounts.google.com/**');popup.value.close()
    p.wait_for_function('() => document.querySelector("#google-auth-status").textContent==="Google подключён"')
    self.assertEqual(sum(m=='POST' and s=='/api/google/auth/start' for m,s in requests),1)
    p.locator('#rows .company-name').first.click();self.assertNotIn('Источники и проверки',p.locator('#details-body').inner_text());p.keyboard.press('Escape')
    p.locator('#view-history').click();p.locator('#all-history-rows input').first.check();p.locator('#history-export-format').select_option('csv')
    with p.expect_download():p.locator('#history-export-download').click()
    self.assertEqual(exports[0]['selection'],[dict(job_id='a'*32,key='org:99')])
    for width in [1440,1024,768,390,320]:
     p.set_viewport_size(dict(width=width,height=1000));self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),str(width))
     for selector in ['#provider-tabs button','#header-actions button']:
      self.assertTrue(p.locator(selector).evaluate_all('(es)=>es.every(e=>e.getBoundingClientRect().height>=44)'),str(width))
     self.assertEqual(p.locator('#header-actions #google-auth-connect').count(),1)
    p.locator('#open-mailings').click();p.keyboard.press('Escape');self.assertFalse(any(m=='POST' and s=='/api/jobs' for m,s in requests));self.assertEqual(errors,[])
   finally:browser.close()
if __name__=='__main__':unittest.main(verbosity=2)
