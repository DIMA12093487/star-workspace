"""Root static UI regression: intercepted requests only, no live jobs/writes."""
import json
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
ART=ROOT/'scratch/contact-row-icons'
CASES=[('telegram','https://t.me/person_test','telegram','person','Telegram ЛС'),('telegram','https://t.me/channel_test','telegram_channel','people','Telegram Канал'),('telegram','https://t.me/example_bot','telegram_bot','robot','Telegram Бот'),('telegram','https://t.me/group_test','telegram_group','group','Telegram Группа'),('telegram','https://t.me/unknown_test','unknown',None,'Telegram · тип не подтверждён'),('vk','https://vk.com/id123','vk','person','VK ЛС'),('vk','https://vk.com/club123','vk_community','people','VK Сообщество'),('vk','https://vk.com/short_name','unknown',None,'VK · тип не подтверждён')]
ROW=dict(key='org:900000001',name='TESTONLY Контакты',address='Москва, Тестовая, 1',city='Москва',rating=4.1,reviews=25,telegram=[u for c,u,*_ in CASES if c=='telegram'],vk=[u for c,u,*_ in CASES if c=='vk'],phones=['+79990000001'],emails=['office@example.com'],whatsapp=['https://wa.me/79990000001?text=hello'],social_contact_types={u:t for c,u,t,*_ in CASES},public_contact_details=[dict(channel='telegram',url=CASES[0][1],label='Иван — менеджер')])
JOB=dict(id='a'*32,kind='maps',status='completed',created_at='2026-01-02T10:00:00Z',settings=dict(query='TESTONLY',city='Москва',contact_filters_version=2),results=[ROW])
LEAD=dict(id='lead-test',facts=ROW,status='new',priority=0,reply={},search_date=JOB['created_at'],provider='yandex',notes='',draft='',threads=[],channels=dict(telegram=ROW['telegram'],vk=ROW['vk'],email=ROW['emails'],phone=ROW['phones'],whatsapp=ROW['whatsapp']),occurrences=[],revision=1)
class ContactRowIconsBrowser(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  ART.mkdir(parents=True,exist_ok=True);cls.pw=sync_playwright().start();cls.browser=cls.pw.chromium.launch(channel='chrome',headless=True)
 @classmethod
 def tearDownClass(cls):cls.browser.close();cls.pw.stop()
 def setUp(self):
  self.p=self.browser.new_page(viewport=dict(width=1440,height=1100));self.writes=[];self.errors=[];self.urls=[]
  self.p.on('pageerror',lambda e:self.errors.append(str(e)))
  def route(r):
   path=urlsplit(r.request.url).path;self.urls.append(path)
   if r.request.method!='GET':self.writes.append(path);return r.fulfill(status=409,json={})
   if path in ('/','/mailings','/yandex-maps-parser','/yandex-maps-parser/history'):return r.fulfill(body=(ROOT/'web/simple-parser.html').read_bytes(),content_type='text/html')
   if path.startswith('/api/'):
    data=([JOB] if path=='/api/jobs' else LEAD if path=='/api/lead-workspace/leads/lead-test' else dict(items=[LEAD]) if path=='/api/lead-workspace/leads' else dict(connected=False,items=[],accounts=[],templates=[]))
    return r.fulfill(json=data)
   f=ROOT/'web'/path.lstrip('/')
   if f.is_file():return r.fulfill(body=f.read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css' if path.endswith('.css') else 'image/svg+xml' if path.endswith('.svg') else 'font/woff2')
   return r.fulfill(status=404,json={})
  self.p.route('**/*',route)
 def tearDown(self):
  self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])
  self.assertFalse(any('/send' in p or '/sync' in p or '/messages' in p for p in self.urls));self.p.close()
 def filters(self):
  self.assertEqual(self.p.locator('#settings .contact-filter-label').all_text_contents(),['Telegram ЛС','Telegram Канал','Telegram Бот','VK ЛС','VK Сообщество'])
  self.assertEqual(self.p.locator('#history-filter-form .contact-filter-label').all_text_contents(),['Telegram ЛС','Telegram Канал','Telegram Бот','VK ЛС','VK Сообщество'])
 def contacts(self,selector):
  box=self.p.locator(selector);box.locator('a[href="'+CASES[0][1]+'"]').first.wait_for(state='attached')
  for channel,url,kind,shape,label in CASES:
   link=box.locator('a[href="'+url+'"]').first
   self.assertEqual(link.locator('.contact-row-icons').count(),1,url)
   self.assertEqual(link.locator('svg').count(),2 if shape else 1,url)
   self.assertEqual(link.get_attribute('title'),label)
   self.assertIn(label,link.get_attribute('aria-label'))
   self.assertIn(url.split('://')[1],link.inner_text())
   self.assertNotIn('тип не подтверждён',link.inner_text())
   self.assertEqual(link.locator('.contact-filter-kind').get_attribute('data-kind') if shape else None,shape)
   self.assertTrue(link.locator('svg').evaluate_all('(nodes)=>nodes.every(n=>n.getAttribute("aria-hidden")==="true"&&n.getAttribute("focusable")==="false")'))
   colors=link.locator('svg').evaluate_all('(nodes)=>nodes.map(n=>getComputedStyle(n).color)')
   self.assertEqual(len(set(colors)),1)
   accent=link.evaluate('(n)=>{const probe=document.createElement("span");probe.style.color="var(--accent)";n.append(probe);const color=getComputedStyle(probe).color;probe.remove();return color}')
   self.assertEqual(colors,[accent]*len(colors),'All contact icons must use the shared light-blue accent')
   if kind not in ('unknown','telegram_group'):
    reference=self.p.locator('label').filter(has=self.p.get_by_text(label,exact=True)).first
    self.assertEqual(link.locator('.contact-filter-service').inner_html(),reference.locator('.contact-filter-service').inner_html())
    self.assertEqual(link.locator('.contact-filter-kind').inner_html(),reference.locator('.contact-filter-kind').inner_html())
  self.assertEqual(box.locator('.contact-type').count(),0)
  self.assertIn('Иван — менеджер',box.inner_text())
  self.assertIn('+79990000001',box.inner_text())
  self.assertNotIn('VK-сообщество',box.inner_text());self.assertNotIn('Telegram-канал',box.inner_text())
 def size(self,selector,name):
  for width in (1440,320):
   self.p.set_viewport_size(dict(width=width,height=1100))
   if 'lw-inspector' in selector and width==320:self.p.get_by_role('button',name='О компании',exact=True).click()
   self.contacts(selector)
   self.assertTrue(self.p.evaluate('document.documentElement.scrollWidth<=document.documentElement.clientWidth+1'))
   self.p.locator(selector).first.scroll_into_view_if_needed();self.p.screenshot(path=str(ART/(name+'-'+str(width)+'.png')),full_page=True)
 def test_results_history_details_and_idempotency(self):
  p=self.p;p.goto('http://contact-icons.test/');self.filters();self.size('#rows','results')
  # Re-decorate real nodes with their actual fixture; no duplicate logos.
  p.evaluate('(row)=>{for(let i=0;i<4;i++)for(const n of document.querySelectorAll("#rows a[data-contact]"))if(["telegram","vk"].includes(n.dataset.contact))SimpleParser.decorateSocialContact(document,n,row,n.dataset.contact,n.href)}',ROW)
  self.contacts('#rows');self.filters()
  p.locator('#view-history').click();self.size('#all-history-rows','history')
  p.locator('#all-history-rows .company-name').first.click();self.size('#details-body','details')
 def test_mailings_rows_and_inspector(self):
  p=self.p;p.goto('http://contact-icons.test/mailings');p.locator('.lw-row').first.wait_for();self.size('.lw-list','mailings')
  self.assertEqual(p.locator('.lw-filters .contact-filter-label').all_text_contents(),['Telegram ЛС','Telegram Канал','Telegram Бот','VK ЛС','VK Сообщество'])
  p.locator('.mw-open').first.click();self.size('.lw-inspector','mailings-details')
 def test_noncontact_theme_and_filter_geometry_unchanged(self):
  p=self.p;p.goto('http://contact-icons.test/')
  p.evaluate('document.getAnimations().forEach(a=>{a.pause();a.currentTime=0})')
  measure="""() => {const selectors=['#settings','#history-filter-form','#workspace-sidebar','#settings .contact-filters','#progress'];return {surfaces:selectors.map(s=>{const n=document.querySelector(s),c=getComputedStyle(n),r=n.getBoundingClientRect();return {s,box:[r.x,r.y,r.width,r.height],background:c.background,shadow:c.boxShadow,blur:c.backdropFilter,transform:c.transform,font:c.font,color:c.color}}),aurora:['::before','::after'].map(s=>{const c=getComputedStyle(document.body,s);return [c.backgroundImage,c.animationName,c.animationDuration,c.transform,c.opacity]})}}"""
  css=(ROOT/'web/leads-workspace.css').read_text(encoding='utf-8')
  start=css.index('/* Contact endpoints reuse filter art, not filter captions.')
  end=css.index('@media(prefers-reduced-motion:reduce)',start)
  baseline=css[:start]+css[end:]
  for width in (1440,320):
   p.set_viewport_size(dict(width=width,height=1100));p.wait_for_timeout(250);current=p.evaluate(measure)
   p.route('**/leads-workspace.css',lambda r:r.fulfill(body=baseline,content_type='text/css'))
   p.reload();p.evaluate('document.getAnimations().forEach(a=>{a.pause();a.currentTime=0})');p.wait_for_timeout(250)
   self.assertEqual(current,p.evaluate(measure))
   p.unroute('**/leads-workspace.css');p.reload();p.evaluate('document.getAnimations().forEach(a=>{a.pause();a.currentTime=0})')
 def test_standard_lead_rows_and_inspector(self):
  p=self.p;p.goto('http://contact-icons.test/')
  p.evaluate("() => {const root=document.createElement('section');root.id='icon-crm';document.body.append(root);for(const n of document.body.children)if(n!==root)n.style.display='none';window.__crm=RepustarLeads.mount(document,{root});}")
  p.locator('#icon-crm .lw-row').first.wait_for();self.size('#icon-crm .lw-list','leads')
  p.locator('#icon-crm .lw-row').first.click();self.size('#icon-crm .lw-inspector','lead-details')
if __name__=='__main__':unittest.main()
