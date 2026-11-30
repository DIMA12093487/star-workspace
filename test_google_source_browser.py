"""TESTONLY: isolated Chrome, every endpoint intercepted; never live POST/auth."""
import unittest
from urllib.parse import urlsplit
from pathlib import Path
import test_header_live_status_browser as fixture
ROOT = Path(__file__).resolve().parent

class GoogleSourceBrowser(fixture.HeaderLiveStatus):
 test_search_dot_animates_only_while_search_is_active = None
 test_connection_badges_are_live_and_shared_across_pages = None
 test_failed_google_login_is_not_reported_as_unknown_status = None
 test_header_shows_all_connection_statuses_without_opening_menu = None
 def setUp(self):
  super().setUp()
  self.google_phase='disconnected'
  self.page.route('**/brand-*',lambda r:r.fulfill(body=(ROOT/'web'/urlsplit(r.request.url).path[1:]).read_bytes()))
  self.jobs=[];self.posts=[]
  def jobs(r):
   if r.request.method=='POST':
    data=r.request.post_data_json;self.posts.append(data)
    self.job=dict(id='c'*32,kind=data['kind'],settings=data['settings'],status='running',results=[],progress={},summary={})
    self.jobs=[self.job];return r.fulfill(json=self.job)
   return r.fulfill(json=self.jobs)
  self.page.route('**/api/jobs',jobs)
  self.page.route('**/api/jobs/'+'c'*32,lambda r:r.fulfill(json=self.job))
 def choose(self,provider):
  self.page.locator('#sources-toggle').click();self.page.locator('#provider-'+provider).click()
 def test_optional_prefetch_errors_stay_in_console_without_failure_banner(self):
  p=self.page
  for provider,kind in [('yandex','maps'),('google','google_maps')]:
   with self.subTest(provider=provider):
    self.job=dict(id='c'*32,kind=kind,status='completed',settings=dict(city='Москва',limit=1),results=[dict(key='test:123',name='TESTONLY retained company',address='Москва',preparation_status='partial')],progress=dict(accepted=1,prepared=0),summary=dict(reason='limit_reached'),errors=[dict(phase='prototype_prefetch',error='TESTONLY optional request unavailable')])
    self.jobs=[self.job];p.goto('http://testonly.invalid/')
    if p.locator('body').get_attribute('data-provider')!=provider:self.choose(provider)
    p.wait_for_function("()=>document.querySelector('#rows').textContent.includes('TESTONLY retained company')")
    self.assertTrue(p.locator('#error').is_hidden())
    self.assertIn('redacted_error',p.locator('#log-content').text_content())
    self.assertIn('Найдено 1 из 1',p.locator('#progress-label').inner_text())
    for status,errors in [('failed',self.job['errors']),('completed',[dict(error='TESTONLY unknown failure')])]:
     self.job.update(status=status,errors=errors);p.reload()
     p.wait_for_function("()=>!document.querySelector('#error').hidden")
     self.assertTrue(p.locator('#error').is_visible())
  self.assertEqual(self.posts,[]);self.assertEqual(self.writes,[])

 def test_google_amber_theme_is_scoped_and_persists_without_layout_overflow(self):
  p=self.page;p.goto('http://testonly.invalid/')
  original=p.locator('#start').evaluate('(e)=>getComputedStyle(e).backgroundImage')
  self.choose('google')
  style=p.locator('#start').evaluate('(e)=>({bg:getComputedStyle(e).backgroundImage,color:getComputedStyle(e).color})')
  self.assertIn('255, 221, 112',style['bg'])
  self.assertEqual(style['color'],'rgb(36, 28, 9)')
  self.assertNotEqual(style['bg'],original)
  self.assertIn('177, 128, 28',p.locator('body').evaluate('(e)=>getComputedStyle(e).backgroundImage'))
  p.reload();self.assertEqual(p.locator('body').get_attribute('data-provider'),'google')
  for width in [390,1440]:
   p.set_viewport_size(dict(width=width,height=1000))
   self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth'))
  self.choose('yandex')
  self.assertEqual(p.locator('#start').evaluate('(e)=>getComputedStyle(e).backgroundImage'),original)
  self.assertEqual(self.posts,[]);self.assertEqual(self.writes,[])

 def test_google_counters_use_processed_candidates_and_mean_per_minute(self):
  self.jobs=[dict(id='c'*32,kind='google_maps',status='partial',settings=dict(city='Шатура',limit=10),results=[],progress=dict(candidates=8,accepted=0,elapsed_seconds=49.67,source='google'),summary={})]
  p=self.page;p.goto('http://testonly.invalid/');self.choose('google')
  p.wait_for_function("()=>document.querySelector('#count-candidates').textContent==='8'",timeout=2000)
  rate=p.locator('#count-rate').inner_text().replace(',','.')
  self.assertAlmostEqual(float(rate),8/49.67*60,places=2)
  self.choose('yandex')
  p.wait_for_function("()=>document.querySelector('#count-candidates').textContent==='—'",timeout=2000)
  self.assertEqual(self.posts,[]);self.assertEqual(self.writes,[])

 def test_google_uses_real_form_and_posts_google_maps_without_auth(self):
  p=self.page;p.goto('http://testonly.invalid/');self.choose('google')
  self.assertTrue(p.locator('#settings').is_visible(),'Google must use the working form, not the unavailable placeholder')
  self.assertFalse(p.locator('#provider-placeholder').is_visible())
  self.assertEqual(p.locator('#provider-google').get_attribute('aria-controls'),'yandex-screen')
  self.assertEqual(p.locator('#yandex-screen').get_attribute('aria-labelledby'),'provider-google')
  self.assertEqual(p.locator('#provider-google .nav-badge').text_content(),'Работает')
  p.locator('#query').fill('клиника');p.locator('#query').press('Enter')
  p.locator('#city').fill('Казань');p.locator('#rating-max').fill('4.2');p.locator('#branches-enabled').check();p.locator('#branches-min').fill('4')
  p.locator('#start').click();p.wait_for_function("()=>document.querySelector('#job-status').dataset.active==='true'")
  self.assertEqual(len(self.posts),1);data=self.posts[0];self.assertEqual(data['kind'],'google_maps')
  self.assertEqual(data['settings']['city'],'Казань');self.assertEqual(data['settings']['queries'],['клиника'])
  self.assertEqual(data['settings']['rating_max'],4.2);self.assertTrue(data['settings']['branches_enabled']);self.assertEqual(data['settings']['branches_min'],4)
  self.choose('yandex');self.assertTrue(p.locator('#start').is_disabled())
  self.job['status']='completed';p.wait_for_function("()=>document.querySelector('#job-status').dataset.active==='false'",timeout=5000)
  self.assertFalse(p.locator('#start').is_disabled());self.choose('google');p.reload()
  self.assertEqual(p.locator('#provider-google').get_attribute('aria-selected'),'true');self.assertTrue(p.locator('#settings').is_visible())
  self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])

 def test_switching_source_hides_old_yandex_search_but_keeps_shared_history(self):
  yandex=dict(id='a'*32,kind='maps',status='completed',settings=dict(query='мебель',city='Москва',limit=1),results=[dict(key='org:123',name='TESTONLY YANDEX OLD',city='Москва',address='Москва, Тестовая, 1',maps_url='https://yandex.ru/maps/org/123/')],progress=dict(accepted=1),summary=dict(reason='target_reached'))
  self.jobs=[yandex]
  p=self.page;p.goto('http://testonly.invalid/')
  p.wait_for_function("()=>document.querySelector('#rows').textContent.includes('TESTONLY YANDEX OLD')")
  self.choose('google')
  self.assertEqual(p.locator('#rows tr').count(),0)
  self.assertEqual(p.locator('#progress-percent').inner_text(),'0%')
  self.assertTrue(p.locator('#stop').is_disabled())
  self.assertNotIn('3e6d38d41c5a47c8a9e109e9e88efe51',p.locator('#log').inner_text() if p.locator('#log').count() else '')
  p.locator('#view-history').click()
  self.assertNotIn('TESTONLY YANDEX OLD',p.locator('#all-history-rows').inner_text())
  self.assertEqual(p.locator('#history-filter-count').inner_text(),'0/0')
  p.reload()
  self.assertEqual(p.locator('#provider-google').get_attribute('aria-selected'),'true')
  self.assertEqual(p.locator('#rows tr').count(),0)
  self.choose('yandex')
  self.assertIn('TESTONLY YANDEX OLD',p.locator('#rows').inner_text())
  self.assertEqual(self.posts,[]);self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])

 def test_shared_history_google_rating_links_repeat_and_no_fake_resume(self):
  row=dict(key='google:123456',source='google',google_cid='123456',name='TESTONLY Google Clinic',category='Клиника',city='Москва',address='Москва, Тестовая, 8',rating=4.1,reviews=27,maps_url='https://www.google.com/maps?cid=123456',branches_min=1,branches_exact=False,branch_scope='city',checked_at='2026-11-02T09:00:00Z',evidence=[dict(kind='google_public_detail',url='https://www.google.com/maps?cid=123456',checked_at='2026-11-02T09:00:00Z')])
  self.job=dict(id='c'*32,kind='google_maps',status='partial',settings=dict(query='клиника',queries=['клиника'],city='Москва',limit=10,rating_enabled=True,rating_max=4.2),results=[row],progress={},summary=dict(reason='cancelled'))
  self.jobs=[self.job,dict(id='a'*32,kind='maps',status='completed',settings=dict(city='Москва'),results=[dict(key='org:123456',org_id='123456',name='TESTONLY Yandex',category='Мебель',rating=3.9,reviews=8,address='Москва, Иная, 1')])]
  p=self.page;p.goto('http://testonly.invalid/');p.locator('#view-history').click()
  self.assertEqual(p.locator('#all-history-rows tr').count(),1)
  self.assertIn('TESTONLY Yandex',p.locator('#all-history-rows').inner_text())
  self.choose('google');self.assertTrue(p.locator('#all-history').is_visible());self.assertEqual(p.locator('#all-history-rows tr').count(),1)
  self.assertEqual(p.locator('#history-filter-count').inner_text(),'1/1')
  self.assertNotIn('Мебель',p.locator('#history-frequent-niches').inner_text() if p.locator('#history-frequent-niches').count() else p.locator('#all-history-rows').inner_text())
  google=p.locator('#all-history-rows tr').filter(has_text='TESTONLY Google Clinic')
  self.assertIn('Найдено 1',google.inner_text());self.assertEqual(google.locator('.maps-link').get_attribute('href'),row['maps_url'])
  point=google.locator('.rating-point');self.assertEqual(point.count(),1);self.assertIn('4,1',point.inner_text());self.assertIn('27',point.inner_text());self.assertIn(row['name'],point.inner_text());self.assertEqual(point.locator('a').get_attribute('href'),row['maps_url'])
  p.locator('#history-query').fill('клиника');p.wait_for_function("()=>document.querySelectorAll('#all-history-rows tr').length===1")
  p.locator('#history-select-all').click();self.assertTrue(google.locator('input').is_checked())
  self.choose('yandex');self.assertEqual(p.locator('#all-history-rows tr').count(),0)
  self.assertEqual(p.locator('#history-selected-number').inner_text(),'0')
  self.choose('google');google.locator('.company-name').click();p.locator('#restore-search-settings').click()
  self.assertEqual(p.locator('#provider-google').get_attribute('aria-selected'),'true');self.assertEqual(p.locator('#selected-niches button').count(),1)
  self.assertTrue(p.locator('#stop').is_disabled());self.assertEqual(p.locator('#stop').inner_text(),'Остановить')
  p.locator('#view-history').click();self.assertEqual(p.locator('#history-query').input_value(),'клиника')
  self.assertEqual(self.posts,[]);self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])

if __name__=='__main__':unittest.main()
