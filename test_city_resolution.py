"""TESTONLY geography regression: public SSR title/geoId, not private APIs."""
import json
import threading
import unittest
import maps_reader as m
from test_maps_reader import row


class CityResolutionTests(unittest.TestCase):
    def collect(self, localities):
        calls = []
        def fetch(url):
            calls.append(url)
            if '/maps/?text=' in url:
                return json.dumps(localities, ensure_ascii=False)
            return json.dumps([row() | {'fullAddress': 'Россия, Московская область, Химки, Тестовая, 1'}], ensure_ascii=False)
        result = m.Reader(fetch=fetch, sheets=lambda: set()).run(
            m.validate_settings({'city': 'Химки', 'query': 'цветы', 'limit': 1}),
            lambda _: None, threading.Event())
        return result, calls

    def test_current_ssr_city_fields_reach_local_company(self):
        result, calls = self.collect([
            {'kind': 'locality', 'title': 'Химки', 'geoId': 10758},
            {'kind': 'locality', 'title': 'СНТ Химки', 'geoId': 98588},
        ])
        self.assertEqual([r['key'] for r in result['results']], ['org:101'], result)
        self.assertTrue(any('/maps/10758/search/' in u for u in calls))

    def test_canonical_region_url_is_used_for_discovery(self):
        result, calls = self.collect([
            {'kind': 'locality', 'title': 'Химки', 'geoId': 10758, 'seoname': 'khimki'},
            {'name': 'Химки', 'type': 'region', 'url': 'https://yandex.ru/maps/10758/himki/'},
            {'name': 'Химки', 'type': 'region', 'url': 'https://evil.example/maps/10758/himki/'},
            {'name': 'СНТ Химки', 'type': 'region', 'url': 'https://yandex.ru/maps/98588/khimki/'},
        ])
        self.assertEqual([r['key'] for r in result['results']], ['org:101'], result)
        self.assertTrue(any('/maps/10758/himki/search/' in u for u in calls), calls)

    def test_seoname_supplies_missing_region_url(self):
        result, calls = self.collect([
            {'kind': 'locality', 'title': 'Химки', 'geoId': 10758, 'seoname': 'khimki'},
        ])
        self.assertTrue(any('/maps/10758/khimki/search/' in u for u in calls), calls)

    def test_city_query_disambiguates_shatura_from_furniture_brand(self):
        from urllib.parse import urlsplit, parse_qs
        calls = []
        def fetch(url):
            calls.append(url)
            if '/maps/?text=' in url:
                query = parse_qs(urlsplit(url).query)['text'][0]
                if query == 'Шатура':
                    return json.dumps([row() | {'title':'Шатура'}], ensure_ascii=False)
                self.assertEqual(query, 'город Шатура, Россия')
                return json.dumps([{'kind':'locality','title':'Шатура','geoId':10762,'seoname':'shatura'}], ensure_ascii=False)
            return json.dumps([row() | {'fullAddress':'Московская область, Шатура, Тестовая, 1'}], ensure_ascii=False)
        result = m.Reader(fetch=fetch, sheets=lambda:set()).run(
            m.validate_settings({'city':'Шатура','query':'мебель','limit':1}), lambda _:None, threading.Event())
        self.assertEqual([r['key'] for r in result['results']], ['org:101'], result)
        self.assertTrue(any('/maps/10762/shatura/search/' in u for u in calls), calls)

    def test_legacy_ssr_fields_remain_supported(self):
        result, calls = self.collect([{'kind': 'locality', 'name': 'Химки', 'geoid': 10758}])
        self.assertEqual([r['key'] for r in result['results']], ['org:101'], result)

    def test_ambiguous_city_stays_fail_closed(self):
        result, calls = self.collect([
            {'kind': 'locality', 'title': 'Химки', 'geoId': 10758},
            {'kind': 'locality', 'title': 'Химки', 'geoId': 99999},
        ])
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(len(calls), 1)
        self.assertIn('Город не подтвержден однозначно', str(result['errors']))

    def test_wrong_locality_cannot_supply_city_id(self):
        result, calls = self.collect([{'kind': 'locality', 'title': 'СНТ Химки', 'geoId': 98588}])
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(len(calls), 1)
