"""Offline browser protocol tests; never launch Chrome or use a live profile."""
import importlib.util
import threading
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from test_dgis_reader import CAPTURE, synthetic_search, synthetic_detail

SEARCH = 'https://2gis.ru/moscow/search/%D0%9C%D0%B5%D0%B1%D0%B5%D0%BB%D1%8C'

class FakePage:
    def __init__(self, frames, statuses=None):
        self.frames = frames; self.index = 0; self.statuses = statuses or [200]
        self.navigations = []; self.url = ''; self.clicked = 0
    def goto(self, url, **kw):
        self.url = url; self.navigations.append(url)
        return SimpleNamespace(status=self.statuses[min(len(self.navigations)-1, len(self.statuses)-1)])
    def evaluate(self, script):
        if 'scrollTop =' in script:
            self.index = min(self.index+1, len(self.frames)-1); return
        return self.frames[self.index]
    def wait_for_timeout(self, ms): pass
    def locator(self, selector):
        self.selectors = getattr(self, 'selectors', [])+[selector]
        return self
    def filter(self, **kw): return self
    def count(self): return getattr(self, 'buttons', 0)
    def click(self, **kw):
        self.clicked += 1
        self.index = min(self.index+1, len(self.frames)-1)
    def on(self, *args): pass

class FakeContext:
    def __init__(self, page): self.page = page; self.pages = [page]; self.closed = False
    def new_page(self): return self.page
    def route(self, *args): self.route_args = args
    def on(self, *args): pass
    def close(self): self.closed = True
    def set_default_timeout(self, timeout): pass

class FakePlaywright:
    def __init__(self, page):
        self.context = FakeContext(page); self.chromium = self; self.launches = []; self.stopped = False
    def start(self): return self
    def launch_persistent_context(self, profile, **kwargs):
        self.launches.append((profile, kwargs)); return self.context
    def stop(self): self.stopped = True

def frame(html, top=0, height=866, total=4263):
    return dict(html=html, container=True, top=top, height=height, total=total)

class TransportTests(unittest.TestCase):
    def transport(self, page, **kwargs):
        import dgis_transport as t
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        pw = FakePlaywright(page)
        obj = t.PublicBrowserTransport(profile_dir=Path(tmp.name)/'dedicated', evidence_dir=Path(tmp.name)/'evidence', pace_seconds=0, settle_ms=0, playwright_factory=lambda: pw, **kwargs)
        self.addCleanup(obj.close)
        return obj, pw

    def test_rubric_route_strict_whitelist_and_document_identity(self):
        import dgis_reader as d
        import dgis_transport as t
        route = SEARCH+'/rubricId/131'
        for suffix in ('', '?page=2', '/page/2', '?immersive=on&m=37,55/12', '/page/2?page=2&immersive=off'):
            self.assertTrue(t.public_url_allowed(route+suffix), suffix)
            self.assertTrue(t.same_public_document(route+suffix, route+suffix))
        bad = [route+s for s in ('/unknown', '/page/0', '/page/x', '/page/2/extra',
               ';token', '#fragment', '?token=x', '?page=0', '?page=x', '?page=2&page=2',
               '?immersive=on&immersive=off', '?page=%32', '?page=2&', '?page=2&&immersive=on')]
        bad += [SEARCH+'/rubricId/'+i for i in ('0', '01', '-1', 'x', '131token', '%31', '')]
        bad += [route.replace('https://2gis.ru', host) for host in ('http://2gis.ru', 'https://evil.test', 'https://2gis.ru.evil.test', 'https://user@2gis.ru')]
        bad += [route.replace('/moscow/', '/kazan/')]
        bad += [d.BASE+'/moscow/search/'+term+'/rubricId/131' for term in ('bad%2Fpath', 'bad%5Cpath', 'bad%252Fpath', 'bad%ZZ', 'bad%2', '..', '%2E%2E', 'bad;token', 'bad:token', 'bad/path')]
        for url in bad:
            with self.subTest(url=url):
                self.assertFalse(t.public_url_allowed(url))
                self.assertFalse(d.search_url_allowed(url, [route]))
                self.assertEqual(d.traversal_links('<a href="'+url+'">TESTONLY</a>', d.BASE+'/moscow/rubrics'), [])
        for final in (route.replace('/131', '/232'), SEARCH, route+'?page=2', route+'/page/1'):
            self.assertFalse(t.same_public_document(route, final), final)
        self.assertFalse(t.same_public_document(route+'/page/2', route+'/page/2?page=3'))
        self.assertTrue(t.same_public_document(route+'?page=2', route+'?page=2&immersive=on'))
        page = FakePage([frame(synthetic_search([1]), height=100, total=100)])
        transport, _ = self.transport(page)
        self.assertEqual(len(d.parse_search(transport.get(route)['html'])), 1)

    def test_rubric_transport_rejects_changed_term_id_or_effective_page(self):
        import dgis_transport as t
        import dgis_reader as d
        route = SEARCH+'/rubricId/131'
        for requested, final in ((route, route.replace('/131', '/232')),
                                 (route, route.replace('/search/', '/search/OTHER')),
                                 (route+'?page=2', route+'?page=3'),
                                 (route+'/page/2', route+'/page/2?page=3'),
                                 (SEARCH, route)):
            page = FakePage([frame(synthetic_search([1]), height=100, total=100)])
            original = page.goto
            def redirected(*args, **kw):
                response = original(*args, **kw); page.url = final; return response
            page.goto = redirected
            transport, _ = self.transport(page)
            with self.subTest(final=final), self.assertRaises(d.m.p.Unavailable): transport.get(requested)
        self.assertTrue(t.same_public_document(route, route+'?immersive=on'))

    def test_failure_preserves_safe_catalog_path_without_redirect_secrets(self):
        import json
        import dgis_reader as d
        cases=[
            ('https://2gis.ru/moscow/rubrics?immersive=on','catalog','/moscow/rubrics'),
            ('https://2gis.ru/moscow/rubrics/subrubrics/110539?m=37,55/10','catalog','/moscow/rubrics/subrubrics/110539'),
            ('https://2gis.ru/moscow/rubrics/subrubrics/110539?token=SECRET','non_public','/moscow/rubrics/subrubrics/110539'),
            ('https://2gis.ru/moscow/rubrics/subrubrics/110539;SECRET?immersive=on','non_public',None),
            ('https://captcha.2gis.ru/form/SECRET?token=SECRET','non_public',None),
        ]
        for url,kind,path in cases:
            with self.subTest(url=url):
                page=FakePage([]);page.url=url;transport,_=self.transport(page)
                transport._page=page
                transport._failure_evidence(d.m.p.Unavailable('SECRET'),SimpleNamespace(status=200))
                report=json.loads(next(transport.evidence_dir.glob('failure-*.json')).read_text())
                self.assertEqual(report['location_kind'],kind)
                self.assertEqual(report['location']['path'],path)
                self.assertNotIn('SECRET',json.dumps(report))

    def test_failure_evidence_keeps_status_and_browser_code_without_exception_urls(self):
        import json
        import dgis_reader as d
        page=FakePage([],statuses=[404]);t,_=self.transport(page)
        with self.assertRaises(d.m.p.Unavailable):t.get(SEARCH)
        reports=list(t.evidence_dir.glob('failure-*.json'))
        self.assertEqual(len(reports),1)
        self.assertEqual(json.loads(reports[0].read_text())['navigation_status'],404)
        self.assertEqual(json.loads(reports[0].read_text())['location']['path'],'/moscow/search/%D0%9C%D0%B5%D0%B1%D0%B5%D0%BB%D1%8C')
        def broken(*args,**kwargs):raise RuntimeError('net::ERR_FAILED https://captcha.2gis.ru/form?token=SECRET')
        page.goto=broken
        with self.assertRaises(d.m.p.Unavailable):t.get(SEARCH)
        text=''.join(p.read_text() for p in t.evidence_dir.glob('failure-*.json'))
        self.assertNotIn('SECRET',text);self.assertIn('ERR_FAILED',text)

    def test_observed_immersive_interface_redirect_does_not_abort_public_search(self):
        from dgis_transport import public_url_allowed
        import dgis_reader as d
        url=SEARCH+'?immersive=on'
        self.assertTrue(public_url_allowed(url))
        self.assertTrue(public_url_allowed(SEARCH+'?immersive=0'))
        self.assertFalse(public_url_allowed(SEARCH+'?immersive=on&token=SECRET'))
        self.assertFalse(public_url_allowed(SEARCH+'?immersive=on&immersive=off'))
        self.assertFalse(public_url_allowed(SEARCH+'?immersive=https%3A%2F%2Fevil.test'))
        page=FakePage([frame(synthetic_search(['4504128908747713']),top=0,height=866,total=866)]);goto=page.goto
        def redirected(*args,**kwargs):
            response=goto(*args,**kwargs);page.url=url;return response
        page.goto=redirected;t,_=self.transport(page)
        self.assertEqual(len(d.parse_search(t.get(SEARCH)['html'])),1)

    def test_observed_map_view_query_is_valid_but_extra_query_is_not(self):
        import dgis_transport as t
        import json
        observed=json.loads((CAPTURE/'search-1.json').read_text(encoding='utf8'))['url']
        self.assertTrue(t.public_url_allowed(observed))
        self.assertFalse(t.public_url_allowed(observed+'&unknown=value'))
        self.assertFalse(t.public_url_allowed(SEARCH+'?m=500,55/20'))
        self.assertFalse(t.public_url_allowed(SEARCH+'?m=37,55/20&m=37,55/20'))

    def test_nonessential_third_party_response_is_not_a_source_block(self):
        t,_=self.transport(FakePage([]))
        t._response(SimpleNamespace(status=403,url='https://ads.example.test/pixel'))
        self.assertFalse(t._blocked)
        t._response(SimpleNamespace(status=429,url='https://catalog.api.2gis.com/3.0/items'))
        self.assertTrue(t._blocked)

    def test_route_ownership_does_not_dereference_unassigned_page(self):
        t,_=self.transport(FakePage([]));calls=[]
        request=SimpleNamespace(url=SEARCH,is_navigation_request=lambda:True,frame=SimpleNamespace(parent_frame=None))
        route=SimpleNamespace(request=request,continue_=lambda:calls.append('continue'),abort=lambda:calls.append('abort'))
        t._route(route)
        self.assertEqual(calls,['continue'])
        request.url='https://evil.test/'
        t._route(route)
        self.assertEqual(calls,['continue','abort'])

    def test_aborted_captcha_navigation_keeps_block_classification(self):
        import dgis_reader as d
        page=FakePage([]);t,_=self.transport(page)
        def goto(url,**kwargs):
            page.navigations.append(url)
            request=SimpleNamespace(url='https://captcha.2gis.ru/form',is_navigation_request=lambda:True,frame=SimpleNamespace(parent_frame=None))
            t._route(SimpleNamespace(request=request,abort=lambda:None,continue_=lambda:None))
            raise RuntimeError('TESTONLY browser navigation aborted')
        page.goto=goto
        with self.assertRaises(d.m.p.Blocked):t.get(SEARCH)
        self.assertTrue(t._blocked);self.assertEqual(len(page.navigations),1)

    def test_real_capture_owned_context_and_complete_window(self):
        self.assertIsNotNone(importlib.util.find_spec('dgis_transport'), 'real transport module required')
        import dgis_reader as d
        html = (CAPTURE/'fresh-search.html').read_text(encoding='utf8')
        page = FakePage([frame(html), frame(html, top=3397)])
        t, pw = self.transport(page)
        self.assertEqual(pw.launches, [])
        result = t.get(SEARCH)
        self.assertTrue(result['complete'])
        self.assertEqual(len(d.parse_search(result['html'])), 12)
        self.assertEqual(len(pw.launches), 1)
        self.assertEqual(pw.launches[0][1]['channel'], 'chrome')
        self.assertTrue(list(t.evidence_dir.glob('*.json')))
        t.close(); self.assertTrue(pw.context.closed); self.assertTrue(pw.stopped)

    def test_hydration_wait_and_generic_failure_retry(self):
        class Hydrating(FakePage):
            def wait_for_timeout(self, ms):
                self.ticks = getattr(self, 'ticks', 0)+1
                if self.ticks > 1: self.index = 1
        page = Hydrating([dict(html='<html><body>Loading</body></html>', container=False), frame(synthetic_search([1]), top=0, height=100, total=100)])
        t, _ = self.transport(page)
        self.assertTrue(t.get(SEARCH)['complete'])
        class RetryPage(FakePage):
            def goto(self, *args, **kwargs):
                response = super().goto(*args, **kwargs)
                if len(self.navigations) > 1: self.index = 1
                return response
        page = RetryPage([dict(html='<p>Что-то пошло не так</p>', container=False), frame(synthetic_search([1]), height=100, total=100)])
        t, _ = self.transport(page)
        self.assertTrue(t.get(SEARCH)['complete'])
        self.assertEqual(len(page.navigations), 2)

    def test_captcha_never_retried_and_owned_phone_control(self):
        import dgis_reader as d
        page = FakePage([frame('<p>Подтвердите, что вы не робот</p>')])
        t, _ = self.transport(page)
        for _ in range(2):
            with self.assertRaises(d.m.p.Blocked): t.get(SEARCH)
        self.assertEqual(len(page.navigations), 1)
        html = (CAPTURE/'detail-1.html').read_text(encoding='utf8')
        # Synthetic revealed number is only a UI-contract test, not real data.
        import re
        revealed = re.sub(r'href="tel:[^"]+"', 'href="tel:+74951234567"', html).replace('+7 (495) 2... ', '+7 (495) 123-45-67')
        page = FakePage([dict(html=html), dict(html=revealed)]); page.buttons = 1
        t, _ = self.transport(page)
        result = t.get('https://2gis.ru/moscow/firm/4504128908747713')
        row = d.parse_detail(result['html'], d.firm(result['url']))
        self.assertEqual(page.clicked, 1)
        self.assertEqual(page.selectors[0], 'h1')
        self.assertTrue(page.selectors[1].startswith('xpath=ancestor::'))
        self.assertEqual(row['phones'], ['+74951234567'])
        self.assertEqual(row['reviews'], 629)

    def test_wrong_thread_and_closed_transport(self):
        import dgis_reader as d
        page = FakePage([frame(synthetic_search([1]), height=100, total=100)])
        t, _ = self.transport(page)
        t.get(SEARCH)
        errors = []
        def other():
            try: t.get(SEARCH)
            except Exception as e: errors.append(e)
        thread = threading.Thread(target=other); thread.start(); thread.join()
        self.assertIsInstance(errors[0], RuntimeError)
        t.close()
        with self.assertRaises(d.m.p.Unavailable): t.get(SEARCH)

    def test_virtual_frames_preserve_front_not_only_tail(self):
        import dgis_reader as d
        page = FakePage([frame(synthetic_search([1])), frame(synthetic_search([2]), top=3397)])
        t, _ = self.transport(page)
        result = t(SEARCH)
        self.assertEqual([r['firm_id'] for r in d.parse_search(result['html'])], ['1','2'])
        self.assertTrue(result['complete'])

    def test_unknown_layout_and_bounded_partial(self):
        import dgis_reader as d
        t, _ = self.transport(FakePage([dict(html=synthetic_search([1]), container=False)]))
        with self.assertRaises(d.m.p.Unavailable): t.get(SEARCH)
        t, _ = self.transport(FakePage([frame(synthetic_search([1]))]), max_scroll_steps=2)
        self.assertFalse(t.get(SEARCH)['complete'])

    def test_block_latch_cancel_and_whitelist(self):
        import dgis_reader as d
        t, pw = self.transport(FakePage([frame(synthetic_search([1]))], [429]))
        for _ in range(2):
            with self.assertRaises(d.m.p.Blocked): t.get(SEARCH)
        self.assertEqual(len(pw.context.page.navigations), 1)
        for url in ('http://2gis.ru/moscow/firm/1', 'https://2gis.ru.evil.test/moscow/firm/1', 'https://2gis.ru/moscow/firm/1?secret=x', 'https://2gis.ru/api/search', 'https://2gis.ru/moscow/search//page/2'):
            t, pw = self.transport(FakePage([]))
            with self.subTest(url=url), self.assertRaises(ValueError): t.get(url)
            self.assertEqual(pw.launches, [])
        cancel = threading.Event(); cancel.set()
        t, pw = self.transport(FakePage([]), cancel=cancel)
        with self.assertRaises(d.m.p.Stopped): t.get(SEARCH)
        self.assertEqual(pw.launches, [])

if __name__ == '__main__': unittest.main()
