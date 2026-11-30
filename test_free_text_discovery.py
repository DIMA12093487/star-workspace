"""TESTONLY Reader source-contract verification; synthetic SSR, no network/DB."""
import json,threading,unittest
from urllib.parse import unquote
import maps_reader as m
from test_maps_reader import row

class FreeTextDiscovery(unittest.TestCase):
 def test_broad_query_is_literal_and_does_not_pin_one_specialism(self):
  rows=[row(str(101+i))|dict(title='TESTONLY '+str(i),categories=[{'name':category}],fullAddress='Москва, Тестовая, '+str(i+1)) for i,category in enumerate(['Медицинский центр','Стоматологическая клиника','Офтальмологическая клиника'])]
  calls=[]
  def fetch(url):calls.append(url);return json.dumps(rows,ensure_ascii=False)
  settings=m.validate_settings(dict(queries=['клиника'],city='Москва',limit=3,rating_enabled=False,reviews_enabled=False,branches_enabled=False))
  result=m.Reader(fetch=fetch,sheets=lambda:set(),local_known=lambda:set()).run(settings,lambda _:None,threading.Event())
  self.assertEqual(result['status'],'completed');self.assertEqual(len(result['results']),3)
  self.assertEqual(len(calls),1);self.assertIn('/search/клиника Москва/',unquote(calls[0]))
  self.assertEqual({r['category'] for r in result['results']},{'Медицинский центр','Стоматологическая клиника','Офтальмологическая клиника'})

if __name__=='__main__':unittest.main()
