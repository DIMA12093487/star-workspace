"""TESTONLY exact unique reviewed count, accepted count, elapsed and mean rate."""
import json,threading,unittest
import maps_reader as m
from test_maps_reader import row
class Statistics(unittest.TestCase):
 def test_reviewed_not_discovered_and_final_clock_and_rate_are_frozen(self):
  now=[0.0];updates=[]
  def fetch(url):now[0]=2.;return json.dumps([row('101')|{'ratingData':{'ratingValue':3,'reviewCount':2}},row('102'),row('103')])
  result=m.Reader(fetch=fetch,sheets=lambda:set(),clock=lambda:now[0]).run({'query':'цветы','city':'Москва','limit':1,'rating_max':4.3,'until_target':True,'smart_search':True},updates.append,threading.Event())
  self.assertEqual(result['progress']['candidates'],3)
  self.assertEqual(result['progress']['reviewed'],1)
  self.assertEqual(result['progress']['accepted'],1)
  self.assertEqual(result['progress']['elapsed_seconds'],2.)
  self.assertEqual(result['progress']['candidates_per_second'],.5)
  now[0]=100.;self.assertEqual(result['progress']['elapsed_seconds'],2.)
  self.assertEqual(updates[-1]['progress']['reviewed'],1)
 def test_zero_time_has_no_infinite_rate(self):
  r=m.Reader(fetch=lambda _:json.dumps([row()]),sheets=lambda:set(),clock=lambda:0).run({'query':'цветы','city':'Москва','limit':1},lambda _:None,threading.Event())
  self.assertEqual(r['progress']['reviewed'],1);self.assertEqual(r['progress']['candidates_per_second'],0)
if __name__=='__main__':unittest.main()
