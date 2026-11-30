"""TESTONLY compatibility of legacy loose API plus strict modern verification."""
import json,threading,unittest
import maps_reader as m
from test_maps_reader import row
class RatingBoundaries(unittest.TestCase):
 def test_legacy_nonranges_unchanged_no_detail_for_unknown(self):
  calls=[]
  def fetch(url):calls.append(url);return json.dumps([row('101')|{'ratingData':{}}])
  r=m.Reader(fetch=fetch,sheets=lambda:set()).run({'query':'цветы','city':'Москва','limit':10,'ranges_mode':False},lambda _:None,threading.Event())
  self.assertEqual(len(r['results']),1);self.assertEqual(len(calls),1)
 def test_unavailable_detail_rejects_only_that_candidate(self):
  calls=[]
  def fetch(url):
   calls.append(url)
   if '/org/' in url:raise m.p.Unavailable('TESTONLY absent detail')
   return json.dumps([row('101')|{'ratingData':{'ratingValue':0,'reviewCount':0}},row('102')|{'ratingData':{'ratingValue':3.8,'reviewCount':12}}])
  r=m.Reader(fetch=fetch,sheets=lambda:set()).run({'query':'цветы','city':'Москва','limit':1,'ranges_mode':True,'rating_max':4.1,'reviews_enabled':False,'branches_enabled':False},lambda _:None,threading.Event())
  self.assertEqual([v['key'] for v in r['results']],['org:102']);self.assertEqual(r['summary']['rejection_counts'].get('rating_unverified'),1)
if __name__=='__main__':unittest.main()
