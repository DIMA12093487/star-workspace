import unittest

class ScopeTests(unittest.TestCase):
    def test_reader_reaches_region_root_and_keeps_requested_city(self):
        import json, threading
        import maps_reader as m
        from test_maps_reader import row
        from urllib.parse import unquote
        calls=[]
        def fetch(url):
            calls.append(url)
            if 'Московская область' in unquote(url):
                return json.dumps([row('123')|dict(fullAddress='Россия, Московская область, Химки, 1',ratingData=dict(ratingValue=4.1,reviewCount=30),chain={})])
            return '[]'
        out=m.Reader(fetch=fetch,sheets=lambda:set()).run(dict(query='мебель',city='Москва',include_moscow_region=True,rating_max=4.2),lambda v:None,threading.Event())
        self.assertEqual(len(calls),2)
        self.assertEqual(len(out['results']),1)
        self.assertEqual(out['results'][0]['city'],'Москва')
        self.assertEqual(out['results'][0]['branch_scope'],'moscow_region')
    def test_region_discovery_is_a_real_additional_seed(self):
        from maps_reader import discovery_sources
        from urllib.parse import unquote
        legacy=discovery_sources('https://yandex.ru/maps/213/moscow/',['мебель'],'Москва')
        expanded=discovery_sources('https://yandex.ru/maps/213/moscow/',['мебель'],'Москва',True)
        self.assertEqual(len(legacy),1)
        self.assertEqual(len(expanded),2)
        self.assertIn('мебель Московская область',unquote(expanded[1][0]))
        self.assertEqual(expanded[0],legacy[0])
    def test_explicit_geography_only(self):
        from moscow_scope import is_in_scope
        for a in ['Россия, Москва, Арбат, 1','Россия, г. Москва, Арбат, 1']:
            self.assertTrue(is_in_scope(a,'Москва'))
        for a in ['Россия, Московская область, Химки, 1','Московская обл., Балашиха, 2','Подмосковье, Химки, 3']:
            self.assertFalse(is_in_scope(a,'Москва'))
            self.assertTrue(is_in_scope(a,'Москва',True))
        for a in ['Химки, 1','Тверь, улица Москва, 1','Тверь, Москва-улица, 1','Тверская область, Москва область, 1']:
            self.assertFalse(is_in_scope(a,'Москва',True))
    def test_flag_strict_roundtrip_and_reader_selection(self):
        from maps_reader import validate_settings, scoped_network
        s=validate_settings(dict(query='мебель',city='Москва',include_moscow_region=True))
        self.assertTrue(validate_settings(s)['include_moscow_region'])
        self.assertFalse(validate_settings(dict(query='мебель',city='Москва'))['include_moscow_region'])
        for flag in [1,'true',None]:
            with self.assertRaises(ValueError): validate_settings(dict(query='мебель',city='Москва',include_moscow_region=flag))
        rows=[dict(id=str(i),chain={'id':'7'},address=a,status='open') for i,a in enumerate(['Москва, 1','Московская область, Химки, 2','Тверь, 3'])]
        self.assertEqual(len(scoped_network(rows,'7','Москва',True)),2)
        self.assertEqual(len(scoped_network(rows,'7','Москва')),1)
