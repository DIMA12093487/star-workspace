"""TESTONLY intercepted HTTP: history footer layout and preserved controls."""
import unittest
import test_history_workspace_browser as fixture

class HistoryFooter(fixture.HistoryWorkspace):
 def setUp(self):
  super().setUp()
  def brand(r):
   path=fixture.ROOT/'web'/r.request.url.rsplit('/',1)[-1]
   mime={'.svg':'image/svg+xml','.png':'image/png','.ico':'image/x-icon'}.get(path.suffix,'application/octet-stream')
   r.fulfill(body=path.read_bytes(),content_type=mime)
  self.page.route('**/brand-*',brand)
 # Run this module by exact methods, not inherited tests.
 def test_source_summary_only_has_heading_and_chevron(self):
  p=self.history()
  self.assertEqual(p.locator('#sources-toggle').inner_text(),'Источники')
  self.assertFalse(p.locator('#source-current').is_visible())
  p.locator('#sources-toggle').click();p.locator('#provider-google').click()
  self.assertEqual(p.locator('#sources-toggle').inner_text(),'Источники')
  self.assertEqual(p.locator('#provider-tabs .source-logo').count(),5)
  self.assertEqual(self.errors,[]);self.assertEqual(self.writes,[])

 def test_history_has_one_flat_filter_grid_and_bottom_action_footer(self):
  p=self.history();footer=p.locator('#history-actions')
  self.assertEqual(footer.count(),1,'History needs one bottom actions footer')
  ids=['history-sort-by','history-sort-direction','history-select-all','history-selected-count','history-export-format','history-export-download','google-auth-connect','history-filter-count']
  for id in ids:
   self.assertEqual(p.locator('#'+id).count(),1)
   self.assertEqual(footer.locator('#'+id).count(),1)
  self.assertEqual(p.locator('#history-filter-count').inner_text(),'4')
  self.assertIn('Доступно 4',footer.inner_text())
  self.assertEqual(p.locator('#history-selected-count').inner_text(),'Выбрано: 0')
  p.locator('#history-select-all').click();self.assertEqual(p.locator('#history-selected-count').inner_text(),'Выбрано: 4')
  p.locator('#history-query').fill('Стоматология')
  p.wait_for_function('()=>document.getElementById("history-filter-count").textContent==="2"')
  self.assertEqual(p.locator('#history-selected-count').inner_text(),'Выбрано: 2')
  p.locator('#history-reset-filters').click()
  p.locator('#history-export-format').select_option('google')
  self.assertTrue(footer.locator('#google-auth-connect').is_visible())
  self.assertTrue(p.locator('#history-export-format').evaluate('e=>e.nextElementSibling.id==="google-auth-connect"'))
  for width in (320,390,768,1440,1920):
   p.set_viewport_size({'width':width,'height':1000})
   self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),width)
   fb=footer.bounding_box()
   for sel in ('#history-date-to','#history-business-filters','#history-contact-filters','#history-reset-filters'):
    b=p.locator(sel).bounding_box();self.assertLessEqual(b['y']+b['height'],fb['y']+1,(width,sel))
   for id in ids:
    b=p.locator('#'+id).bounding_box()
    self.assertGreaterEqual(b['x'],fb['x']-1,(width,id));self.assertLessEqual(b['x']+b['width'],fb['x']+fb['width']+1,(width,id))
   self.assertEqual(p.locator('#history-filter-panel').evaluate('e=>getComputedStyle(e).borderTopWidth'),'0px')
   p.screenshot(path=str(__import__('pathlib').Path(__file__).parent/'evidence'/f'TESTONLY-history-footer-{width}.png'),full_page=True)
  border=footer.evaluate('e=>{let c=getComputedStyle(e);return [c.borderTopWidth,c.borderTopStyle,c.borderTopColor]}')
  self.assertEqual(border,p.locator('#settings .search-actions').evaluate('e=>{let c=getComputedStyle(e);return [c.borderTopWidth,c.borderTopStyle,c.borderTopColor]}'))
  p.locator('#history-export-format').select_option('csv');self.assertFalse(p.locator('#google-auth-connect').is_visible())
  self.assertEqual(self.errors,[]);self.assertEqual(self.writes,[])

if __name__=='__main__':unittest.main()
