"""TESTONLY fixtures; no live search, Google access or writes."""
import json
import threading
import unittest
import maps_reader as m
from test_maps_reader import row

BASE = {'query': 'цветы', 'city': 'Москва', 'limit': 100}


def run_rows(settings, rows=None):
    calls = []
    rows = rows if rows is not None else [row()]
    def fetch(url):
        calls.append(url)
        return json.dumps(rows) if url.startswith('https://yandex.ru/') else '<html>TESTONLY</html>'
    result = m.Reader(fetch=fetch, sheets=lambda: set()).run(BASE | settings, lambda _: None, threading.Event())
    return result, calls


class ToggleTests(unittest.TestCase):
    def test_reversed_rating_bounds_are_retained_only_while_disabled(self):
        saved = m.validate_settings(BASE | dict(rating_enabled=False, rating_min=4, rating_max=3))
        self.assertEqual((saved['rating_min'], saved['rating_max']), (4, 3))
        result, _ = run_rows(saved, [row(), row('102') | {'ratingData': {}}])
        self.assertEqual(len(result['results']), 2)
        for flag in ({'rating_enabled': True}, {}):
            with self.subTest(flag=flag), self.assertRaises(ValueError):
                m.validate_settings(BASE | dict(rating_min=4, rating_max=3) | flag)

    def test_rating_bounds_always_require_finite_numbers_in_range(self):
        for enabled in (False, True):
            for key in ('rating_min', 'rating_max'):
                for bad in (True, None, '3', -1, 6, float('nan'), float('inf')):
                    with self.subTest(enabled=enabled, key=key, bad=bad), self.assertRaises(ValueError):
                        m.validate_settings(BASE | {'rating_enabled': enabled, key: bad})

    def test_disabled_rating_preserves_bounds_without_rejecting_unknown_or_high(self):
        rows = [row(), row('102') | {'ratingData': {}}]
        off, _ = run_rows({'rating_enabled': False, 'rating_min': 4, 'rating_max': 4.2}, rows)
        self.assertEqual(len(off['results']), 2)
        saved = m.validate_settings(BASE | {'rating_enabled': False, 'rating_max': 4.2})
        self.assertEqual(saved['rating_max'], 4.2)
        on, _ = run_rows(saved | {'rating_enabled': True}, rows)
        self.assertEqual(on['results'], [])

    def test_disabled_reviews_preserves_minimum(self):
        off, _ = run_rows({'reviews_enabled': False, 'reviews_min': 100})
        self.assertEqual(len(off['results']), 1)
        on, _ = run_rows({'reviews_enabled': True, 'reviews_min': 100})
        self.assertEqual(on['results'], [])


    def test_disabled_branches_preserves_threshold_without_network_requests(self):
        off, calls = run_rows({'branches_enabled': False, 'branches_min': 4})
        self.assertEqual(len(off['results']), 1)
        self.assertEqual(len(calls), 1)
        on, _ = run_rows({'branches_enabled': True, 'branches_min': 4})
        self.assertEqual(on['results'], [])


    def test_disabled_site_preserves_mode(self):
        for mode, rows in [('with', [row()]), ('without', [row(url='https://testonly.example/')])]:
            with self.subTest(mode=mode):
                off, _ = run_rows({'site_enabled': False, 'site_mode': mode}, rows)
                self.assertEqual(len(off['results']), 1)
                on, _ = run_rows({'site_enabled': True, 'site_mode': mode}, rows)
                self.assertEqual(on['results'], [])


    def test_network_mode_respects_rating_toggle_and_branch_toggle(self):
        rows = [row(str(201+i), chain={'id': 'TESTONLY-chain'}) | {'fullAddress': f'Россия, Москва, Тестовая, {i+1}', 'ratingData': {'ratingValue': 4.9, 'reviewCount': 20}} for i in range(4)]
        off, calls = run_rows({'branches_enabled': True, 'branches_min': 4, 'rating_enabled': False, 'rating_max': 4.2}, rows)
        self.assertEqual(len(off['results']), 1)
        self.assertEqual(off['results'][0]['branches_min'], 4)
        self.assertEqual(off['results'][0]['rating'], 4.9)
        self.assertEqual(len(calls), 2)
        on, _ = run_rows({'branches_enabled': True, 'branches_min': 4, 'rating_enabled': True, 'rating_max': 4.2}, rows)
        self.assertEqual(on['results'], [])
        point, calls = run_rows({'branches_enabled': False, 'branches_min': 4, 'rating_enabled': False, 'rating_max': 4.2}, rows)
        self.assertEqual(len(point['results']), 4)
        self.assertEqual(len(calls), 1)
        self.assertNotIn('branch_evidence', point['results'][0])

    def test_hide_networks_and_phone_are_explicit_boolean_switches(self):
        rows = [row(chain={'id': 'TESTONLY-chain'}) | {'phones': []}]
        off, _ = run_rows({'hide_networks': False, 'phone_required': False}, rows)
        self.assertEqual(len(off['results']), 1)
        for settings in [{'hide_networks': True}, {'phone_required': True}]:
            on, _ = run_rows(settings, rows)
            self.assertEqual(on['results'], [])

    def test_disabled_filters_keep_validation_and_safety_boundaries(self):
        for key in ['rating_enabled', 'reviews_enabled', 'branches_enabled', 'site_enabled', 'hide_networks', 'phone_required']:
            for bad in [0, 1, None, 'false', [], {}]:
                with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                    m.validate_settings(BASE | {key: bad})
        for settings in [dict(rating_enabled=False, rating_max='4.2'), dict(reviews_enabled=False, reviews_min=True), dict(branches_enabled=False, branches_min=0), dict(site_enabled=False, site_mode='evil'), dict(city='http://127.0.0.1')]:
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                m.validate_settings(BASE | settings)
        rows = [row(), row('102') | {'status': 'closed'}, row('103') | {'fullAddress': 'Россия, Химки, Тестовая, 1'}, row('104') | {'title': 'Cofix'}]
        result, _ = run_rows(dict(rating_enabled=False, branches_enabled=False, reviews_enabled=False, site_enabled=False), rows)
        self.assertEqual([x['key'] for x in result['results']], ['org:101'])
        self.assertIsNone(m.safe_link('http://127.0.0.1/'))

    def test_present_unsafe_site_metadata_is_preserved_without_fetch(self):
        result, calls = run_rows({'site_enabled': False, 'site_mode': 'without'}, [row(url='http://127.0.0.1/private')])
        self.assertTrue(result['results'][0]['site_present'])
        self.assertIsNone(result['results'][0]['site'])
        self.assertEqual(len(calls), 1)


if __name__ == '__main__':
    unittest.main()
