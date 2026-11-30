"""TESTONLY reuse already captured networks without widening niche or filters."""
import json,threading,unittest
import maps_reader as m
from test_network_seeds import branch
class NetworkHarvest(unittest.TestCase):
 def test_related_weak_point_and_branch_evidence_survive_another_network_page(self):
  a=branch(101,5,chain={'id':'TESTONLY-A'},title='TESTONLY Alpha');b=branch(102,5,chain={'id':'TESTONLY-B'},title='TESTONLY Bravo')
  weak=branch(203,4,chain={'id':'TESTONLY-B'});sibling=branch(204,5,chain={'id':'TESTONLY-B'})
  calls=[]
  def fetch(url):
   calls.append(url)
   if len(calls)==1:return json.dumps([a,b])
   if len(calls)==2:return json.dumps([a,weak,sibling])
   raise m.p.Unavailable('TESTONLY no more network requests should be needed')
  result=m.Reader(fetch=fetch,sheets=lambda:set()).run({'query':'цветы','city':'Москва','limit':1,'branches_min':3,'rating_max':4.2,'until_target':True,'smart_search':True},lambda _:None,threading.Event())
  self.assertEqual([r['key'] for r in result['results']],['org:203'])
  self.assertEqual(len(calls),2)
  self.assertEqual(result['results'][0]['branches_min'],3)
  self.assertEqual(result['results'][0]['evidence'][0]['url'],calls[1])
if __name__=='__main__':unittest.main()
