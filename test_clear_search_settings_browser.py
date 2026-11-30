"""TESTONLY: empty search reset, independent history checkbox, zero writes."""
from test_history_workspace_browser import HistoryWorkspace
class ClearSearchSettings(HistoryWorkspace):
 def test_reset_is_empty_and_persists_without_touching_history(self):
  p=self.page;p.goto('http://testonly.invalid/');p.locator('#city').fill('Казань');p.locator('#limit').fill('50');p.locator('#query').fill('Мебель')
  p.locator('#site-enabled').check();p.locator('#telegram-required').check()
  p.locator('#view-history').click();p.locator('#history-city').fill('Москва');p.locator('#view-companies').click()
  p.locator('#reset-filters').click()
  p.wait_for_function('()=>document.querySelector("#city").value===""')
  self.assertEqual(p.locator('#settings input:checked').count(),0)
  for n in p.locator('#settings input').all():self.assertEqual(n.input_value(), 'on' if n.get_attribute('type')=='checkbox' else '')
  self.assertEqual(p.locator('#selected-niches button').count(),0)
  p.reload();self.assertEqual(p.locator('#city').input_value(),'');self.assertEqual(p.locator('#limit').input_value(),'');self.assertEqual(p.locator('#settings input:checked').count(),0)
  p.locator('#query').fill('Автосервис');p.locator('#query-add').click();self.assertEqual(p.locator('#selected-niches button').count(),1)
  p.locator('#city').fill('Казань');p.locator('#limit').fill('10')
  p.locator('#view-history').click();self.assertEqual(p.locator('#history-city').input_value(),'Москва')
  self.assertEqual(self.errors,[]);self.assertEqual(self.writes,[])
 def test_history_unrated_can_be_toggled_with_rating_off(self):
  p=self.page;p.goto('http://testonly.invalid/');p.locator('#view-history').click()
  self.assertFalse(p.locator('#history-rating-enabled').is_checked());self.assertTrue(p.locator('#history-include-unrated').is_enabled())
  p.locator('#history-include-unrated').check();self.assertTrue(p.locator('#history-include-unrated').is_checked());self.assertFalse(p.locator('#history-rating-enabled').is_checked())
  p.reload();p.locator('#view-history').click();self.assertTrue(p.locator('#history-include-unrated').is_checked());self.assertTrue(p.locator('#history-include-unrated').is_enabled())
  p.locator('#history-rating-enabled').check();p.locator('#history-rating-enabled').uncheck();p.locator('#history-include-unrated').uncheck();self.assertTrue(p.locator('#history-include-unrated').is_enabled())
  self.assertEqual(self.errors,[]);self.assertEqual(self.writes,[])
