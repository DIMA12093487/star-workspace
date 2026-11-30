"""Offline Reader seam: missing branch metrics use the existing page/check path."""
import json
import sys
import threading
import types
import unittest
from unittest.mock import patch

import maps_reader as m
from test_measured_speed import SETTINGS
from test_network_seeds import branch


class YandexBranchMetricPipelineTests(unittest.TestCase):
    def test_preparation_refreshes_missing_sibling_after_inventory_without_pagination(self):
        calls = []
        seen = []
        main = branch('224420750051', 3.8, title='TESTONLY Pharmacy', chain={'id': '6003312'})
        child = branch('166604595119', 0, title='TESTONLY Pharmacy', chain={'id': '6003312'},
                       fullAddress='Россия, Москва, Покрышкина, 4', isPromoted=True,
                       ratingData={'ratingValue': 0, 'reviewCount': 0})
        detail_url = 'https://yandex.ru/maps/org/166604595119/'

        def fetch(url):
            calls.append(url)
            if url == detail_url:
                return json.dumps({'TESTONLY-detail': True})
            return json.dumps([main, child])

        def refresh(row, fetch, check=None):
            # Inject only the helper: run real Reader collection, inventory,
            # callback accounting and result publication, without public I/O.
            seen.append([b['org_id'] for b in row['branch_evidence']])
            self.assertEqual(set(seen[-1]), {'224420750051', '166604595119'})
            self.assertTrue(callable(check))
            check()
            self.assertTrue(json.loads(fetch(detail_url))['TESTONLY-detail'])
            sibling = next(b for b in row['branch_evidence'] if b['org_id'] == '166604595119')
            sibling.update(rating=3.400000095, reviews=31)
            return 1

        helper = types.ModuleType('yandex_branch_metrics')
        helper.refresh_missing_branch_metrics = refresh
        with patch.dict(sys.modules, {'yandex_branch_metrics': helper}):
            result = m.Reader(fetch=fetch, sheets=lambda: set()).run(
                SETTINGS | {'branches_enabled': True, 'branches_min': 2},
                lambda _: None, threading.Event())

        self.assertEqual(len(seen), 1, 'helper must run even when no pagination is observed')
        self.assertEqual([r['key'] for r in result['results']], ['org:224420750051'])
        sibling = next(b for b in result['results'][0]['branch_evidence'] if b['org_id'] == '166604595119')
        self.assertEqual((sibling['rating'], sibling['reviews']), (3.400000095, 31))
        self.assertEqual(calls.count(detail_url), 1)
        self.assertEqual(result['progress']['fetched'], len(calls), 'detail fetch must use Reader.page accounting')


if __name__ == '__main__':
    unittest.main()
