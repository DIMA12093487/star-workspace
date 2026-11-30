"""TESTONLY liquid-glass sidebar; intercepted APIs, no search/auth writes."""
import unittest
import test_header_live_status_browser as fixture

class LiquidGlassSidebar(fixture.HeaderLiveStatus):
 def test_sidebar_and_glass_are_shared_by_every_page(self):
  p=self.page
  for route in ['', '#/mailings', '#/connections']:
   with self.subTest(route=route):
    p.set_viewport_size({'width':1440,'height':1000});p.goto('http://testonly.invalid/'+route)
    p.wait_for_function("()=>document.getElementById('whatsapp-header-state')?.dataset.phase==='connected'")
    nav=p.locator('#workspace-sidebar');self.assertTrue(nav.is_visible())
    self.assertEqual(nav.locator('details').count(),3)
    self.assertEqual(nav.locator('#header-connections-summary').count(),1)
    box=nav.bounding_box();body=p.locator('#yandex-screen' if not route else '#mailings .workspace-heading' if 'mailings' in route else '#account-connections .workspace-heading').bounding_box()
    self.assertLessEqual(box['x']+box['width'],body['x'])
    statuses=p.locator('#header-connections-summary').bounding_box()
    self.assertGreater(statuses['y'],box['y']+box['height']-200)
    self.assertNotEqual(nav.evaluate('e=>getComputedStyle(e).backdropFilter'),'none')
    for width in [1024,768,390,320]:
     p.set_viewport_size({'width':width,'height':1000})
     p.locator('#connections-toggle').click();self.assertTrue(p.locator('#whatsapp-account-connect').is_visible())
     self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
     p.locator('#connections-toggle').press('Escape')
    p.emulate_media(reduced_motion='reduce')
    self.assertEqual(p.locator('#workspace-sidebar').evaluate('e=>getComputedStyle(e).animationName'),'none')
    p.emulate_media(reduced_motion='no-preference')
  self.assertEqual(self.writes,[]);self.assertEqual(self.errors,[])

if __name__=='__main__':unittest.main()
