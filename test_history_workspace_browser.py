"""TESTONLY: all HTTP intercepted. No real search, login, messages, or exports."""
import unittest
from urllib.parse import urlsplit
from pathlib import Path
import test_header_live_status_browser as fixture
ROOT=Path(__file__).resolve().parent
class HistoryWorkspace(fixture.HeaderLiveStatus):
 # Inherited pre-refactor tests have separate coverage; do not run them here.
 test_search_dot_animates_only_while_search_is_active=None
 test_connection_badges_are_live_and_shared_across_pages=None
 test_failed_google_login_is_not_reported_as_unknown_status=None
 test_header_shows_all_connection_statuses_without_opening_menu=None
 def setUp(self):
  super().setUp()
  self.page.route('**/brand-*',lambda r:r.fulfill(body=(ROOT/'web'/r.request.url.rsplit('/',1)[-1]).read_bytes()))
  self.page.route('**/account-workspace.*',lambda r:r.fulfill(body=(ROOT/'web'/urlsplit(r.request.url).path[1:]).read_bytes(),content_type='text/javascript' if r.request.url.endswith('.js') else 'text/css'))
  def row(i,cat,rating=4,**kw):return dict(key='org:'+str(i),org_id=str(i),name='TESTONLY '+str(i),category=cat,address='Москва, Тестовая, '+str(i),rating=rating,reviews=5,**kw)
  jobs=[self.job|dict(id='a'*32,status='completed',created_at='2026-11-02T09:00:00Z',results=[row(1,'Стоматология',phones=['+79990000001']),row(2,'Медицинский центр'),row(3,'Стоматология',4.9,branch_scope='city',branches_min=5,branches_exact=True)]),self.job|dict(id='b'*32,status='completed',created_at='2026-10-01T09:00:00Z',results=[row(4,'Мебельный магазин',3)])]
  self.page.route('**/api/jobs',lambda r:r.fulfill(json=jobs))
 def history(self):
  p=self.page;p.goto('http://testonly.invalid/');p.locator('#view-history').click();return p
 def test_facets_multiselect_dates_and_sorting(self):
  p=self.history();chips=p.locator('#history-frequent-niches [data-history-query]')
  self.assertEqual(p.locator('#history-frequent-heading').text_content(),'Ниши');self.assertEqual(chips.first.get_attribute('data-point-count'),'2')
  chips.filter(has_text='Стоматология').click();self.assertEqual(p.locator('#all-history-rows tr').count(),2)
  chips.filter(has_text='Мебельный магазин').click();self.assertEqual(p.locator('#all-history-rows tr').count(),3)
  self.assertEqual(p.locator('#history-selected-niches button').count(),2);self.assertEqual(p.locator('#history-query').input_value(),'')
  p.locator('#history-clear-niches').click();p.locator('#history-rating-enabled').check();p.locator('#history-rating-min').fill('4.5');p.locator('#history-rating-max').fill('5')
  p.wait_for_function('()=>document.querySelectorAll("#all-history-rows tr").length===1');self.assertEqual(chips.count(),1);self.assertEqual(chips.first.get_attribute('data-point-count'),'1')
  p.locator('#history-reset-filters').click();p.locator('#history-date-to').fill('2026-10-01');self.assertEqual(p.locator('#all-history-rows tr').count(),1)
  self.assertIn('Мебельный магазин',chips.first.inner_text());p.locator('#history-reset-filters').click()
  p.locator('#history-sort-by').select_option('rating');self.assertIn('TESTONLY 3',p.locator('#all-history-rows tr').first.inner_text())
  p.locator('#history-sort-direction').click();self.assertIn('TESTONLY 4',p.locator('#all-history-rows tr').first.inner_text())
  p.locator('#history-sort-by').select_option('contacts');self.assertIn('TESTONLY 1',p.locator('#all-history-rows tr').last.inner_text())
  p.reload();p.locator('#view-history').click();self.assertEqual(p.locator('#history-sort-by').input_value(),'contacts');self.assertEqual(p.locator('#history-sort-direction').get_attribute('data-direction'),'asc')
  self.assertEqual(self.errors,[]);self.assertEqual(self.writes,[])
 def test_exclusive_views_equal_filters_and_responsive_layout(self):
  p=self.history();self.assertFalse(p.locator('#settings').is_visible());self.assertFalse(p.locator('.counters').is_visible());self.assertFalse(p.locator('.progress-panel').is_visible())
  self.assertEqual(p.locator('#history-search-hint').count(),0)
  for w in (320,390,768,1024,1440,1920):
   p.set_viewport_size({'width':w,'height':1000});self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
   for a,b in [('#history-business-filters','#history-contact-filters')]:
    ra=p.locator(a).bounding_box();rb=p.locator(b).bounding_box();self.assertLess(abs(ra['width']-rb['width']),2)
    if w>=1100:self.assertLess(abs(ra['height']-rb['height']),2)
  p.locator('#view-companies').click();self.assertTrue(p.locator('#settings').is_visible());self.assertFalse(p.locator('#all-history').is_visible())
  a=p.locator('#business-filters').bounding_box();b=p.locator('#contact-filters').bounding_box();self.assertLess(abs(a['height']-b['height']),2)
  self.assertEqual(self.errors,[])
 def test_source_titles_icons_and_google_login_is_only_at_export(self):
  p=self.page;p.goto('http://testonly.invalid/')
  self.assertEqual(p.locator('h1').inner_text(),'Яндекс Карты Парсер');self.assertEqual(p.locator('#provider-tabs .source-logo').count(),5)
  p.locator('#sources-toggle').click();p.locator('#provider-google').click();self.assertEqual(p.locator('h1').inner_text(),'Google Карты Парсер');self.assertEqual(p.title(),'Google Карты Парсер · Star WorkSpace')
  self.assertEqual(p.locator('#connection-actions #google-auth-connect').count(),0)
  p.locator('#sources-toggle').click();p.locator('#provider-yandex').click();p.locator('#view-history').click();self.assertFalse(p.locator('#google-auth-connect').is_visible())
  p.locator('#history-export-format').select_option('google');self.assertTrue(p.locator('#google-auth-connect').is_visible());self.assertIn('Войти',p.locator('#google-auth-connect').inner_text())
  p.locator('#history-export-format').select_option('csv');self.assertFalse(p.locator('#google-auth-connect').is_visible());self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])
 def test_operating_tabs_are_above_search_and_progress(self):
  p=self.page;p.goto('http://testonly.invalid/')
  for width in (320,390,768,1024,1440,1920):
   p.set_viewport_size({'width':width,'height':1000})
   tabs=p.locator('[role=tablist][aria-label="Результаты"]').bounding_box()
   for selector in ('#settings','.counters','.progress-panel','.companies-panel'):
    self.assertLessEqual(tabs['y']+tabs['height'],p.locator(selector).bounding_box()['y']+1)
   self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
  p.locator('#view-history').click();self.assertFalse(p.locator('#settings').is_visible())
  p.locator('#view-console').click();self.assertTrue(p.locator('#console').is_visible());self.assertFalse(p.locator('#settings').is_visible());self.assertFalse(p.locator('.counters').is_visible());self.assertFalse(p.locator('.progress-panel').is_visible())
  p.locator('#view-companies').focus();p.keyboard.press('ArrowRight');self.assertEqual(p.locator('#view-history').get_attribute('aria-selected'),'true')
  self.assertEqual(self.errors,[]);self.assertEqual(self.writes,[])

 def test_open_filters_unlimited_bounds_and_restrained_motion(self):
  p=self.page;p.goto('http://testonly.invalid/')
  self.assertTrue(p.locator('#view-companies').inner_text().startswith('Поиск'))
  for prefix in ('','history-'):
   if prefix:p.locator('#view-history').click()
   for field in ('rating-max','reviews-max','branches-max'):
    node=p.locator('#'+prefix+field);self.assertEqual(node.input_value(),'');self.assertEqual(node.get_attribute('placeholder'),'Без лимита')
   self.assertIn('Филиалы',p.locator('label').filter(has=p.locator('#'+prefix+'branches-enabled')).inner_text())
  self.assertEqual(p.locator('#history-filter-panel').evaluate('e=>e.tagName'),'SECTION')
  self.assertTrue(p.locator('#history-filter-form').is_visible());self.assertEqual(p.locator('#history-filter-panel summary').count(),0)
  self.assertEqual(p.locator('.companies-panel').evaluate('e=>getComputedStyle(e).animationName'),'none')
  self.assertNotEqual(p.locator('.history-sort-toolbar').evaluate('e=>getComputedStyle(e).animationName'),'none')
  p.emulate_media(reduced_motion='reduce')
  self.assertEqual(p.locator('.history-sort-toolbar').evaluate('e=>getComputedStyle(e).animationName'),'none')
  p.locator('#history-rating-enabled').check();p.locator('#history-reviews-enabled').check()
  self.assertEqual(p.locator('#all-history-rows tr').count(),4)
  p.locator('#history-rating-max').fill('4.3');self.assertEqual(p.locator('#all-history-rows tr').count(),3)
  p.reload();p.locator('#view-history').click();self.assertEqual(p.locator('#history-rating-max').input_value(),'4.3')
  self.assertEqual(self.errors,[]);self.assertEqual(self.writes,[])

 def test_history_catalog_has_bounded_scroll_and_keeps_search_independent(self):
  p=self.page
  rows=[dict(key='org:'+str(i),org_id=str(i),name='TESTONLY '+str(i),category='Категория '+str(i),address='Москва, Тестовая, '+str(i),rating=4,reviews=5) for i in range(30)]
  self.page.route('**/api/jobs',lambda r:r.fulfill(json=[self.job|dict(status='completed',results=rows)]))
  p.goto('http://testonly.invalid/');p.locator('#view-history').click()
  self.assertEqual(p.locator('#history-frequent-niches button').count(),8)
  p.locator('#history-catalog-toggle').click()
  self.assertEqual(p.locator('#history-frequent-niches button').count(),30)
  self.assertEqual(p.locator('#history-frequent-niches').evaluate('e=>getComputedStyle(e).overflowY'),'auto')
  self.assertLessEqual(p.locator('#history-frequent-niches').bounding_box()['height'],482)
  p.locator('#history-frequent-niches button').first.click()
  self.assertEqual(p.locator('#history-selected-niches button').count(),1)
  p.locator('#view-companies').click();self.assertEqual(p.locator('#selected-niches button').count(),0)
  self.assertEqual(self.errors,[]);self.assertEqual(self.writes,[])

 def test_page_entry_motion_leaves_glass_stable(self):
  p=self.page
  p.route('**/api/account-connections/*/accounts',lambda r:r.fulfill(json={'accounts':[{'id':'testonly','name':'TESTONLY','phase':'disconnected'}]}))
  p.route('**/accounts/testonly/status',lambda r:r.fulfill(json={'id':'testonly','name':'TESTONLY','phase':'disconnected'}))
  p.goto('http://testonly.invalid/')
  p.locator('#view-console').click()
  self.assertNotEqual(p.locator('.console-head').evaluate('e=>getComputedStyle(e).animationName'),'none')
  p.locator('#sources-toggle').click();p.locator('#provider-google').click()
  self.assertNotEqual(p.locator('#provider-title').evaluate('e=>getComputedStyle(e).animationName'),'none')
  self.assertEqual(p.locator('#provider-placeholder').evaluate('e=>getComputedStyle(e).animationName'),'none')
  for route,content,glass in [('#/mailings','#mailings > .workspace-heading','#mailings .workspace-panel'),('#/connections?provider=telegram','#account-connections .aw-heading','#account-connections .aw-card'),('#/connections?provider=email','#account-connections .aw-heading','#account-connections .aw-card')]:
   p.goto('http://testonly.invalid/'+route)
   self.assertNotEqual(p.locator(content).evaluate('e=>getComputedStyle(e).animationName'),'none')
   self.assertEqual(p.locator(glass).first.evaluate('e=>getComputedStyle(e).animationName'),'none')
   p.emulate_media(reduced_motion='reduce');self.assertEqual(p.locator(content).evaluate('e=>getComputedStyle(e).animationName'),'none');p.emulate_media(reduced_motion='no-preference')
  self.assertEqual(self.errors,[]);self.assertEqual(self.writes,[])

 def test_brand_logo_follows_page_instead_of_leaking_yandex(self):
  p=self.page;p.goto('http://testonly.invalid/')
  yandex=p.locator('.brand h1 .source-logo').get_attribute('src')
  for provider in ('google','2gis','avito','telegram'):
   p.locator('#sources-toggle').click();p.locator('#provider-'+provider).click()
   self.assertNotEqual(p.locator('.brand h1 .source-logo').get_attribute('src'),yandex)
   self.assertEqual(p.locator('.brand h1 .source-logo').count(),1)
  for route,label in [('#/mailings','Рассылка'),('#/connections?provider=telegram','Telegram'),('#/connections?provider=whatsapp','WhatsApp'),('#/connections?provider=email','Почта')]:
   p.goto('http://testonly.invalid/'+route)
   self.assertEqual(p.locator('.brand h1').inner_text(),label)
   self.assertEqual(p.locator('.brand h1 .source-logo').count(),1)
   self.assertNotEqual(p.locator('.brand h1 .source-logo').get_attribute('src'),yandex,route)
  self.assertEqual(self.errors,[]);self.assertEqual(self.writes,[])

if __name__=='__main__':unittest.main()
