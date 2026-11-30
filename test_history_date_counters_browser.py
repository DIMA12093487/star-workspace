"""TESTONLY footer redesign: real bindings, intercepted reads, no production writes."""
from test_history_workspace_browser import HistoryWorkspace
class FooterDateCounters(HistoryWorkspace):
 def test_date_counters_and_matching_red_export(self):
  p=self.page;p.emulate_media(reduced_motion='reduce');p.set_viewport_size({'width':1920,'height':1400});p.goto('http://testonly.invalid/');p.locator('#view-history').click()
  footer=p.locator('#history-actions').bounding_box();date=p.locator('.history-dates').bounding_box();sort=p.locator('.history-sort-toolbar').bounding_box()
  self.assertGreater(date['y'],footer['y']);self.assertLess(abs(date['x']-sort['x']),1);self.assertLess(abs(date['width']-sort['width']),1)
  direction=p.locator('#history-sort-direction').bounding_box();self.assertLess(abs(date['x']+date['width']-direction['x']-direction['width']),1)
  selected=p.locator('#history-selected-count').bounding_box();available=p.locator('.history-available').bounding_box();self.assertLess(selected['y']+selected['height'],available['y'])
  self.assertLess(abs(selected['width']-available['width']),1);self.assertGreaterEqual(available['height'],44)
  self.assertEqual(p.locator('#history-filter-count').inner_text(),'4/4');p.locator('#history-select-all').click();self.assertEqual(p.locator('#history-selected-number').inner_text(),'4')
  p.locator('#history-date-from').fill('2099-01-01');p.wait_for_function('()=>document.querySelector("#history-filter-count").textContent==="0/4"')
  self.assertEqual(p.locator('#history-selected-number').inner_text(),'0')
  p.locator('#history-reset-filters').click();self.assertEqual(p.locator('#history-date-from').input_value(),'');self.assertEqual(p.locator('#history-filter-count').inner_text(),'4/4')
  p.locator('#history-select-all').click()
  fmt=p.locator('#history-export-format').bounding_box();btn=p.locator('#history-export-download').bounding_box()
  for prop in ('width','height'):self.assertLess(abs(fmt[prop]-btn[prop]),1)
  self.assertEqual(p.locator('#history-export-download').evaluate('n=>getComputedStyle(n).backgroundImage'),p.locator('#start').evaluate('n=>getComputedStyle(n).backgroundImage'))
  self.assertEqual(p.locator('#history-export-download svg.download-icon').count(),1)
  for width in (320,390,768,1280,1440,1920):
   p.set_viewport_size({'width':width,'height':1400});self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
  p.set_viewport_size({'width':1920,'height':1400});p.locator('#history-filter-panel').screenshot(path='C:/Users/coolf/AppData/Local/hermes/cache/scratch/history-date-counters-fixture.png')
  self.assertEqual(self.errors,[]);self.assertEqual(self.writes,[])
