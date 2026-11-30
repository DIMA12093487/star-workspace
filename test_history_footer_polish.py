"""TESTONLY visual footer contract, without production writes."""
from test_history_workspace_browser import HistoryWorkspace
class FooterPolish(HistoryWorkspace):
 def test_footer_is_flat_aligned_and_count_is_fraction(self):
  p=self.page;p.emulate_media(reduced_motion='reduce');p.goto('http://testonly.invalid/');p.locator('#view-history').click()
  self.assertEqual(p.locator('#history-filter-count').inner_text(),'4/4')
  sizes=p.evaluate('''()=>[getComputedStyle(document.querySelector('#history-filter-heading')).fontSize,getComputedStyle(document.querySelector('#settings .search-title')).fontSize]''')
  self.assertEqual(sizes[0],sizes[1])
  ordered=['#history-query','#history-frequent-niches','#history-city','#history-date-from']
  ys=[p.locator(s).bounding_box()['y'] for s in ordered];self.assertEqual(ys,sorted(ys))
  p.locator('#history-export-format').select_option('google')
  self.assertGreaterEqual(p.locator('#history-export-format').bounding_box()['width'],160)
  self.assertLess(p.locator('.history-sort-toolbar').bounding_box()['x'],p.locator('#history-select-all').bounding_box()['x'])
  p.locator('#history-export-format').select_option('xlsx')
  for width in (320,390,768,1440,1920):
   p.set_viewport_size({'width':width,'height':1100})
   self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
   style=p.locator('.history-selection-toolbar').evaluate('n=>{const s=getComputedStyle(n);return [s.display,s.backgroundColor,s.borderBottomWidth]}')
   self.assertIn(style[0],['flex','grid']);self.assertEqual(style[1:],['rgba(0, 0, 0, 0)','0px'])
   if width>=1920:
    boxes=[p.locator(s).bounding_box() for s in ['#history-export-format','#history-export-download']]
    self.assertLess(abs(boxes[0]['x']-boxes[1]['x']),2)
    self.assertLess(abs(boxes[0]['width']-boxes[1]['width']),2)
    self.assertLess(abs(boxes[0]['height']-boxes[1]['height']),2)
  p.locator('#history-query').fill('Мебель');p.wait_for_function('()=>document.querySelector("#history-filter-count").textContent==="1/4"')
  self.assertEqual(self.errors,[]);self.assertEqual(self.writes,[])
 def test_headers_reset_and_divider_baselines_match(self):
  p=self.page;p.emulate_media(reduced_motion='reduce');p.goto('http://testonly.invalid/')
  for width in (1440,1920):
   p.set_viewport_size({'width':width,'height':1400});p.locator('#view-companies').click()
   search=p.locator('.search-actions').bounding_box()['y']
   h=p.locator('#settings .search-title').bounding_box();r=p.locator('#reset-filters').bounding_box()
   self.assertLess(abs(h['y']+h['height']/2-r['y']-r['height']/2),2)
   p.locator('#view-history').click();self.assertLess(abs(search-p.locator('#history-actions').bounding_box()['y']),2)
   footer=p.locator('#history-actions').bounding_box();badge=p.locator('.history-available').bounding_box()
   self.assertLess(abs(footer['x']+footer['width']/2-badge['x']-badge['width']/2),2)
   h=p.locator('#history-filter-heading').bounding_box();r=p.locator('#history-reset-filters').bounding_box()
   self.assertLess(abs(h['y']+h['height']/2-r['y']-r['height']/2),2)
  p.locator('#history-query').fill('Мебель');p.locator('#history-reset-filters').click();self.assertEqual(p.locator('#history-query').input_value(),'')
  self.assertEqual(self.errors,[]);self.assertEqual(self.writes,[])
