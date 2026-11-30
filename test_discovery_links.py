"""TESTONLY observed Yandex public pagination, never guessed page URLs."""
import unittest
from discovery_links import observed_pagination
BASE='https://yandex.ru/maps/213/moscow/search/TESTONLY/'
class Pagination(unittest.TestCase):
 def test_only_actual_observed_same_search_numeric_anchors(self):
  text='''<a href="?page=2">2</a><a href="?page=3#part">3</a><script>"<a href='?page=9'>9</a>"</script><!-- <a href="?page=8">8</a> --><a href="https://evil.example/?page=4">4</a><a href="/maps/213/moscow/search/OTHER/?page=5">5</a><a href="?page=2">2</a><a href="?page=1">1</a><a href="?page=x">next</a>'''
  self.assertEqual(observed_pagination(text,BASE),[BASE+'?page=2',BASE+'?page=3'])
 def test_no_guessing_or_unsafe_traversal_credentials_queries(self):
  for href in ['#x','javascript:evil()','http://127.0.0.1/?page=2','https://user:pass@yandex.ru/maps/213/moscow/search/TESTONLY/?page=2','?page=2&page=3','?page=2&url=http://127.0.0.1/','https://yandex.ru:8888/maps/213/moscow/search/TESTONLY/?page=2']:
   with self.subTest(href=href):self.assertEqual(observed_pagination(f'<a href="{href}">2</a>',BASE),[])
  self.assertEqual(observed_pagination('<p>1 2 3</p>',BASE),[])
 def test_limit_is_strict_and_does_not_mutate_source(self):
  text='<a href="?page=2">2</a><a href="?page=3">3</a>'
  self.assertEqual(observed_pagination(text,BASE,limit=1),[BASE+'?page=2'])
  for value in (True,-1,'3',0):self.assertEqual(observed_pagination(text,BASE,limit=value),[])
if __name__=='__main__':unittest.main()
