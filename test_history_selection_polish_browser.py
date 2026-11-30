"""TESTONLY history row interactions, footer copy, sizing and format placeholder."""
from test_history_workspace_browser import HistoryWorkspace
class HistorySelectionPolish(HistoryWorkspace):
 def test_stable_rows_states_and_footer_controls(self):
  p=self.page;p.emulate_media(reduced_motion='reduce');p.set_viewport_size({'width':1920,'height':1400});p.goto('http://testonly.invalid/');p.locator('#view-history').click()
  self.assertEqual(p.locator('.history-points-table th').nth(1).inner_text(),'Компания')
  self.assertEqual(p.locator('#history-export-format').input_value(),'');self.assertEqual(p.locator('#history-export-format option:checked').inner_text(),'Выбор формата')
  self.assertEqual(p.locator('label[for=history-export-format]').count(),0);self.assertEqual(p.locator('.history-dates h3').count(),0)
  p.evaluate('window.firstHistoryRow=document.querySelector("#all-history-rows tr")')
  p.locator('#history-select-all').click();self.assertTrue(p.evaluate('window.firstHistoryRow===document.querySelector("#all-history-rows tr")'))
  self.assertEqual(p.locator('#all-history-rows tr.is-selected').count(),4);self.assertTrue(p.locator('#history-export-download').is_disabled())
  p.locator('#history-export-format').select_option('xlsx');self.assertTrue(p.locator('#history-export-download').is_enabled());self.assertEqual(p.locator('#history-export-download').inner_text(),'Скачать')
  p.locator('#history-select-all').click();row=p.locator('#all-history-rows tr').first
  p.mouse.move(1,1);base=row.evaluate('n=>getComputedStyle(n).backgroundColor');row.hover();hover=row.evaluate('n=>getComputedStyle(n).backgroundColor');self.assertNotEqual(base,hover)
  row.locator('td').nth(2).click();self.assertIn('is-selected',row.get_attribute('class'));hover_selected=row.evaluate('n=>getComputedStyle(n).backgroundColor');p.mouse.move(1,1);selected=row.evaluate('n=>getComputedStyle(n).backgroundColor');self.assertNotEqual(selected,hover_selected);self.assertNotEqual(selected,base)
  row.locator('td').nth(2).click();self.assertNotIn('is-selected',row.get_attribute('class'))
  for width in (320,390,768,1440,1920):
   p.set_viewport_size({'width':width,'height':1400});self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
   for selector in ['#history-sort-by','#history-sort-direction','#history-select-all','#history-export-format','#history-export-download']:
    self.assertEqual(p.locator(selector).bounding_box()['height'],48)
  p.locator('#history-filter-panel').screenshot(path='C:/Users/coolf/AppData/Local/hermes/cache/scratch/history-selection-footer.png')
  self.assertEqual(self.errors,[]);self.assertEqual(self.writes,[])
