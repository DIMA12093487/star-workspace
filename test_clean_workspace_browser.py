"""TESTONLY Chrome fixture: every request intercepted, no accounts/database."""
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
class CleanWorkspace(unittest.TestCase):
 def test_clean_workspace(self):
  b=lambda i,r,n:dict(org_id=str(i),chain_id='chain',address=f'Москва, TESTONLY {i}',maps_url=f'https://yandex.ru/maps/org/{i}/',source_url='https://yandex.ru/maps/213/search/test/',checked_at='2026-10-23T00:00:00Z',status='open',rating=r,reviews=n)
  row=dict(key='test',org_id='10',name='TESTONLY',rating=5,reviews=100,city='Москва',address='Москва, TESTONLY 10',maps_url='https://yandex.ru/maps/org/10/',chain_id='chain',branch_scope='city',branches_min=5,phones=['+79990000000'],emails=['test@example.com'],telegram=[],whatsapp=[],vk=[],preparation_status='partial',registration_checks=[dict(provider='telegram',status='unavailable')],branch_evidence=[b(11,4.2,8),b(12,4.1,9),b(13,3.5,2),b(14,4.3,6)])
  job=dict(id='a'*32,status='completed',kind='maps',settings=dict(query='TESTONLY',city='Москва',limit=1,rating_enabled=True,rating_max=4.3),results=[row],progress=dict(shortlisted=1,prepared=1),errors=[])
  with sync_playwright() as pw:
   browser=pw.chromium.launch(channel='chrome',headless=True)
   try:
    p=browser.new_page(viewport=dict(width=1440,height=1000));errors=[];requests=[];exports=[];auth=[dict(phase='idle')];start_reply=[dict(phase='waiting',authorization_url='https://accounts.google.com/o/oauth2/v2/auth?testonly=1')]
    p.on('pageerror',lambda e:errors.append(str(e)))
    def route(r):
     path=urlsplit(r.request.url).path;method=r.request.method;requests.append((method,path))
     if path=='/':r.fulfill(body=(ROOT/'web/simple-parser.html').read_bytes(),content_type='text/html')
     elif path in ['/simple-parser.js','/simple-parser.css']:r.fulfill(body=(ROOT/'web'/path[1:]).read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css')
     elif path=='/api/jobs' and method=='GET':r.fulfill(json=[job])
     elif path=='/api/google/auth/status':r.fulfill(json=auth[0])
     elif path=='/api/google/auth/start':r.fulfill(json=start_reply[0]);auth[0]=dict(phase='connected')
     elif path=='/api/exports/selected':
      data=r.request.post_data_json;exports.append(data)
      if data['format']=='google':r.fulfill(json=dict(verified=True,spreadsheet_id='TESTONLY',spreadsheet_url='https://docs.google.com/spreadsheets/d/TESTONLY/edit'))
      else:r.fulfill(body=b'TESTONLY download',content_type='application/octet-stream',headers={'Content-Disposition':'attachment; filename="testonly.'+data['format']+'"'})
     elif r.request.url.startswith('https://accounts.google.com/'):r.fulfill(body='TESTONLY auth',content_type='text/html')
     else:errors.append('Unexpected '+method+' '+path);r.abort()
    p.context.route('**/*',route);p.goto('http://testonly.invalid/');p.wait_for_function('() => document.querySelectorAll("#rows tr").length===1')
    self.assertEqual(p.locator('#export-format,#export-download,#google-export-result').count(),0)
    self.assertTrue(p.locator('#google-auth-connect').is_visible());self.assertFalse(any(m=='POST' for m,s in requests))
    self.assertEqual(p.locator('#query').get_attribute('placeholder'),'Введите нишу');self.assertEqual(p.locator('#niche-input-help').inner_text(),'Enter или «Добавить»')
    p.locator('#query').fill('TESTONLY niche');p.locator('#query').press('Enter');p.locator('#query').fill('TESTONLY second');p.locator('#query-add').click();p.locator('#query').fill('testonly NICHE');p.locator('#query').press('Enter');self.assertEqual(p.locator('#selected-niches button').count(),2);self.assertFalse(any(m=='POST' for m,s in requests))
    text=p.locator('#rows').inner_text();self.assertIn('Не найдены: Telegram, WhatsApp, VK',text);self.assertEqual(p.locator('#rows .missing-contacts').count(),1);self.assertNotIn('подготовлено',text);self.assertIn('registration_checks',p.locator('#log-content').text_content())
    self.assertEqual(p.locator('#rows .rating-cell strong').all_text_contents(),['3,5','4,1','4,2']);self.assertIn('Отзывов: 2',p.locator('#rows .rating-cell').inner_text());self.assertEqual(p.locator('#rows .branch-count').inner_text(),'Найдено 5')
    self.assertEqual(p.locator('#rows .problem-more').inner_text(),'Ещё 1');p.locator('#rows .problem-more').click();self.assertEqual(p.locator('#details-body .problem-list li').count(),4)
    detail=p.locator('#details-body').inner_text();self.assertIn('Отзывов: 9',detail);self.assertIn('4,2',detail);self.assertNotIn('Контакты',detail);self.assertNotIn('Источники',detail);p.keyboard.press('Escape')
    p.locator('#rows .company-name').click();detail=p.locator('#details-body').inner_text()
    for forbidden in ['подготовлено','Проверки регистрации','Проверить Telegram','Источники и проверки','принадлежность','не подтверждают']:self.assertNotIn(forbidden,detail)
    p.keyboard.press('Escape')
    with p.expect_popup() as popup:p.locator('#google-auth-connect').click()
    popup.value.wait_for_url('https://accounts.google.com/**');self.assertEqual(sum(m=='POST' and s=='/api/google/auth/start' for m,s in requests),1);popup.value.close()
    p.wait_for_function('() => document.getElementById("google-auth-status").textContent==="Google подключён"');poll_count=sum(s=='/api/google/auth/status' for m,s in requests);p.wait_for_timeout(1700);self.assertEqual(sum(s=='/api/google/auth/status' for m,s in requests),poll_count)
    for url in ['https://accounts.google.com.evil.example/auth','http://accounts.google.com/auth','https://evil.example/auth']:
     start_reply[0]=dict(phase='waiting',authorization_url=url);p.locator('#google-auth-connect').click();p.wait_for_function('() => document.getElementById("google-auth-status").textContent.includes("Вход недоступен")')
    start_reply[0]=dict(phase='client_missing',error='RAW SECRET DIAGNOSTICS');p.locator('#google-auth-connect').click();p.wait_for_function('() => document.getElementById("google-auth-status").textContent.includes("Настройте Google OAuth")',timeout=2000);self.assertNotIn('RAW SECRET',p.locator('body').inner_text())
    p.reload();p.wait_for_function('() => document.querySelectorAll("#rows tr").length===1');self.assertEqual(p.locator('#selected-niches button').count(),2)
    p.locator('#view-history').click();p.locator('#all-history-rows input[type=checkbox]').check()
    for fmt in ['xlsx','csv','json']:
     p.locator('#history-export-format').select_option(fmt)
     with p.expect_download() as d:p.locator('#history-export-download').click()
     self.assertEqual(d.value.suggested_filename,'testonly.'+fmt)
    p.locator('#history-export-format').select_option('google');p.locator('#history-export-download').click();p.locator('#history-export-result a').wait_for();self.assertEqual(len(exports),4)
    self.assertTrue(all(x['selection']==[dict(job_id='a'*32,key='test')] for x in exports))
    for width in [320,390,768,1440]:
     p.set_viewport_size(dict(width=width,height=1000));self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
    p.locator('#provider-telegram').click();p.locator('#open-mailings').click();p.keyboard.press('Escape');self.assertEqual(p.evaluate('document.activeElement.id'),'open-mailings');self.assertEqual(errors,[])
   finally:browser.close()
if __name__=='__main__':unittest.main(verbosity=2)
