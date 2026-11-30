"""TESTONLY simple search UI: all HTTP intercepted, no live search/account writes."""
import unittest
import test_header_live_status_browser as fixture

class SimpleSearch(fixture.HeaderLiveStatus):
 def test_main_catalog_is_restored_and_broad_custom_query_stays_broad(self):
  self.job['status']='completed';p=self.page;posts=[]
  def start(r):
   if r.request.method=='POST':posts.append(r.request.post_data_json);return r.fulfill(status=409,json={'error':'TESTONLY intercepted'})
   r.fallback()
  p.route('**/api/jobs',start);p.goto('http://testonly.invalid/')
  p.evaluate("localStorage.setItem('repustar.simple.draft.v1',JSON.stringify({queries:['клиника флебологии'],city:'Москва',contact_filters_version:1}))")
  p.reload();self.assertEqual(p.locator('#selected-niches button').count(),1)
  p.locator('#clear-niches').click();p.locator('#query').fill('клиника');p.locator('#query').press('Enter')
  self.assertEqual(posts,[]);self.assertEqual(p.locator('#selected-niches button').inner_text(),'клиника ×')
  p.locator('#catalog-toggle').click();self.assertGreater(p.locator('#niche-presets [data-query]').count(),90)
  p.reload();self.assertEqual(p.locator('#selected-niches button').inner_text(),'клиника ×')
  with p.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/api/jobs')):p.locator('#start').click()
  self.assertEqual(posts[0]['settings']['queries'],['клиника'])
  self.assertEqual(self.errors,[]);self.assertEqual(self.writes,[])

 def test_history_frequent_niches_rank_real_jobs_and_do_not_change_main(self):
  self.job['status']='completed';p=self.page
  jobs=[self.job|dict(settings={'queries':[q],'city':'Москва'},id=c*32) for q,c in [('стоматология','a'),('клиника','b'),('клиника','c')]]
  p.route('**/api/jobs',lambda r:r.fulfill(json=jobs));p.goto('http://testonly.invalid/')
  p.locator('#query').fill('мебель');p.locator('#query-add').click()
  p.locator('#view-history').click();p.locator('#history-filter-panel summary').click()
  chips=p.locator('#history-frequent-niches [data-history-query]');self.assertEqual(chips.count(),2)
  self.assertEqual(chips.first.get_attribute('data-history-query'),'клиника');self.assertEqual(chips.first.get_attribute('data-use-count'),'2')
  chips.first.click();self.assertEqual(p.locator('#history-query').input_value(),'клиника')
  self.assertEqual(p.locator('#selected-niches button').inner_text(),'мебель ×')
  self.assertEqual(chips.first.get_attribute('aria-pressed'),'true')
  chips.first.click();self.assertEqual(p.locator('#history-query').input_value(),'')
  for w in (320,390,768,1440):
   p.set_viewport_size({'width':w,'height':1000});self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
  self.assertEqual(self.errors,[]);self.assertEqual(self.writes,[])

 def test_history_search_is_live_and_broad(self):
  self.job['status']='completed'
  self.job['results']=[dict(key='org:'+str(i),name=name,category=category,address='Москва, улица Тестовая, 1',rating=4,reviews=5) for i,(name,category) in enumerate([('TESTONLY Альфа','Медицинский центр'),('TESTONLY Улыбка','Стоматологическая клиника'),('TESTONLY Лазер','Офтальмологическая клиника'),('TESTONLY Диагност','Диагностический центр'),('TESTONLY Мебель','Мебельный магазин')],1)]
  p=self.page;p.goto('http://testonly.invalid/');p.locator('#view-history').click();p.locator('#history-filter-panel summary').click()
  self.assertEqual(p.locator('#all-history-rows tr').count(),5)
  self.assertEqual(p.locator('#history-query-add').count(),0)
  p.locator('#history-query').fill('клиника');p.wait_for_function('()=>document.querySelectorAll("#all-history-rows tr").length===4')
  self.assertEqual(p.locator('#query').input_value(),'')
  self.assertNotIn('TESTONLY Мебель',p.locator('#all-history-rows').inner_text())
  p.locator('#history-query').fill('клиники');p.wait_for_timeout(250);self.assertEqual(p.locator('#all-history-rows tr').count(),4)
  p.locator('#history-query').fill('стоматология');p.wait_for_function('()=>document.querySelectorAll("#all-history-rows tr").length===1');self.assertIn('Улыбка',p.locator('#all-history-rows').inner_text())
  p.locator('#history-query').fill('альфа');p.wait_for_function('()=>document.querySelector("#all-history-rows").textContent.includes("Альфа")');self.assertEqual(p.locator('#all-history-rows tr').count(),1)
  p.reload();p.locator('#view-history').click();p.locator('#history-filter-panel summary').click()
  self.assertEqual(p.locator('#history-query').input_value(),'альфа');self.assertEqual(p.locator('#all-history-rows tr').count(),1)
  p.locator('#history-query').fill('');p.wait_for_function('()=>document.querySelectorAll("#all-history-rows tr").length===5')
  self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])

if __name__=='__main__':unittest.main()
