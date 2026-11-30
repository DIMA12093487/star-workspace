"""Offline category-plan contract; no browser, sockets, profiles or runtime storage."""
import copy
import csv
import hashlib
import io
import json
from pathlib import Path
import threading
import unittest
from urllib.parse import quote, unquote
from unittest.mock import patch

import google_maps_reader as g


def stopped(settings, resume=None):
    stop = threading.Event()
    stop.set()
    return g.Reader(fetch=lambda u: (_ for _ in ()).throw(AssertionError('offline: fetched'))).run(
        settings, lambda e: None, stop, resume=resume)


def texts(urls):
    return [unquote(u.split('/search/')[1].split('/?')[0]) for u in urls]


class CategoryPlanTests(unittest.TestCase):
    def test_empty_niche_uses_complete_citywide_catalog_not_generic_synonyms(self):
        for city in ('Москва', 'Казань', 'Шатура', 'Новая Москва'):
            with self.subTest(city=city):
                settings = g.m.validate_settings(dict(city=city, queries=[]))
                urls = g.search_urls(settings)
                self.assertEqual(len(urls), 4047)
                self.assertEqual(len(urls), len(set(urls)))
                queries = texts(urls)
                self.assertFalse(any(t.startswith(('компании ', 'предприятия ', 'бизнес ', 'организации ')) for t in queries))
                self.assertFalse(any('административный округ' in t or ' район ' in t for t in queries))
                self.assertTrue(all(t.endswith(' в городе '+city+' Россия') for t in queries))
                self.assertEqual(urls, g.search_urls(settings))

    def test_full_legacy_moscow_frontier_resumes_without_injecting_categories(self):
        settings = dict(city='Москва', queries=[], limit=2)
        cp = stopped(settings)['checkpoint']
        cp.pop('discovery_plan', None)
        for field in ('category_scheduler','seed_order','deferred','exhausted'):cp.pop(field,None)
        city = cp['settings']['city']
        legacy = ['компании в городе '+city+' Россия']
        legacy += ['компании '+o+' административный округ '+city+' Россия' for o in g.MOSCOW_OKRUGS]
        legacy += ['компании район '+d+' '+city+' Россия' for ds in g.MOSCOW_DISTRICTS.values() for d in ds]
        legacy += [t+' в городе '+city+' Россия' for t in ('предприятия', 'бизнес')]
        cp['seeds'] = ['https://www.google.com/maps/search/'+quote(t, safe='')+'/?hl=ru' for t in legacy]
        before = copy.deepcopy(cp)
        out = stopped(settings, cp)
        self.assertEqual(out['checkpoint']['seeds'], before['seeds'])
        self.assertEqual(cp, before)
        self.assertNotIn('discovery_plan', out['checkpoint'])

    def test_catalog_exact_ru_membership_original_labels_provenance_and_hash_order(self):
        import google_business_categories as c
        raw = c.DATA_PATH.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), '3cb8c884f20efe90c5b20af1733dab516ac0221aec0d4598cec21c3d9d75f585')
        rows = list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))
        expected = {r['gcid']: r['category'] for r in rows if 'RU' in r['regions'].split(';')}
        catalog = c.ru_categories()
        self.assertEqual(len(rows), 4375)
        self.assertEqual(len(expected), 4047)
        self.assertEqual(dict(catalog), expected)
        self.assertEqual(list(catalog), sorted(catalog, key=lambda r: (hashlib.sha256(r.gcid.encode()).digest(), r.gcid)))
        self.assertNotEqual(list(catalog[:30]), sorted(catalog, key=lambda r: r.label_en)[:30])
        queries = texts(g.search_urls(g.m.validate_settings(dict(city='Москва', queries=[]))))
        self.assertEqual(queries, [r.label_en+' в городе Москва Россия' for r in catalog])
        self.assertEqual(c.SOURCE_DATE, '2026-10-31')
        self.assertEqual(c.PUBLISHER_URL, 'https://github.com/jepto/google-business-profile-categories')
        self.assertEqual(c.SOURCE_URL, c.PUBLISHER_URL.replace('github.com/', 'raw.githubusercontent.com/')+'/main/data/categories.csv')
        self.assertIsInstance(catalog, tuple)

    def test_corrupt_or_missing_catalog_fails_closed_without_network(self):
        import google_business_categories as c
        class BadData:
            def read_bytes(self): return b'gcid,category,regions\ngcid:fake,Fake,RU\n'
        with patch.object(c, 'DATA_PATH', BadData()):
            with self.assertRaisesRegex(ValueError, 'каталог'):
                c.ru_categories.__wrapped__()
        with patch.object(c, 'DATA_PATH', Path(__file__).parent/'data'/'does-not-exist.csv'):
            with self.assertRaises(FileNotFoundError):
                c.ru_categories.__wrapped__()

    def test_literal_niches_keep_original_plan_and_empty_settings_are_not_expanded(self):
        settings = dict(city='Москва', queries=['ремонт редких часов', 'мебель на заказ'], limit=2)
        cp = stopped(settings)['checkpoint']
        areas = ['в городе Москва'] + [o+' административный округ Москва' for o in g.MOSCOW_OKRUGS]
        areas += ['район '+d+' Москва' for ds in g.MOSCOW_DISTRICTS.values() for d in ds]
        self.assertEqual(texts(cp['seeds']), [q+' '+area+' Россия' for area in areas for q in settings['queries']])
        self.assertEqual(len(cp['seeds']), 290)
        self.assertEqual(len(stopped(dict(settings, city='Казань'))['checkpoint']['seeds']), 2)
        auto = stopped(dict(city='Москва', queries=[]))['checkpoint']
        self.assertEqual(auto['settings']['queries'], [])
        self.assertEqual(auto['settings']['query'], '')
        self.assertEqual(auto['version'], 1)
        self.assertIn('discovery_plan', auto)
        self.assertLess(len(json.dumps(auto, ensure_ascii=False).encode()), 1000000)

    def test_checkpoint_binding_rejects_foreign_seeds_and_plan_versions(self):
        settings = dict(city='Казань', queries=[], limit=2)
        cp = stopped(settings)['checkpoint']
        for foreign in ('https://evil.example/maps/search/x',
                        g.search_urls(g.m.validate_settings(dict(city='Москва', queries=[])))[0],
                        'https://www.google.com/maps/search/'+quote('компании район Арбат Казань Россия', safe='')+'/?hl=ru'):
            bad = copy.deepcopy(cp); bad['seeds'] = [foreign]
            with self.assertRaisesRegex(ValueError, 'запросы'):
                stopped(settings, bad)
        bad = copy.deepcopy(cp); bad['discovery_plan'] = 'arbitrary-catalog'
        with self.assertRaisesRegex(ValueError, 'план'):
            stopped(settings, bad)
        bad = copy.deepcopy(cp); bad['settings']['city'] = 'Москва'
        with self.assertRaises(ValueError): stopped(settings, bad)
        bad = copy.deepcopy(cp); bad['source'] = 'maps'
        with self.assertRaises(ValueError): stopped(settings, bad)

    def test_summary_discloses_catalog_scope_without_relabeling_legacy_jobs(self):
        settings = dict(city='Москва', queries=[], limit=2)
        out = stopped(settings)
        notice = ' '.join(out['summary']['limitations'])
        self.assertIn('4047', notice)
        self.assertIn('английск', notice)
        self.assertNotIn('не ограничен каталогом', notice)
        cp = out['checkpoint']; cp.pop('discovery_plan', None)
        for field in ('category_scheduler','seed_order','deferred','exhausted'):cp.pop(field,None)
        cp['seeds'] = g._legacy_search_urls(cp['settings'])[:1]
        notice = ' '.join(stopped(settings, cp)['summary']['limitations'])
        self.assertIn('прежн', notice)
        self.assertNotIn('4047', notice)


if __name__ == '__main__':
    unittest.main()
