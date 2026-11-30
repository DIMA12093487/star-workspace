"""OFFLINE SYNTHETIC contract fixtures; NOT observed 2GIS catalog markup.

Default suite: DOM-only reader/protocol fixtures, no network or real browser.
Opt-in DGIS_TEST_LOCAL_BROWSER=1 runs synthetic set_content in fresh local
Chrome with all network aborted: computed CSS visibility, not live acceptance.
No production store/profile is used.
"""
import copy
import threading
import unittest
import dgis_reader as d
from test_dgis_reader import settings, synthetic_search, synthetic_detail

CATALOG = 'https://2gis.ru/moscow/rubrics'
SUB = CATALOG + '/subrubrics/110541'
SEARCH = 'https://2gis.ru/moscow/search/TESTONLY'

def links(*urls):
    return ''.join('<a href="'+u+'">TESTONLY link</a>' for u in urls)

class UnrestrictedTests(unittest.TestCase):
    def test_observed_rubric_route_pipeline_cancel_resume_and_identity(self):
        # SYNTHETIC DOM: public route shape, not live coverage evidence.
        route = d.BASE+'/moscow/search/%D0%98%D0%BD%D1%81%D0%BF%D0%B5%D0%BA%D1%86%D0%B8%D0%B8/rubricId/131'
        page2 = route+'/page/2'
        foreign = [route.replace('/131', '/232')+'/page/2',
                   route.replace('%D0%98', 'OTHER', 1)+'/page/2', SEARCH+'?page=2']
        pages = {CATALOG: links(route), route: synthetic_search([1], links(page2, *foreign)),
                 page2: synthetic_search([2])}
        calls = []; stop = threading.Event(); s = settings(query='', limit=3, until_target=True)
        def fetch(url):
            calls.append(url)
            return synthetic_detail(url.rsplit('/', 1)[1]) if '/firm/' in url else pages[url]
        def callback(e):
            if e['progress']['accepted'] == 1: stop.set()
        reader = d.Reader(fetch=fetch)
        first = reader.run(s, callback, stop)
        self.assertEqual(first['status'], 'cancelled')
        self.assertEqual(first['checkpoint']['seeds'], [page2])
        d.Reader._validate_resume(first['checkpoint'], s, d.search_urls(s))
        for edit in ('no_provenance', 'tampered_id', 'foreign_page'):
            bad = copy.deepcopy(first['checkpoint'])
            if edit == 'no_provenance': bad['catalog_edges'] = []
            elif edit == 'tampered_id': bad['seeds'] = [page2.replace('/131', '/232')]
            else:
                bad['catalog_edges'].append([route, foreign[0]])
                bad['seeds'].append(foreign[0])
            with self.assertRaises(ValueError): d.Reader._validate_resume(bad, s, d.search_urls(s))
        stop.clear()
        result = reader.run(s, lambda e: None, stop, first['checkpoint'])
        self.assertEqual([r['key'] for r in result['results']], ['2gis:1', '2gis:2'])
        self.assertEqual(result['summary']['reason'], 'coverage_limit')
        self.assertEqual(calls, [CATALOG, route, d.BASE+'/moscow/firm/1', page2, d.BASE+'/moscow/firm/2'])
        self.assertEqual(d.traversal_links(links(*foreign, route+'?page=3'), page2), [route+'?page=3'])
        self.assertFalse(d.search_url_allowed(route, [route.split('/rubricId/')[0]]))
        self.assertEqual(d.search_urls(settings(query='')), [CATALOG])

    def test_new_observed_children_and_searches_precede_existing_sibling_menus(self):
        # SYNTHETIC scheduling graph; all frontier URLs must come from anchors.
        old = CATALOG+'/subrubrics/19'
        child = CATALOG+'/subrubrics/20'
        sibling = CATALOG+'/subrubrics/21'
        route = d.BASE+'/moscow/search/torgovye_centry/rubricId/611'
        route2 = d.BASE+'/moscow/search/rynki/rubricId/376'
        pages = {CATALOG: links(SUB, old), SUB: links(old, child, sibling),
                 child: links(sibling, route, route2), route: synthetic_search([1]),
                 route2: synthetic_search([2]), sibling: links(CATALOG), old: links(CATALOG)}
        calls = []; stop = threading.Event(); s = settings(query='', limit=3, until_target=True)
        def fetch(url):
            calls.append(url)
            return synthetic_detail(url.rsplit('/', 1)[1]) if '/firm/' in url else pages[url]
        def cb(e):
            d.Reader._validate_resume(e['checkpoint'], s, d.search_urls(s))
            if e['progress']['accepted'] == 1: stop.set()
        reader = d.Reader(fetch=fetch)
        first = reader.run(s, cb, stop)
        self.assertEqual(first['status'], 'cancelled')
        self.assertEqual(calls, [CATALOG, SUB, child, route, d.BASE+'/moscow/firm/1'])
        self.assertEqual(first['checkpoint']['seeds'], [route2, sibling, old])
        self.assertEqual(first['checkpoint']['settings'], s)
        stop.clear()
        result = reader.run(s, lambda e: None, stop, first['checkpoint'])
        self.assertEqual(result['summary']['reason'], 'coverage_limit')
        self.assertEqual([r['key'] for r in result['results']], ['2gis:1', '2gis:2'])
        self.assertEqual(calls[-4:], [route2, d.BASE+'/moscow/firm/2', sibling, old])
        d.Reader._validate_resume(result['checkpoint'], s, d.search_urls(s))

    def test_partial_catalog_priority_keeps_active_parent_first_for_resume(self):
        route = SEARCH+'/rubricId/131'
        s = settings(query='')
        first = d.Reader(fetch=lambda u: dict(html=links(SUB, route), complete=False)).run(s, lambda e: None, threading.Event())
        self.assertEqual(first['checkpoint']['seeds'], [CATALOG, route, SUB])
        d.Reader._validate_resume(first['checkpoint'], s, d.search_urls(s))

    def test_named_query_never_follows_or_redirects_to_rubric_variant(self):
        named = settings()
        plain = d.search_urls(named)[0]
        route = plain+'/rubricId/611'
        calls = []
        def fetch(url):
            calls.append(url)
            if '/firm/' in url: return synthetic_detail(1)
            return synthetic_search([1], links(route, route+'?page=2'))
        result = d.Reader(fetch=fetch).run(named, lambda e: None, threading.Event())
        self.assertEqual(calls, [plain, d.BASE+'/moscow/firm/1'])
        self.assertNotIn('catalog_edges', result['checkpoint'])
        result = d.Reader(fetch=lambda u: dict(html=synthetic_search([1]), url=route)).run(named, lambda e: None, threading.Event())
        self.assertEqual(result['summary']['reason'], 'source_unavailable')
        self.assertEqual(result['checkpoint']['seeds'], [plain])
        self.assertEqual(result['progress']['discovered'], 0)

    def test_semicolon_parameters_never_enter_frontier_or_resume(self):
        import dgis_transport as t
        for url in (CATALOG+';UNVERIFIED', SUB+';UNVERIFIED', SEARCH+';UNVERIFIED', SEARCH+'/page/2;UNVERIFIED'):
            with self.subTest(url=url):
                self.assertFalse(d.catalog_url_allowed(url))
                self.assertFalse(d.search_url_allowed(url, [SEARCH]))
                self.assertFalse(t.public_url_allowed(url))
                self.assertEqual(d.traversal_links(links(url), CATALOG), [])
                s = settings(query='')
                cp = d.Reader(fetch=lambda u: dict(html=links(SUB), complete=False)).run(s, lambda e: None, threading.Event())['checkpoint']
                cp['catalog_edges'] = [[CATALOG, url]]
                cp['seeds'] = [CATALOG, url]
                with self.assertRaises(ValueError): d.Reader._validate_resume(cp, s, d.search_urls(s))

    def test_injected_redirect_preserves_effective_page_and_rejects_params(self):
        page2 = SEARCH+'?page=2'
        for final in (SEARCH+'?page=1', SEARCH, SEARCH+'?page=3&immersive=on',
                      SEARCH+';UNVERIFIED?page=2', page2+'&unknown=x'):
            with self.subTest(final=final):
                def fetch(url):
                    if url == CATALOG: return links(page2)
                    return dict(html=synthetic_search([1]), url=final)
                result = d.Reader(fetch=fetch).run(settings(query=''), lambda e: None, threading.Event())
                self.assertEqual(result['summary']['reason'], 'source_unavailable')
                self.assertEqual(result['checkpoint']['visited'], [CATALOG])
                self.assertEqual(result['checkpoint']['seeds'], [page2])
                self.assertEqual(result['results'], [])
        for requested, final in ((page2, page2+'&immersive=on&m=37,55/12'),
                                 (SEARCH, SEARCH+'?page=1&immersive=off'),
                                 (SEARCH+'/page/2', SEARCH+'/page/2?immersive=1')):
            def fetch(url):
                if url == CATALOG: return links(requested)
                if '/firm/' in url: return synthetic_detail(1)
                return dict(html=synthetic_search([1]), url=final)
            result = d.Reader(fetch=fetch).run(settings(query='', limit=1), lambda e: None, threading.Event())
            self.assertEqual(result['status'], 'completed', final)

    def test_unrestricted_rejects_redirected_catalog_identity(self):
        for final in (SUB, SEARCH, 'https://evil.test/moscow/rubrics', CATALOG+'?tracker=x'):
            result = d.Reader(fetch=lambda u: dict(html=links(SEARCH), url=final)).run(settings(query=''), lambda e: None, threading.Event())
            self.assertEqual(result['status'], 'failed', final)
            self.assertEqual(result['checkpoint']['seeds'], [CATALOG])
            self.assertFalse(result['summary']['source_retryable'])

    def test_catalog_visible_links_only_strict_urls_and_no_guesses(self):
        bad = [CATALOG+'?tracker=x', SUB+'#fragment', SUB+'?page=2',
               'https://2gis.ru/kazan/rubrics', 'https://evil.test/moscow/rubrics',
               'http://2gis.ru/moscow/rubrics', 'https://user@2gis.ru/moscow/rubrics',
               CATALOG+'/unknown/123', CATALOG+'/subrubrics/x',
               SEARCH+'?tracker=x', SEARCH+'?page=2&page=3',
               d.BASE+'/moscow/search/bad%2Fpath', '//[broken/',
               '\n'+SEARCH+'RAW', '/moscow/rubrics/../search/UNSAFE_NORMALIZATION',
               CATALOG+'/../search/UNSAFE_NORMALIZATION']
        hidden = '<div hidden>'+links(SEARCH+'HIDDEN')+'</div><div aria-hidden="true">'+links(SEARCH+'ARIA')+'</div><div style="display: none">'+links(SEARCH+'STYLE')+'</div><script>'+links(SEARCH+'SCRIPT')+'</script>'
        html = links(SUB, SEARCH, *bad) + hidden
        self.assertEqual(d.parse_catalog(html, CATALOG), [SUB, SEARCH])
        for u in bad:
            if u.startswith('https://'):
                self.assertFalse(d.catalog_url_allowed(u))
        for html in ('<h1>Unknown</h1>', links(CATALOG), hidden, synthetic_search([1])):
            with self.assertRaises(d.m.p.Unavailable): d.parse_catalog(html, CATALOG)

    def test_resume_requires_rooted_catalog_edges_and_named_mode_stays_scoped(self):
        s = settings(query='')
        stop = threading.Event()
        def cb(e):
            if SUB in e['checkpoint']['seeds']: stop.set()
        result = d.Reader(fetch=lambda u: links(SUB)).run(s, cb, stop)
        cp = result['checkpoint']
        self.assertEqual(result['status'], 'cancelled')
        d.Reader._validate_resume(cp, s, d.search_urls(s))
        variants = []
        for key, value in [('catalog_edges', []), ('catalog_edges', [[SUB, SEARCH]]),
                           ('catalog_edges', [[CATALOG, 'https://evil.test/']]),
                           ('catalog_edges', [[CATALOG, SUB], [SUB, SEARCH]]),
                           ('seeds', [SUB, SEARCH]), ('visited', [CATALOG, CATALOG])]:
            bad = copy.deepcopy(cp); bad[key] = value; variants.append(bad)
        bad = copy.deepcopy(cp); bad.pop('catalog_edges'); variants.append(bad)
        for bad in variants:
            with self.assertRaises(ValueError): d.Reader._validate_resume(bad, s, d.search_urls(s))
        named = settings()
        calls = []
        def fetch(url):
            calls.append(url)
            return synthetic_detail(1) if '/firm/' in url else synthetic_search([1], links(CATALOG, SEARCH))
        result = d.Reader(fetch=fetch).run(named, lambda e: None, threading.Event())
        self.assertEqual(len(result['results']), 1)
        self.assertNotIn(CATALOG, calls); self.assertNotIn(SEARCH, calls)
        self.assertNotIn('catalog_edges', result['checkpoint'])

    def test_partial_catalog_keeps_observed_frontier_for_resume(self):
        s = settings(query='')
        first = d.Reader(fetch=lambda u: dict(html=links(SUB), complete=False)).run(s, lambda e: None, threading.Event())
        self.assertEqual(first['summary']['reason'], 'collection_budget')
        self.assertEqual(first['checkpoint']['seeds'], [CATALOG, SUB])
        d.Reader._validate_resume(first['checkpoint'], s, d.search_urls(s))

    def test_catalog_block_unknown_and_filters_fail_closed(self):
        s = settings(query='', limit=1)
        for html, status in [('<p>Unknown layout</p>', 'failed'), ('Подтвердите, что вы не робот', 'blocked'), ({'html':'', 'status':429}, 'blocked')]:
            result = d.Reader(fetch=lambda u: html).run(s, lambda e: None, threading.Event())
            self.assertEqual(result['status'], status)
            self.assertEqual(result['checkpoint']['seeds'], [CATALOG])
            self.assertFalse(result['summary']['source_retryable'])
        def fetch(url):
            if url == CATALOG: return links(SEARCH)
            if url == SEARCH: return synthetic_search([1, 2])
            if url.endswith('/1'): return synthetic_detail(1).replace('Москва, 123456', 'Казань, 123456')
            return synthetic_detail(2, reviews='unknown')
        result = d.Reader(fetch=fetch).run(settings(query='', reviews_enabled=True), lambda e: None, threading.Event())
        self.assertEqual(result['results'], [])
        self.assertEqual(result['summary']['rejection_counts'], {'outside_city': 1, 'reviews_unknown': 1})

    def test_pagination_after_observed_path_page_preserves_same_query(self):
        page2 = SEARCH+'/page/2'
        page3 = SEARCH+'/page/3'
        pages = {CATALOG: links(SEARCH), SEARCH: synthetic_search([1], links(page2)),
                 page2: synthetic_search([2], links(page3)), page3: synthetic_search([3])}
        calls = []
        def fetch(url):
            calls.append(url)
            return synthetic_detail(url.rsplit('/', 1)[1]) if '/firm/' in url else pages[url]
        result = d.Reader(fetch=fetch).run(settings(query='', limit=4, until_target=True), lambda e: None, threading.Event())
        self.assertEqual([r['key'] for r in result['results']], ['2gis:1', '2gis:2', '2gis:3'])
        self.assertIn(page3, calls)
        self.assertEqual(result['summary']['reason'], 'coverage_limit')

    def test_observed_catalog_search_paging_dedup_and_cancel_resume(self):
        s = settings(query='', limit=3, until_target=True)
        pages = {CATALOG: links(SUB, SUB), SUB: links(CATALOG, SEARCH),
                 SEARCH: synthetic_search([1, 2], links('?page=2', '/moscow/search/NOT_OBSERVED_IN_CATALOG')),
                 SEARCH+'?page=2': synthetic_search([2, 3, 4])}
        calls = []
        stop = threading.Event()
        def fetch(url):
            calls.append(url)
            return pages[url] if '/firm/' not in url else synthetic_detail(url.rsplit('/', 1)[1])
        def callback(e):
            if e['progress']['accepted'] == 1: stop.set()
        reader = d.Reader(fetch=fetch, local_known=lambda: {'2gis:1'})
        first = reader.run(s, callback, stop)
        self.assertEqual(first['status'], 'cancelled')
        d.Reader._validate_resume(first['checkpoint'], s, d.search_urls(s))
        stop.clear()
        result = reader.run(s, lambda e: None, stop, first['checkpoint'])
        self.assertEqual(result['status'], 'completed')
        self.assertEqual([r['key'] for r in result['results']], ['2gis:2', '2gis:3', '2gis:4'])
        self.assertEqual(calls, [CATALOG, SUB, SEARCH, d.BASE+'/moscow/firm/2', SEARCH+'?page=2', d.BASE+'/moscow/firm/3', d.BASE+'/moscow/firm/4'])
        self.assertEqual(result['summary']['rejection_counts'], {'already_known': 1})

    def test_empty_settings_seed_catalog_preserve_empty_and_server_filters(self):
        import server
        for raw in (dict(query=''), dict(queries=[]), dict(query='ignored', queries=[])):
            s = settings(**raw)
            self.assertEqual(d.search_urls(s), [CATALOG])
            validated = server.validate_dgis_settings(s)
            self.assertEqual(validated['queries'], [])
            self.assertEqual(validated['query'], '')
        self.assertIn('/search/', d.search_urls(settings())[0])
        for kw in (dict(city='Казань'), dict(include_moscow_region=True), dict(hide_networks=True), dict(branches_enabled=True, branches_max=2)):
            with self.assertRaises(server.DgisSettingsError):
                server.validate_dgis_settings(settings(query='', **kw))

class CatalogManagerTests(unittest.TestCase):
    def test_empty_job_private_resume_and_profile_guard_in_temporary_store(self):
        import tempfile
        import contextlib
        import server
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as cleanup:
            store = server.Store(tmp)
            cleanup.callback(store.close)
            calls = []; first = [True]
            pages = {CATALOG: links(SUB), SUB: links(SEARCH), SEARCH: synthetic_search([1, 2])}
            def fetch(url):
                calls.append(url)
                return synthetic_detail(url.rsplit('/', 1)[1]) if '/firm/' in url else pages[url]
            class Reader:
                def run(inner, s, callback, event, resume=None):
                    def publish(change):
                        callback(change)
                        if first[0] and change['progress']['accepted'] == 1: event.set()
                    return d.Reader(fetch=fetch).run(s, publish, event, resume)
            factory_calls = []
            def factory(path):
                factory_calls.append(path)
                return Reader()
            manager = server.Manager(store, dgis_reader_factory=factory, dgis_profile_busy=lambda p: True)
            cleanup.callback(manager.close)
            raw = settings(query='', queries=[], limit=2, ranges_mode=True, until_target=True, finish_target=True)
            with patch('socket.socket', side_effect=AssertionError('NETWORK FORBIDDEN')):
                with self.assertRaises(server.Conflict): manager.start(dict(kind='dgis', settings=raw))
                self.assertEqual(store.jobs(), [])
                self.assertEqual(factory_calls, [])
                manager.dgis_profile_busy = lambda p: False
                job = manager.start(dict(kind='dgis', settings=raw)); manager.join()
                saved = store.get(job['id'])
                self.assertEqual(saved['status'], 'cancelled')
                self.assertEqual(saved['settings']['queries'], [])
                self.assertNotIn('checkpoint', saved)
                self.assertTrue(store.get_checkpoint(job['id'])['catalog_edges'])
                first[0] = False
                resumed = manager.resume(job['id']); manager.join()
                self.assertEqual(resumed['id'], job['id'])
                saved = store.get(job['id'])
                self.assertEqual(saved['status'], 'completed')
                self.assertEqual([r['key'] for r in saved['results']], ['2gis:1', '2gis:2'])
                self.assertEqual(calls.count(CATALOG), 1)

class CatalogTransportTests(unittest.TestCase):
    def test_catalog_rendering_toggle_preserves_strict_frontier_and_document(self):
        import test_dgis_transport as ft
        import dgis_transport as t
        for requested in (CATALOG, SUB):
            final = requested+'?immersive=on'
            self.assertTrue(t.public_url_allowed(final))
            self.assertTrue(t.same_public_document(requested, final))
            self.assertFalse(d.catalog_url_allowed(final))
            self.assertEqual(d.traversal_links(links(final), CATALOG), [])
            for bad in (requested+'?page=2', final+'&token=SECRET',
                        final+'&immersive=off', requested+';UNVERIFIED?immersive=on'):
                self.assertFalse(t.public_url_allowed(bad),bad)
                self.assertFalse(t.same_public_document(requested,bad),bad)
            page = ft.FakePage([dict(html=links(SEARCH), container=False)])
            original = page.goto
            def redirected(*args, **kw):
                response=original(*args, **kw); page.url=final; return response
            page.goto=redirected
            transport,_=ft.TransportTests.transport(self,page)
            result=transport.get(requested)
            self.assertEqual(result['url'], final)
            self.assertEqual(d.parse_catalog(result['html'], requested), [SEARCH])
        def fetch(url):
            if url==CATALOG:return dict(html=links(SEARCH),url=CATALOG+'?immersive=on')
            return synthetic_detail(1) if '/firm/' in url else synthetic_search([1])
        result=d.Reader(fetch=fetch).run(settings(query='',limit=1),lambda e:None,threading.Event())
        self.assertEqual(result['status'],'completed')

    def test_search_reconstruction_does_not_promote_hidden_ancestor_pagination(self):
        import test_dgis_transport as ft
        html = synthetic_search([1], '<div hidden>'+links(SEARCH+'?page=2')+'</div>'+links(SEARCH+'?page=3'))
        transport, _ = ft.TransportTests.transport(self, ft.FakePage([ft.frame(html, height=100, total=100)]))
        result = transport.get(SEARCH)
        self.assertEqual(d.traversal_links(result['html'], SEARCH), [SEARCH+'?page=3'])

    @unittest.skipUnless(__import__('os').environ.get('DGIS_TEST_LOCAL_BROWSER') == '1', 'opt-in TESTONLY local browser, no external network')
    def test_real_local_browser_computed_css_visibility_snapshot(self):
        import tempfile
        import time
        import dgis_transport as t
        from pathlib import Path
        from playwright.sync_api import sync_playwright
        # Real Chromium engine, synthetic DOM only; never navigates to 2GIS.
        with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
            context = pw.chromium.launch_persistent_context(str(Path(tmp)/'TESTONLY-profile'), channel='chrome', headless=True)
            try:
                context.route('**/*', lambda route: route.abort())
                page = context.pages[0]
                page.set_content('<style>.off {display:none}.invisible {visibility:hidden}.transparent {opacity:0}</style>'
                    +links(SUB)+'<div class="off">'+links(SEARCH+'DISPLAY')+'</div>'
                    +'<div class="invisible">'+links(SEARCH+'VISIBILITY')+'</div>'
                    +'<div class="transparent">'+links(SEARCH+'OPACITY')+'</div>')
                # Exercise the production _snapshot seam; only URL is substituted
                # because about:blank is deliberately not a public service URL.
                class LocalPage:
                    url = CATALOG
                    def evaluate(self, script): return page.evaluate(script)
                transport = t.PublicBrowserTransport(profile_dir=Path(tmp)/'unused', evidence_dir=Path(tmp)/'evidence')
                transport._page = LocalPage()
                state = transport._snapshot(time.monotonic()+10)
                self.assertEqual(d.parse_catalog(state['html'], CATALOG), [SUB])
            finally: context.close()

    def test_unknown_catalog_reports_catalog_not_detail_and_captcha_latches(self):
        import test_dgis_transport as ft
        import json
        page = ft.FakePage([dict(html='<h1>TESTONLY unknown layout</h1>', container=False)])
        transport, _ = ft.TransportTests.transport(self, page)
        with self.assertRaises(d.m.p.Unavailable): transport.get(CATALOG)
        report = json.loads(next(transport.evidence_dir.glob('failure-*.json')).read_text(encoding='utf8'))
        self.assertEqual(report['location_kind'], 'catalog')
        self.assertEqual(report['location']['path'], '/moscow/rubrics')
        self.assertEqual(page.navigations, [CATALOG])
        page = ft.FakePage([dict(html='Подтвердите, что вы не робот', container=False)])
        transport, _ = ft.TransportTests.transport(self, page)
        for _ in range(2):
            with self.assertRaises(d.m.p.Blocked): transport.get(CATALOG)
        self.assertEqual(page.navigations, [CATALOG])

    def test_catalog_redirect_cannot_change_requested_document(self):
        import test_dgis_transport as ft
        page = ft.FakePage([dict(html=links(SEARCH), container=False)])
        original = page.goto
        def redirected(*args, **kw):
            response = original(*args, **kw); page.url = SUB; return response
        page.goto = redirected
        transport, _ = ft.TransportTests.transport(self, page)
        with self.assertRaises(d.m.p.Unavailable): transport.get(CATALOG)

    def test_catalog_snapshot_without_guessing_scroll_or_detail_layout(self):
        import test_dgis_transport as ft
        import dgis_transport as t
        import json
        page = ft.FakePage([dict(html=links(SUB, SEARCH), container=False)])
        transport, pw = ft.TransportTests.transport(self, page)
        self.assertTrue(t.public_url_allowed(CATALOG))
        self.assertTrue(t.public_url_allowed(SUB))
        result = transport.get(CATALOG)
        self.assertEqual(d.parse_catalog(result['html'], CATALOG), [SUB, SEARCH])
        self.assertTrue(result['complete'])
        self.assertEqual(page.navigations, [CATALOG])
        evidence = json.loads(next(transport.evidence_dir.glob('*.json')).read_text(encoding='utf8'))
        self.assertEqual(evidence['catalog_links'], [SUB, SEARCH])
        self.assertEqual(evidence['rows'], [])
        self.assertEqual(pw.launches[0][1]['channel'], 'chrome')

if __name__ == '__main__':
    unittest.main()
