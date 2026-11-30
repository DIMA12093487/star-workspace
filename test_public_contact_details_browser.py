"""Offline staged UI tests. Every request is intercepted; writes fail closed."""
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
STAGE=ROOT/'.staging/social-enrichment/web'
ROLE='Менеджер — Иван'
EVIL='<img src=x onerror=window.__injected=1>'
LONG='Описание'+('Я'*500)
ROW=dict(key='org:900000001',name='TESTONLY Roles',city='Москва',telegram=['https://t.me/person_test'],vk=['https://vk.com/club123'],emails=['office@example.com'],phones=['+79990000001'],facts=dict(public_contact_details=[dict(channel='telegram',url='https://t.me/person_test',label=v,source_url='javascript:alert(1)') for v in (ROLE,ROLE,EVIL,LONG)]+[dict(channel='email',url='office@example.com',label='Почта заказов'),dict(channel='phone',url='+79990000001',label='Приёмная')]))
ROW['whatsapp']=['https://wa.me/79990000001']
ROW['facts']['public_contact_details'] += [dict(channel='whatsapp',url=ROW['whatsapp'][0],label='Заказы WhatsApp'),dict(channel='vk',url=ROW['vk'][0],label='Сообщество магазина')]
ROW['phones'] += ['+7 (495) 740-67-99','74957406799','8 (495) 740-67-99']
ROW['facts']['public_contact_details'] += [dict(channel='phone',url='tel:84957406799',label='Для корпоративных клиентов'),dict(channel='phone',url='tel:+74957406799',label='Для корпоративных клиентов')]
JOB=dict(id='a'*32,kind='maps',status='completed',created_at='2026-01-02T10:00:00Z',settings=dict(query='TESTONLY',city='Москва',contact_filters_version=2),results=[ROW])
LEAD=dict(id='lead-test',facts=ROW,status='new',priority=0,reply={},search_date=JOB['created_at'],provider='yandex',notes='',draft='',threads=[],channels=dict(telegram=ROW['telegram'],email=ROW['emails'],phone=ROW['phones']),occurrences=[],revision=1)
class PublicContactDetailsBrowser(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.pw=sync_playwright().start();cls.browser=cls.pw.chromium.launch(channel='chrome',headless=True)
 @classmethod
 def tearDownClass(cls):cls.browser.close();cls.pw.stop()
 def setUp(self):
  self.p=self.browser.new_page(viewport=dict(width=1440,height=1100));self.writes=[];self.errors=[];self.urls=[]
  self.p.on('pageerror',lambda e:self.errors.append(str(e)))
  def route(r):
   path=urlsplit(r.request.url).path;self.urls.append(path)
   if r.request.method!='GET':self.writes.append(path);return r.fulfill(status=409,json={})
   if path in ('/','/mailings'):return r.fulfill(body=(STAGE/'simple-parser.html').read_bytes(),content_type='text/html')
   if path.startswith('/api/'):
    data=([JOB] if path=='/api/jobs' else LEAD if path=='/api/lead-workspace/leads/lead-test' else dict(items=[LEAD]) if path=='/api/lead-workspace/leads' else dict(connected=False,items=[],accounts=[],templates=[]))
    return r.fulfill(json=data)
   f=STAGE/path.lstrip('/')
   if not f.is_file():f=ROOT/'web'/path.lstrip('/')
   if f.is_file():return r.fulfill(body=f.read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css' if path.endswith('.css') else 'font/woff2')
   return r.fulfill(status=404,json={})
  self.p.route('**/*',route)
 def tearDown(self):
  self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])
  self.assertFalse(any('sync' in p or '/send' in p or 'messages' in p for p in self.urls));self.p.close()
 def labels(self,selector):
  box=self.p.locator(selector)
  box.locator('.public-contact-label',has_text=ROLE).first.wait_for(state='attached')
  self.assertEqual(box.locator('.public-contact-label',has_text=ROLE).count(),1)
  self.assertIn(EVIL,box.inner_text());self.assertEqual(box.locator('img').count(),0)
  self.assertIn('Почта заказов',box.inner_text());self.assertIn('Приёмная',box.inner_text())
  self.assertIn('Заказы WhatsApp',box.inner_text());self.assertIn('Сообщество магазина',box.inner_text())
  self.assertEqual(box.locator('a[href^="javascript:"]').count(),0)
  self.assertIsNone(self.p.evaluate('window.__injected'))
  self.assertEqual(box.locator('a[href="https://t.me/person_test"]').count(),1)
  self.assertEqual(box.locator('a[href="tel:+79990000001"]').count(),1)
  self.assertEqual(box.locator('a[href="mailto:office@example.com"]').count(),1)
  self.assertEqual(box.locator('a[href^="tel:"]').count(),2)
  self.assertEqual(box.locator('.public-contact-label',has_text='Для корпоративных клиентов').count(),1)
 def mobile(self,selector):
  self.p.set_viewport_size(dict(width=320,height=1100))
  self.assertTrue(self.p.evaluate('document.documentElement.scrollWidth<=document.documentElement.clientWidth+1'))
  # Main history intentionally uses a horizontally scrollable table; labels must fit their cell.
  self.assertTrue(self.p.locator(selector+' .public-contact-label').evaluate_all('(nodes)=>nodes.every(n=>n.parentElement.scrollWidth<=n.parentElement.clientWidth+1)'))
 def test_history_and_main_contact_detail(self):
  p=self.p;p.goto('http://contact-fixture.test/');p.locator('#view-history').click()
  self.labels('#all-history-rows');self.mobile('#all-history-rows')
  p.locator('#all-history-rows .company-name').first.click();self.labels('#details-body')
 def test_history_mailings_row_and_inspector(self):
  p=self.p;p.goto('http://contact-fixture.test/mailings');p.locator('.lw-row').first.wait_for()
  self.labels('.lw-list');self.mobile('.lw-list')
  p.locator('.mw-open').first.click();self.labels('.lw-inspector')
 def test_search_results_render_roles_without_changing_type_filters(self):
  p=self.p;p.goto('http://contact-fixture.test/')
  self.labels('#rows');self.mobile('#rows')
  self.assertIn('тип не подтверждён',p.locator('#rows').inner_text())
 def test_unlabelled_contacts_keep_normal_rendering(self):
  p=self.p;p.goto('http://contact-fixture.test/')
  p.evaluate("""() => {const row={telegram:['https://t.me/unknown_test'],facts:{public_contact_details:[{channel:'telegram',url:'https://t.me/elsewhere',label:'Нельзя приписывать роль'},{channel:'telegram',url:'https://t.me/unknown_test',label:' '}]}};const box=document.createElement('div');box.id='unknown-contact';box.textContent=SimpleParser.socialContactLabel(row,'telegram',row.telegram[0]);SimpleParser.appendPublicContactLabels(document,box,row,'telegram',row.telegram[0]);document.body.append(box);}""")
  self.assertEqual(p.locator('#unknown-contact .public-contact-label').count(),0)
  self.assertIn('тип не подтверждён',p.locator('#unknown-contact').inner_text())
 def test_standard_crm_row_and_inspector(self):
  p=self.p;p.goto('http://contact-fixture.test/')
  p.evaluate("() => {const root=document.createElement('section');root.id='role-crm';document.body.append(root);for(const n of document.body.children)if(n!==root)n.style.display='none';window.__crm=window.RepustarLeads.mount(document,{root});}")
  p.locator('#role-crm .lw-row').first.wait_for();self.labels('#role-crm .lw-list')
  p.locator('#role-crm .lw-row').first.click();self.labels('#role-crm .lw-inspector');self.mobile('#role-crm .lw-inspector')
if __name__=='__main__':unittest.main()
