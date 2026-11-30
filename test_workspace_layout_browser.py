"""TESTONLY: centered workspace, vertical search flow and stable tab compositing."""
import unittest
import test_header_live_status_browser as fixture

class WorkspaceLayout(fixture.HeaderLiveStatus):
 def test_vertical_order_centering_and_brand(self):
  p=self.page;p.goto('http://testonly.invalid/');p.wait_for_timeout(650)
  self.assertEqual(p.locator('.sidebar-heading strong').inner_text(),'Star WorkSpace')
  self.assertEqual(p.locator('.brand h1').inner_text(),'Я. Карты Парсер')
  self.assertNotIn('Star Parser 26.3',p.title())
  self.assertTrue(p.locator('#view-history').inner_text().startswith('История '))
  for width in [2560,1920,1440,1024,768,390,320]:
   p.set_viewport_size({'width':width,'height':1000});p.wait_for_timeout(60)
   boxes=[p.locator(s).bounding_box() for s in ['#settings','.counters','.progress-panel','.companies-panel']]
   for a,b in zip(boxes,boxes[1:]):self.assertLessEqual(a['y']+a['height'],b['y']+1)
   for box in boxes:
    left=272 if width>900 else 0
    self.assertAlmostEqual(box['x']+box['width']/2,(width+left)/2,delta=2)
   self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
  self.assertEqual(self.writes,[])

 def test_history_filters_share_search_surfaces(self):
  p=self.page;p.goto('http://testonly.invalid/');p.locator('#view-history').click();p.locator('#history-filter-panel summary').click()
  for pair in [('business-filters','history-business-filters'),('contact-filters','history-contact-filters')]:
   styles=[p.locator('#'+s).evaluate("e=>{let c=getComputedStyle(e);return [c.background,c.border,c.borderRadius,c.padding,c.gap]}") for s in pair]
   self.assertEqual(*styles)
  p.locator('#history-rating-enabled').check();p.locator('#history-rating-max').fill('4.1')
  self.assertEqual(p.locator('#rating-max').input_value(),'4.3')
  self.assertEqual(self.writes,[])

 def test_switching_tabs_has_no_animated_glass_ancestor(self):
  p=self.page;p.goto('http://testonly.invalid/');p.wait_for_timeout(650)
  for name,selector in [('history','#all-history'),('console','#console'),('companies','#companies')]*3:
   p.locator('#view-'+name).click()
   result=p.locator(selector).evaluate("""e=>{let states=[];for(let n=e;n&&n!==document.body;n=n.parentElement){let c=getComputedStyle(n);states.push({id:n.id,animation:c.animationName,transform:c.transform,opacity:c.opacity})}return states}""")
   for state in result:
    self.assertEqual(state['animation'],'none',state)
    self.assertEqual(state['transform'],'none',state)
    self.assertEqual(state['opacity'],'1',state)
  self.assertEqual(self.errors,[]);self.assertEqual(self.writes,[])

if __name__=='__main__':unittest.main()
