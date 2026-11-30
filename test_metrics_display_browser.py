"""Fully intercepted fixtures: no live application writes or external requests."""
import copy
from playwright.sync_api import expect
from test_selected_contact_refresh_browser import SelectedContactRefreshBrowser,JOB
class MetricsDisplayBrowser(SelectedContactRefreshBrowser):
 def test_explicit_reviews_are_not_hidden_by_missing_rating(self):
  job=copy.deepcopy(JOB)
  job['results'][0].update(rating=0,reviews=0)
  job['results'][1].update(rating=None,reviews=29)
  job['results'][2].update(rating=None,reviews=None)
  self.jobs=[job]
  for view in ('','/history'):
   self.p.goto('http://selected-refresh.test/yandex-maps-parser'+view)
   table=self.p.locator('#all-history-rows' if view else '#rows')
   first=table.locator('tr').filter(has=self.p.get_by_role('button',name='Тестовая компания',exact=True))
   expect(first.locator('.rating-cell')).to_contain_text('Отзывов: 0')
   expect(first.locator('.rating-cell')).to_contain_text('Нет рейтинга')
   first.locator('button.company-name').click()
   expect(self.p.locator('#details-body')).to_contain_text('Отзывов: 0')
   self.p.locator('#details-close').click()
   expect(table.locator('tr').filter(has=self.p.get_by_role('button',name='Вторая',exact=True)).locator('.rating-cell')).to_contain_text('Отзывов: 29')
  self.assertEqual(self.posts,[])

 def test_all_ratings_and_branch_counts_in_results_history_and_modal(self):
  job=copy.deepcopy(JOB);job['settings']['rating_max']=4.3;job['settings']['rating_enabled']=True
  row=job['results'][0];row.update(org_id='1001',maps_url='https://yandex.ru/maps/org/1001/',rating=None,reviews=29,chain_id='99',branch_scope='city',status='open',currentWorkingStatus={'isOpenNow':False,'text':'Закрыто до понедельника'},evidence=[{'kind':'org_identity_from_ssr','url':'https://yandex.ru/maps/org/1001/','checked_at':'2026-11-13T12:00:00Z'}],branch_evidence=[dict(org_id='1004',chain_id='99',maps_url='https://yandex.ru/maps/org/1004/',address='Москва, Тестовая, 4',rating=4.8,reviews=10,status='open',source_url='https://yandex.ru/maps/213/moscow/search/TESTONLY/',checked_at='2026-11-13T12:00:00Z')])
  self.jobs=[job]
  for view in ('','/history'):
   self.p.goto('http://selected-refresh.test/yandex-maps-parser'+view)
   table=self.p.locator('#all-history-rows' if view else '#rows');expect(table.locator('tr')).to_have_count(3)
   first=table.locator('tr').filter(has=self.p.get_by_role('button',name='Тестовая компания',exact=True))
   expect(first.locator('.branches-cell .branch-count')).to_have_text('Найдено 2')
   expect(first.locator('.rating-cell')).to_contain_text('4,8')
   expect(first.locator('.rating-cell')).to_contain_text('Нет рейтинга')
   expect(first.locator('.rating-cell')).to_contain_text('Отзывов: 29')
   first.locator('button.company-name').click()
   expect(self.p.locator('#details-body')).to_contain_text('Филиалы: Найдено 2')
   expect(self.p.locator('#details-body .point-ratings-details')).to_contain_text('4,8')
   expect(self.p.locator('#details-body')).to_contain_text('Отзывов: 29')
   self.p.locator('#details-close').click()
  self.assertEqual(self.posts,[])
 def test_2gis_exact_requested_caption_everywhere(self):
  job=copy.deepcopy(JOB);job['kind']='dgis'
  for i,row in enumerate(job['results']):
   row.update(source='2gis',key='2gis:'+str(i+1),firm_id=str(i+1),maps_url='https://2gis.ru/moscow/firm/'+str(i+1))
  job['results'][0]['branches_total']=13
  self.jobs=[job]
  for view in ('','/history'):
   self.p.goto('http://selected-refresh.test/2gis-parser'+view)
   table=self.p.locator('#all-history-rows' if view else '#rows');expect(table.locator('tr')).to_have_count(3)
   expect(table.locator('.branch-count')).to_have_count(3)
   self.assertEqual(sorted(table.locator('.branch-count').all_inner_texts()),sorted(['Найдено 13','Найдено 1','Найдено 1']))
   table.get_by_role('button',name='Тестовая компания',exact=True).click()
   expect(self.p.locator('#details-body')).to_contain_text('Филиалы: Найдено 13')
   expect(self.p.locator('#details-body')).not_to_contain_text('по городу неизвестно')
   self.p.locator('#details-close').click()
  self.assertEqual(self.posts,[])
