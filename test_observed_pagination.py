"""TESTONLY observed pagination must reach actual rows, not stop at page one."""
import json,threading,unittest
import maps_reader as m
from test_maps_reader import row
class ObservedPagination(unittest.TestCase):
 def test_later_public_page_supplies_match_without_invented_streets(self):
  calls=[]
  first=row('101')|{'fullAddress':'Москва, TESTONLY','ratingData':{'ratingValue':4.9,'reviewCount':100}}
  second=row('102')|{'fullAddress':'Москва, TESTONLY','ratingData':{'ratingValue':3.9,'reviewCount':10}}
  def fetch(url):
   calls.append(url)
   if len(calls)==1:return '<script type="application/json">'+json.dumps([first])+'</script><a href="?page=2">2</a>'
   self.assertTrue(url.endswith('?page=2'))
   return json.dumps([second])
  result=m.Reader(fetch=fetch,sheets=lambda:set()).run({'query':'TESTONLY','city':'Москва','limit':1,'rating_max':4.3,'until_target':True},lambda _:None,threading.Event())
  self.assertEqual([r['key'] for r in result['results']],['org:102'])
  self.assertEqual(len(calls),2)
  self.assertEqual(result['summary']['discovery'][1]['seed']['strategy'],'observed_pagination')
if __name__=='__main__':unittest.main()
