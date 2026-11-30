"""TESTONLY intercepted UI: no searches or external requests."""
from test_history_workspace_browser import HistoryWorkspace

class CitySuggestions(HistoryWorkspace):
 def test_full_catalog_and_small_cities(self):
  p=self.page;p.goto('http://testonly.invalid/')
  for tab,field in [('#view-companies','city'),('#view-history','history-city')]:
   p.locator(tab).click();i=p.locator('#'+field);i.fill('');i.focus();menu=p.locator('#'+field+'-suggestions')
   names=menu.locator('button').all_text_contents();self.assertEqual(len(names),1112);self.assertEqual(len(set(names)),1112)
   for city in ['Анадырь','Гаджиево','Певек','Кудрово','Колтуши','Ачхой-Мартан','Олёкминск','Ленинск-Кузнецкий','Ясный']:
    self.assertIn(city,names);i.fill(city);menu.get_by_role('option',name=city,exact=True).click();self.assertEqual(i.input_value(),city)
   i.fill('олек');self.assertIn('Олёкминск',menu.locator('button').all_text_contents())
   i.fill('крас');self.assertGreater(menu.locator('button').count(),8)
   for unused in range(12):i.press('ArrowDown')
   active=i.get_attribute('aria-activedescendant');self.assertTrue(p.locator('#'+active).evaluate('n=>{const r=n.getBoundingClientRect(),m=n.parentElement.getBoundingClientRect();return r.top>=m.top&&r.bottom<=m.bottom}'))
  self.assertEqual(self.errors,[]);self.assertEqual(self.writes,[])
 def test_autocomplete_mouse_keyboard_and_scope(self):
  p=self.page;p.goto('http://testonly.invalid/')
  for tab,field in [('#view-companies','city'),('#view-history','history-city')]:
   p.locator(tab).click();i=p.locator('#'+field);i.fill('моск')
   menu=p.locator('#'+field+'-suggestions');self.assertTrue(menu.is_visible())
   self.assertEqual(menu.locator('button').all_text_contents()[:2],['Москва','Москва и МО'])
   self.assertIn('Московский',menu.locator('button').all_text_contents())
   i.press('ArrowDown');i.press('ArrowDown');i.press('Enter');self.assertEqual(i.input_value(),'Москва и МО');self.assertFalse(menu.is_visible())
   i.fill('Моск');menu.get_by_role('option',name='Москва',exact=True).click();self.assertEqual(i.input_value(),'Москва');self.assertFalse(menu.is_visible())
   i.fill('Каз');self.assertEqual(menu.locator('button').all_text_contents(),['Казань']);i.press('Escape');self.assertFalse(menu.is_visible())
   i.fill('Произвольный город');self.assertFalse(menu.is_visible());self.assertEqual(i.input_value(),'Произвольный город')
  values=p.evaluate("""()=>['Москва','Москва и МО'].map(city=>{const s=SimpleParser.buildSettings({...SimpleParser.defaults,city,queries:['Мебель']});return {city:s.city,region:s.include_moscow_region}})""")
  self.assertEqual(values,[dict(city='Москва',region=False),dict(city='Москва',region=True)])
  self.assertEqual(self.errors,[]);self.assertEqual(self.writes,[])
