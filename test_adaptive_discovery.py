"""Offline TESTONLY request-count/selection regression; no network or Store."""
import json, threading, unittest
from urllib.parse import quote
from test_maps_reader import row
import maps_reader as m

class AdaptiveDiscoveryTests(unittest.TestCase):
 def settings(self):
  return dict(query='cold',queries=['cold','warm'],city='Москва',limit=3,ranges_mode=True,until_target=True,finish_target=True,budget_seconds=10,rating_max=4,branches_enabled=False,reviews_enabled=False,site_enabled=False)
 def fixture(self):
  root='https://yandex.ru/maps/213/moscow/search/'
  cold=root+quote('cold Москва',safe='')+'/'
  warm=root+quote('warm Москва',safe='')+'/'
  pages={cold:json.dumps([row('101')|{'fullAddress':'Москва, TESTONLY'}])+'<a href="?page=2">2</a>',warm:json.dumps([row('201')|{'fullAddress':'Москва, TESTONLY','ratingData':{'ratingValue':3.5,'reviewCount':20}}])+'<a href="?page=2">2</a>',cold+'?page=2':json.dumps([row('102')|{'fullAddress':'Москва, TESTONLY'}]),warm+'?page=2':json.dumps([row(str(n))|{'fullAddress':'Москва, TESTONLY','ratingData':{'ratingValue':3.5,'reviewCount':20}} for n in (202,203)])}
  return cold,warm,pages
 def test_observed_yield_reaches_target_with_three_not_four_requests(self):
  cold,warm,pages=self.fixture(); calls=[]
  def fetch(url):calls.append(url);return pages[url]
  out=m.Reader(fetch=fetch,sheets=lambda:set()).run(self.settings(),lambda _:None,threading.Event())
  self.assertEqual(out['status'],'completed')
  self.assertEqual(calls,[cold,warm,warm+'?page=2'])
  self.assertEqual([r['key'] for r in out['results']],['org:201','org:202','org:203'])

 def test_cancel_resume_has_identical_source_order_and_ids(self):
  cold,warm,pages=self.fixture();calls=[];event=threading.Event()
  def fetch(url):calls.append(url);return pages[url]
  def emit(v):
   if len(v['results'])==1:event.set()
  reader=m.Reader(fetch=fetch,sheets=lambda:set())
  first=reader.run(self.settings(),emit,event)
  self.assertEqual(first['status'],'cancelled')
  event.clear()
  out=reader.run(self.settings(),lambda _:None,event,resume=json.loads(json.dumps(first['checkpoint'])))
  self.assertEqual(calls,[cold,warm,warm+'?page=2'])
  self.assertEqual([r['key'] for r in out['results']],['org:201','org:202','org:203'])
 def test_priority_preserves_all_roots_and_fallback_urls(self):
  from adaptive_discovery import prioritize_frontier
  pending=[('https://yandex.ru/maps/search/a/?page=2',{'strategy':'observed_pagination'},'a'),('https://yandex.ru/maps/search/b/',None,'b'),('https://yandex.ru/maps/search/a/street/',{'refinement':'TESTONLY'},'a')]
  original=sorted(x[0] for x in pending)
  prioritize_frontier(pending,[],[])
  self.assertIsNone(pending[0][1])
  self.assertEqual(sorted(x[0] for x in pending),original)
  pending.pop(0);prioritize_frontier(pending,[],[])
  self.assertEqual(pending[0][1]['strategy'],'observed_pagination')
  pending.pop(0);prioritize_frontier(pending,[],[])
  self.assertEqual(pending[0][1]['refinement'],'TESTONLY')
 def test_every_fourth_extension_explores_oldest_even_with_zero_yield(self):
  from adaptive_discovery import prioritize_frontier
  pending=[('https://yandex.ru/maps/search/cold/?page=2',{'strategy':'observed_pagination'},'cold'),('https://yandex.ru/maps/search/warm/?page=8',{'strategy':'observed_pagination'},'warm')]
  reports=[dict(url='https://yandex.ru/maps/search/warm/?page='+str(n),seed={'strategy':'observed_pagination'},query_niche='warm',status='parsed',observed=10,new_candidates=10) for n in (2,3,4)]
  accepted=[{'evidence':[{'url':r['url']}]} for r in reports]
  prioritize_frontier(pending,reports,accepted)
  self.assertEqual(pending[0][2],'cold')

if __name__=='__main__':unittest.main()
