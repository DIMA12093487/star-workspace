"""Offline TESTONLY coverage for the simple weak-company filter."""
import json
import threading
import unittest

import maps_reader as m
from test_maps_reader import row


def run_rows(rows, **settings):
    reader = m.Reader(fetch=lambda url: json.dumps(rows, ensure_ascii=False), sheets=lambda: set())
    return reader.run({'query': 'цветы', 'city': 'Москва', 'limit': 100} | settings,
                      lambda update: None, threading.Event())


class SimpleWeakSettingsTests(unittest.TestCase):
    def test_defaults_validation_and_active_bounds(self):
        base = {'query': 'цветы', 'city': 'Москва'}
        settings = m.validate_settings(base)
        self.assertEqual({k: settings.get(k) for k in ('reviews_max_enabled', 'reviews_max', 'weak_match', 'include_unrated')},
                         dict(reviews_max_enabled=False, reviews_max=20, weak_match='all', include_unrated=False))
        for change in ({'reviews_max': -1}, {'reviews_max': 1.5}, {'reviews_max': True},
                       {'reviews_max_enabled': 1}, {'include_unrated': 'false'}, {'weak_match': 'either'},
                       {'rating_enabled': False, 'rating_max': 6},
                       {'reviews_enabled': True, 'reviews_min': 21, 'reviews_max_enabled': True, 'reviews_max': 20}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                m.validate_settings(base | change)
        for change in ({'reviews_enabled': False, 'reviews_min': 21, 'reviews_max_enabled': True},
                       {'reviews_enabled': True, 'reviews_min': 21, 'reviews_max_enabled': False}):
            m.validate_settings(base | change)


class SimpleWeakPointTests(unittest.TestCase):
    def test_unrated_opt_in_bypasses_only_weak_bounds(self):
        unrated = row() | {'ratingData': {}}
        for mode in ('all', 'any'):
            with self.subTest(mode=mode):
                settings = dict(rating_max=4.5, reviews_max_enabled=True, weak_match=mode)
                self.assertEqual(len(run_rows([unrated], include_unrated=True, **settings)['results']), 1)
                self.assertEqual(run_rows([unrated], **settings)['results'], [])
                self.assertEqual(run_rows([unrated], include_unrated=True, reviews_min=1, **settings)['results'], [])
                self.assertEqual(len(run_rows([unrated], include_unrated=True, rating_min=1, **settings)['results']), 1)
        self.assertEqual(len(run_rows([unrated], rating_enabled=False)['results']), 1)
        self.assertEqual(run_rows([unrated], rating_enabled=False, reviews_max_enabled=True)['results'], [])
        self.assertEqual(len(run_rows([unrated], rating_enabled=False, reviews_max_enabled=True, include_unrated=True)['results']), 1)
        self.assertEqual(run_rows([unrated | {'phones': []}], rating_max=4.5, include_unrated=True, phone_required=True)['results'], [])
        self.assertEqual(run_rows([unrated], rating_max=4.5, include_unrated=True, site_mode='with')['results'], [])

    def test_rating_ceiling_five_remains_active_with_new_weak_filter(self):
        rated = row() | {'ratingData': {'ratingValue': 4.9, 'reviewCount': 100}}
        self.assertEqual(len(run_rows([rated], rating_max=5, reviews_max_enabled=True, weak_match='any')['results']), 1)
        self.assertEqual(run_rows([row() | {'ratingData': {}}], rating_max=5, reviews_max_enabled=True)['results'], [])
        self.assertEqual(len(run_rows([row() | {'ratingData': {}}])['results']), 1)

    def test_unknown_rating_cannot_be_rescued_by_reviews_without_opt_in(self):
        unrated = row() | {'ratingData': {'reviewCount': 5}}
        self.assertEqual(run_rows([unrated], rating_max=4.5, reviews_max_enabled=True, weak_match='any')['results'], [])

    def test_upper_bounds_all_any_and_independent_legacy_minimums(self):
        rows = [row(str(101+i)) | {'ratingData': {'ratingValue': rating, 'reviewCount': reviews}}
                for i, (rating, reviews) in enumerate(((4, 10), (4, 30), (4.9, 10), (4.9, 30)))]
        cases = [({'rating_max': 4.5, 'reviews_max_enabled': True}, ['101']),
                 ({'rating_max': 4.5, 'reviews_max_enabled': True, 'weak_match': 'any'}, ['101', '102', '103']),
                 ({'rating_enabled': False, 'reviews_max_enabled': True, 'weak_match': 'any'}, ['101', '103']),
                 ({'rating_max': 4.5, 'weak_match': 'any'}, ['101', '102']),
                 ({'rating_max': 4.5, 'reviews_max_enabled': True, 'weak_match': 'any', 'reviews_min': 15}, ['102']),
                 ({'rating_max': 4.5, 'rating_min': 4.1, 'reviews_max_enabled': True, 'weak_match': 'any'}, ['103'])]
        for settings, ids in cases:
            with self.subTest(settings=settings):
                result = run_rows(rows, **settings)
                self.assertEqual([r['key'] for r in result['results']], ['org:'+oid for oid in ids])
        self.assertEqual(run_rows(rows, rating_enabled=False, reviews_max_enabled=True)['summary']['rejection_counts'], {'reviews_above_max': 2})
        self.assertEqual(run_rows(rows, rating_max=4.5, reviews_max_enabled=True, weak_match='any')['summary']['rejection_counts'], {'weak_criteria': 1})
        self.assertEqual(run_rows(rows, rating_max=4.5)['summary']['rejection_counts'], {'rating_above_max': 2})


class SimpleWeakNetworkTests(unittest.TestCase):
    def test_qualifies_one_real_branch_without_mixing_upper_bounds(self):
        from test_network_seeds import branch, NetworkSeedTests
        seed = branch(101, 5)
        low_rating = branch(202, 4.1)
        few_reviews = branch(203, 4.9, ratingData={'ratingValue': 4.9, 'reviewCount': 10})
        both = branch(204, 4.1, ratingData={'ratingValue': 4.1, 'reviewCount': 10})
        settings = dict(reviews_max_enabled=True)
        helper = NetworkSeedTests()
        result, _ = helper.run_pages([seed], [low_rating, few_reviews, both], settings)
        self.assertEqual([r['key'] for r in result['results']], ['org:204'])
        result, _ = helper.run_pages([seed], [low_rating, few_reviews, branch(204)], settings)
        self.assertEqual(result['summary']['rejection_counts'], {'no_matching_branch': 1})
        result, _ = helper.run_pages([seed], [low_rating, few_reviews, branch(204)], settings | {'weak_match': 'any'})
        self.assertEqual([r['key'] for r in result['results']], ['org:202'])
        self.assertEqual(result['results'][0]['reviews'], 30)
        result, _ = helper.run_pages([seed], [low_rating, few_reviews, both], settings | {'weak_match': 'any', 'reviews_min': 15})
        self.assertEqual([r['key'] for r in result['results']], ['org:202'])

    def test_unrated_network_branch_still_needs_reviews_minimum(self):
        from test_network_seeds import branch, NetworkSeedTests
        branches = [branch(202), branch(203), branch(204, ratingData={})]
        settings = dict(reviews_max_enabled=True, include_unrated=True)
        helper = NetworkSeedTests()
        result, _ = helper.run_pages([branch(101)], branches, settings)
        self.assertEqual([r['key'] for r in result['results']], ['org:204'])
        result, _ = helper.run_pages([branch(101)], branches, settings | {'reviews_min': 1})
        self.assertEqual(result['results'], [])


class SimpleWeakExportTests(unittest.TestCase):
    def test_json_exports_new_settings_without_unknown_fields(self):
        from exports import export_job
        public = dict(reviews_max_enabled=True, reviews_max=0, weak_match='any', include_unrated=True)
        payload, mime, name = export_job({'id': 'testonly', 'settings': public | {'secret': 'omit'}, 'results': []}, 'json')
        self.assertEqual(json.loads(payload)['settings'], public)


if __name__ == '__main__':
    unittest.main()
