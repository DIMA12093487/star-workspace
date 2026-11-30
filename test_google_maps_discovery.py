"""Offline discovery regressions: never start a browser or access live storage."""
import threading
import hashlib
import json
import unittest
from urllib.parse import quote, unquote
from unittest.mock import patch
import google_maps_reader as g

OKRUGS = ('Центральный', 'Северный', 'Северо-Восточный', 'Восточный',
          'Юго-Восточный', 'Южный', 'Юго-Западный', 'Западный',
          'Северо-Западный', 'Зеленоградский', 'Новомосковский', 'Троицкий')


def checkpoint(settings):
    stop = threading.Event(); stop.set()
    return g.Reader(fetch=lambda url: '').run(settings, lambda event: None, stop)['checkpoint']


class ExpandedSeedsTests(unittest.TestCase):
    def test_legacy_moscow_geography_plan_remains_pinned_for_resume_only(self):
        settings = dict(city='  МОСКВА  ', queries=[], limit=2)
        cp = checkpoint(settings)
        cp.pop('discovery_plan', None)
        for field in ('category_scheduler','seed_order','deferred','exhausted'):cp.pop(field,None)
        cp['seeds'] = g._legacy_search_urls(cp['settings'])
        stop = threading.Event(); stop.set()
        cp = g.Reader(fetch=lambda u: self.fail('cancelled legacy fetch')).run(settings, lambda e: None, stop, resume=cp)['checkpoint']
        queries = [unquote(url.split('/search/')[1].split('/?')[0]) for url in cp['seeds']]
        city = cp['settings']['city']
        self.assertEqual(queries[0], 'компании в городе '+city+' Россия')
        self.assertEqual(queries[1:13], ['компании '+o+' административный округ '+city+' Россия' for o in OKRUGS])
        self.assertGreater(len(queries), 13)
        self.assertEqual(len(queries), 147)
        districts = [name for names in g.MOSCOW_DISTRICTS.values() for name in names]
        self.assertEqual(len(districts), 132)
        self.assertEqual(len(set(districts)), 132)
        self.assertEqual(tuple(g.MOSCOW_DISTRICTS), OKRUGS)
        self.assertEqual([len(g.MOSCOW_DISTRICTS[o]) for o in OKRUGS], [10,16,17,16,12,16,12,12,8,5,4,4])
        self.assertEqual(g.MOSCOW_GEOGRAPHY_SOURCE, 'https://www.mos.ru/authority/territory/')
        # Pin the complete source-verified spelling/grouping, not just counts.
        self.assertEqual(hashlib.sha256(json.dumps(g.MOSCOW_DISTRICTS, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
                         '854efbf6073ac26b7e4efc44cb6034bc6bfc68cc3a2c83539456cdd92037e3b7')
        expected = ['компании район '+name+' '+city+' Россия' for name in districts]
        self.assertEqual(queries[13:145], expected)
        self.assertEqual(set(g.MOSCOW_DISTRICTS['Новомосковский']), {'Внуково','Коммунарка','Филимонковский','Щербинка'})
        self.assertEqual(set(g.MOSCOW_DISTRICTS['Троицкий']), {'Вороново','Бекасово','Краснопахорский','Троицк'})
        self.assertNotIn('Московский', districts)  # pre-reform settlement is not a current district
        self.assertEqual(len(queries), len(set(queries)))
        self.assertTrue(all(q.startswith(('компании ', 'предприятия ', 'бизнес ')) for q in queries))
        self.assertFalse(any('организации' in q for q in queries))
        self.assertEqual(cp['progress']['discovered'], 0)
        self.assertEqual(cp['progress']['frontier_size'], len(queries))

    def test_other_cities_have_citywide_categories_without_moscow_areas(self):
        for city in ('Шатура', 'Новая Москва', 'Московский'):
            queries = [unquote(u) for u in checkpoint(dict(city=city, queries=[], limit=2))['seeds']]
            self.assertEqual(len(queries), 4047)
            self.assertTrue(all(city in q for q in queries))
            self.assertFalse(any('административный' in q for q in queries))

    def test_selected_niches_stay_literal_or_without_invented_categories(self):
        niches = ['ремонт редких часов', 'мебель на заказ']
        cp = checkpoint(dict(city='Москва', queries=niches, limit=2))
        texts = [unquote(u.split('/search/')[1].split('/?')[0]) for u in cp['seeds']]
        self.assertEqual(texts[:2], [q+' в городе Москва Россия' for q in niches])
        self.assertEqual(len(texts), 290)
        areas = ['в городе Москва'] + [o+' административный округ Москва' for o in OKRUGS] + ['район '+d+' Москва' for ds in g.MOSCOW_DISTRICTS.values() for d in ds]
        self.assertEqual(texts, [q+' '+area+' Россия' for area in areas for q in niches])
        self.assertTrue(all(any(t.startswith(q+' ') for q in niches) for t in texts))
        self.assertEqual(len(checkpoint(dict(city='Казань', queries=niches, limit=2))['seeds']), 2)

    def test_v1_original_or_legacy_remaining_seed_subset_resumes_unchanged(self):
        settings = dict(city='Москва', queries=[], limit=2)
        for term in ('компании', 'организации'):
            cp = checkpoint(settings)
            cp.pop('discovery_plan', None)
            for field in ('category_scheduler','seed_order','deferred','exhausted'):cp.pop(field,None)
            cp['seeds'] = ['https://www.google.com/maps/search/'+quote(term+' в городе Москва Россия', safe='')+'/?hl=ru']
            cp['progress'].pop('discovered'); cp['progress'].pop('reviewed')
            stop = threading.Event(); stop.set()
            resumed = g.Reader(fetch=lambda u: self.fail('cancelled resume fetched')).run(settings, lambda e: None, stop, resume=cp)
            self.assertEqual(resumed['checkpoint']['seeds'], cp['seeds'])
            self.assertEqual(resumed['progress']['discovered'], 0)

    def test_exhausted_feed_advances_with_large_pending_and_deduplicates_overlap(self):
        trace = []; events = []; now = [0.0]
        def links(ids):
            return ''.join('<a href="https://www.google.com/maps/place/x/data=!1s0x1:0x%x">x</a>' % cid for cid in ids)
        class Transport:
            def __init__(self, *a): self.search_diagnostics = []
            def iter_search_batches(self, url):
                trace.append(('search', url))
                yield links(range(1, 181)) if len([t for t in trace if t[0]=='search'])==1 else links((180, 181))
                self.search_diagnostics.append(dict(reason='stalled'))
            def get(self, url):
                trace.append(('detail', url)); now[0] += 1
                return '<h1>Example</h1><span data-item-id="address" aria-label="Адрес: Казань"></span>'
            def close(self): pass
        with patch.object(g, 'PublicBrowserTransport', Transport), patch.object(g.time, 'monotonic', lambda: now[0]):
            out = g.Reader().run(dict(city='Москва', queries=[], limit=200, budget_seconds=10), events.append, threading.Event())
        searches = [i for i,t in enumerate(trace) if t[0]=='search']
        self.assertGreaterEqual(len(searches), 2, trace)
        self.assertLessEqual(sum(t[0]=='detail' for t in trace[:searches[1]]), 3)
        self.assertEqual(out['progress']['discovered'], 181)
        self.assertEqual(len(out['checkpoint']['pending'])+sum(map(len,out['checkpoint']['deferred'].values()))+len(out['checkpoint']['seen']), 181)
        self.assertEqual(out['summary']['reason'], 'deadline')
        self.assertEqual(len([t[1] for t in trace if t[0]=='detail']), len({t[1] for t in trace if t[0]=='detail'}))
        trace.clear(); now[0] = 0.0
        with patch.object(g, 'PublicBrowserTransport', Transport), patch.object(g.time, 'monotonic', lambda: now[0]):
            exhausted = g.Reader().run(dict(city='Москва', queries=[], limit=200, budget_seconds=600), lambda e: None, threading.Event())
        self.assertEqual(exhausted['summary']['reason'], 'coverage_limit')
        self.assertEqual(exhausted['checkpoint']['seeds'], [])
        self.assertEqual(exhausted['checkpoint']['pending'], [])
        self.assertEqual(exhausted['progress']['discovered'], 181)
        self.assertEqual(exhausted['progress']['reviewed'], 181)
        self.assertEqual(len([t for t in trace if t[0]=='search']), 4047)

    def test_target_jobs_continue_past_600_seconds_until_qualifying_target(self):
        for finish in (False, True):
            with self.subTest(finish_target=finish):
                now = [0.0]; calls = []
                def fetch(url):
                    calls.append(url); now[0] += 601
                    if '/search/' in url:
                        return '<a href="https://www.google.com/maps/place/x/data=!1s0x1:0x1">x</a>'
                    return '<h1>Example</h1><span data-item-id="address" aria-label="Адрес: Москва"></span>'
                settings = dict(city='Москва', limit=1, until_target=True, ranges_mode=True,
                                finish_target=finish, budget_seconds=10, rating_enabled=False,
                                reviews_enabled=False, branches_enabled=False, site_enabled=False)
                with patch.object(g.time, 'monotonic', lambda: now[0]):
                    out = g.Reader(fetch=fetch).run(settings, lambda e: None, threading.Event())
                self.assertEqual(out['status'], 'completed')
                self.assertEqual(out['summary']['reason'], 'limit_reached')
                self.assertEqual(len(calls), 2)
                self.assertGreater(out['progress']['elapsed_seconds'], 600)

    def test_target_transport_no_overall_or_growing_feed_time_budget(self):
        now = [0.0]; stop = threading.Event(); transport = g.PublicBrowserTransport()
        transport._navigate = lambda *a, **kw: None
        observed = []
        def batches(page, max_scrolls, deadline):
            observed.append((max_scrolls, deadline))
            now[0] = 901
            self.assertFalse(transport.should_stop())
            stop.set()
            self.assertTrue(transport.should_stop())
            yield ''
        transport.search_page = object(); transport._feed_batches = batches
        transport.close = lambda: None
        with patch.object(g, 'PublicBrowserTransport', lambda *a: transport), patch.object(g.time, 'monotonic', lambda: now[0]):
            out = g.Reader().run(dict(city='Москва', limit=2, until_target=True, budget_seconds=10), lambda e: None, stop)
        self.assertEqual(observed, [(None, None)])
        self.assertEqual(out['status'], 'cancelled')
        self.assertTrue(out['checkpoint']['seeds'])

    def test_target_all_duplicate_feeds_exhaust_finite_frontier_without_reseeding(self):
        calls = []; transport = g.PublicBrowserTransport(); now = [0.0]
        transport._navigate = lambda url, **kw: calls.append(url)
        class Page:
            def locator(self, selector): return self
            def count(self): return 1
            @property
            def first(self): return self
            def evaluate(self, script): pass
            def wait_for_timeout(self, ms): now[0] += 601
            def content(self): return '<a href="https://www.google.com/maps/place/x/data=!1s0x1:0x1">x</a>'
        transport.search_page = Page(); transport.close = lambda: None
        transport.get = lambda url: self.fail('known ID must not request details')
        settings = dict(city='Москва', queries=[], limit=2, until_target=True, budget_seconds=10)
        with patch.object(g, 'PublicBrowserTransport', lambda *a: transport), patch.object(g.time, 'monotonic', lambda: now[0]):
            out = g.Reader(local_known=lambda: {'google:1'}).run(settings, lambda e: None, threading.Event())
        self.assertEqual(len(calls), 4047)
        self.assertEqual(len(calls), len(set(calls)))
        self.assertEqual(out['summary']['reason'], 'coverage_limit')
        self.assertEqual(out['checkpoint']['seeds'], [])
        self.assertEqual(out['checkpoint']['pending'], [])
        self.assertEqual(out['progress']['reviewed'], 1)
        self.assertTrue(all(d['reason']=='stalled' for d in transport.search_diagnostics))

    def test_target_district_results_must_still_pass_rating_contact_and_city_gates(self):
        calls = []; now = [0.0]
        def fetch(url):
            calls.append(url); now[0] += 601
            if '/search/' in url:
                return ''.join('<a href="https://www.google.com/maps/place/x/data=!1s0x1:0x%x">x</a>' % cid for cid in (1,2,3,4))
            cid = int(url.rsplit('0x', 1)[1], 16)
            return ('<h1>Company</h1><span data-item-id="address" aria-label="Адрес: '+('Химки, Московская область' if cid==1 else 'Москва')+'"></span>'
                    '<span aria-label="'+('4,8' if cid==2 else '3,0')+'-звездочные"></span>' +
                    ('<span data-item-id="phone:tel:+79991234567"></span>' if cid!=3 else ''))
        settings = dict(city='Москва', queries=['мебель'], limit=1, until_target=True, rating_max=4, reviews_enabled=False,
                        branches_enabled=False, site_enabled=False, phone_required=True, include_moscow_region=False)
        cp = checkpoint(settings)
        district_url = next(u for u in cp['seeds'] if 'район Арбат' in unquote(u))
        cp['seeds'] = [district_url]
        with patch.object(g.time, 'monotonic', lambda: now[0]):
            out = g.Reader(fetch=fetch).run(settings, lambda e: None, threading.Event(), resume=cp)
        self.assertEqual(out['status'], 'completed')
        self.assertEqual(out['results'][0]['key'], 'google:4')
        self.assertEqual(out['summary']['rejection_counts'], {'outside_city':1,'rating_filter':1,'phone_required':1})
        self.assertEqual(out['checkpoint']['settings'], cp['settings'])

    def test_old_okrug_only_checkpoint_remains_okrug_only_after_resume(self):
        settings = dict(city='Москва', queries=[], limit=2)
        cp = checkpoint(settings)
        cp.pop('discovery_plan', None)
        for field in ('category_scheduler','seed_order','deferred','exhausted'):cp.pop(field,None)
        legacy = g._legacy_search_urls(cp['settings'])
        cp['seeds'] = legacy[:13]+legacy[-2:]
        original = list(cp['seeds']); calls = []
        out = g.Reader(fetch=lambda u: calls.append(u) or '').run(settings, lambda e: None, threading.Event(), resume=cp)
        self.assertEqual(calls, original)
        self.assertEqual(cp['seeds'], original)
        self.assertEqual(out['summary']['reason'], 'coverage_limit')

    def test_target_requests_keep_browser_timeouts_and_preserve_seed_on_failure(self):
        transport = g.PublicBrowserTransport(); timeouts = []
        class Page:
            url = 'https://www.google.com/maps/search/test'
            def on(self,*args):pass
            def remove_listener(self,*args):pass
            def goto(self, url, **kwargs): timeouts.append(kwargs['timeout'])
            def wait_for_selector(self, selector, **kwargs):
                timeouts.append(kwargs['timeout']); raise TimeoutError('selector timeout')
            def locator(self, selector): return self
            def inner_text(self, **kwargs): timeouts.append(kwargs['timeout']); return 'not loaded'
        transport.pw = object(); transport.search_page = Page(); transport.close = lambda: None
        with patch.object(g, 'PublicBrowserTransport', lambda *a: transport):
            out = g.Reader().run(dict(city='Москва', limit=2, until_target=True), lambda e: None, threading.Event())
        self.assertEqual(timeouts, [30000,15000,2000])
        self.assertEqual(out['summary']['reason'], 'source_unavailable')
        self.assertTrue(out['checkpoint']['seeds'])
        self.assertEqual(out['progress']['reviewed'], 0)

    def test_v1_empty_coverage_checkpoint_does_not_repopulate_seeds(self):
        settings = dict(city='Москва', queries=[], limit=2)
        cp = checkpoint(settings)
        cp['seeds'] = []; cp['reason'] = 'coverage_limit'
        out = g.Reader(fetch=lambda u: self.fail('finished history fetched')).run(settings, lambda e: None, threading.Event(), resume=cp)
        self.assertEqual(out['checkpoint']['seeds'], [])
        self.assertEqual(out['summary']['reason'], 'coverage_limit')
        self.assertEqual(out['progress']['discovered'], 0)

    def test_cancel_after_feed_batch_does_not_open_next_seed_or_lose_pending(self):
        stop = threading.Event(); calls = []; closed = []
        class Transport:
            def __init__(self, *a): self.search_diagnostics = []
            def iter_search_batches(self, url):
                calls.append(url)
                yield '<a href="https://www.google.com/maps/place/x/data=!1s0x1:0x1">x</a>'
            def get(self, url): raise AssertionError('detail after cancel')
            def close(self): closed.append(True)
        def emit(event):
            if event['progress']['discovered']: stop.set()
        with patch.object(g, 'PublicBrowserTransport', Transport):
            out = g.Reader().run(dict(city='Москва', limit=2), emit, stop)
        self.assertEqual(out['status'], 'cancelled')
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(out['checkpoint']['pending']), 1)
        self.assertEqual(out['checkpoint']['seeds'][0], calls[0])
        self.assertEqual(closed, [True])

    def test_captcha_on_second_feed_stops_before_third_seed(self):
        calls = []; closed = []
        t = g.PublicBrowserTransport()
        def navigate(url, **kwargs): calls.append(url)
        class Page:
            def locator(self, selector): return self
            def count(self): return 0
            def content(self):
                return '<p>g-recaptcha unusual traffic</p>' if len(calls)>1 else '<p>No feed</p>'
        t._navigate = navigate; t.search_page = Page()
        t.close = lambda: closed.append(True)
        with patch.object(g, 'PublicBrowserTransport', lambda *a: t):
            out = g.Reader().run(dict(city='Москва', limit=2), lambda e: None, threading.Event())
        self.assertEqual(out['status'], 'blocked')
        self.assertEqual(out['summary']['reason'], 'source_blocked')
        self.assertEqual(len(calls), 2)
        self.assertEqual(out['checkpoint']['seeds'][0], calls[1])
        self.assertEqual(out['progress']['discovered'], 0)
        self.assertEqual(closed, [True])


if __name__ == '__main__':
    unittest.main()
