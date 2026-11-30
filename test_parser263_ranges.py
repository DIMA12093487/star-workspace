"""Offline branch-range and custom-limit regressions."""
import json
import threading
import unittest
import maps_reader as m
from test_network_seeds import branch

BASE = dict(query='стоматологии', city='Москва')

class RangeSettingsTests(unittest.TestCase):
    def test_nullable_max_and_custom_limit_validation(self):
        self.assertIsNone(m.validate_settings(BASE)['branches_max'])
        for limit in (1, 101, 10000):
            self.assertEqual(m.validate_settings(BASE | dict(limit=limit))['limit'], limit)
        for limit in (True, 1.5, '101', 0, 10001):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                m.validate_settings(BASE | dict(limit=limit))
        for maximum in (None, 1, 10000):
            self.assertEqual(m.validate_settings(BASE | dict(branches_max=maximum))['branches_max'], maximum)
        for maximum in (True, False, 1.5, '2', 0, 10001):
            with self.subTest(maximum=maximum), self.assertRaises(ValueError):
                m.validate_settings(BASE | dict(branches_max=maximum))
        self.assertEqual(m.validate_settings(BASE | dict(branches_enabled=False, branches_min=5, branches_max=2))['branches_max'], 2)
        with self.assertRaises(ValueError):
            m.validate_settings(BASE | dict(branches_min=5, branches_max=2))
        with self.assertRaises(ValueError):
            m.validate_settings(BASE | dict(branches_enabled=False, branches_max=True))

class BranchRangeTests(unittest.TestCase):
    def run_pages(self, seeds, network, **settings):
        calls = []
        def fetch(url):
            calls.append(url)
            return json.dumps(seeds if len(calls) == 1 else network, ensure_ascii=False)
        result = m.Reader(fetch=fetch, sheets=lambda: set()).run(BASE | settings, lambda value: None, threading.Event())
        return result, calls

    def test_minimum_one_needs_no_network_and_is_not_exact(self):
        for chain in ({}, {'id': 'TESTONLY-network'}):
            with self.subTest(chain=chain):
                result, calls = self.run_pages([branch(101, 4, chain=chain)], [])
                self.assertEqual(len(calls), 1)
                lead = result['results'][0]
                self.assertEqual(lead['branches_min'], 1)
                self.assertFalse(lead['branches_exact'])
                self.assertIn('≥1', lead['branches_display'])
                self.assertIsNone(lead.get('network_count_evidence', {}).get('exact_city_count'))

    def test_old_minimum_behavior_still_confirms_only_minimum(self):
        result, calls = self.run_pages([branch(101, 4)], [branch(102, 4)], branches_min=2)
        self.assertEqual(len(calls), 2)
        lead = result['results'][0]
        self.assertEqual(lead['branches_min'], 2)
        self.assertFalse(lead['branches_exact'])
        self.assertIsNone(lead['network_count_evidence']['exact_city_count'])

    def test_disabled_reversed_range_does_not_fetch_network(self):
        result, calls = self.run_pages([branch(101, 4, chain={})], [], branches_enabled=False, branches_min=5, branches_max=2)
        self.assertEqual(len(result['results']), 1)
        self.assertEqual(len(calls), 1)

    def test_partial_observed_minimum_is_not_a_city_upper_bound(self):
        result, calls = self.run_pages([branch(101, 4)], [branch(102, 4)], branches_max=3)
        self.assertEqual(result['results'], [])
        self.assertEqual(result['summary']['rejection_counts'], {'branches_upper_unverified': 1})
        self.assertEqual(len(calls), 2)

    def test_observed_minimum_above_max_is_rejected(self):
        result, _ = self.run_pages([branch(101, 4)], [branch(102, 4), branch(103, 4)], branches_max=2)
        self.assertEqual(result['results'], [])
        self.assertEqual(result['summary']['rejection_counts'], {'branches_above_max': 1})

    def test_unknown_chain_is_not_an_exact_single_branch(self):
        result, calls = self.run_pages([branch(101, 4, chain={})], [], branches_max=1)
        self.assertEqual(result['results'], [])
        self.assertEqual(result['summary']['rejection_counts'], {'chain_unproven': 1})
        self.assertEqual(len(calls), 1)

if __name__ == '__main__':
    unittest.main()
