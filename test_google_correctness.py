"""Offline Google correctness regressions; no real browser/profile/network."""
import threading
import unittest
from unittest.mock import patch
import google_maps_reader as g

URL='https://www.google.com/maps/place/Example/data=!1s0x1:0x1'
SEARCH='<a href="'+URL+'">Example</a>'
DETAIL='<h1>Example</h1><span data-item-id="address" aria-label="Адрес: Шатура"></span>'
SETTINGS=dict(city='Шатура',limit=1,rating_enabled=False,reviews_enabled=False,branches_enabled=False,site_enabled=False)

class Correctness(unittest.TestCase):
    def test_selected_main_header_never_borrows_recommendations(self):
        seed=g.parse_search(SEARCH)[0]
        rec='<section><h1>Other</h1><span aria-label="5 stars"></span><span aria-label="900 reviews"></span></section>'
        main='<div role="main" aria-label="Example"><div class="TIHn2"><h1>Example</h1><span aria-label="4,2-звездочные"></span></div>'+rec+'<span data-item-id="address" aria-label="Адрес: Шатура"></span></div>'
        for text in (rec+main,main+rec):
            row=g.parse_detail(text,seed)
            self.assertEqual(row['name'],'Example')
            self.assertEqual(row['rating'],4.2)
            self.assertIsNone(row['reviews'])
        with self.assertRaises(g.m.p.Unavailable):
            g.parse_detail('<div role="main" aria-label="Current"><h1>Stale</h1></div>',seed)

    def test_metrics_are_exact_localized_and_conflicts_stay_unknown(self):
        seed=g.parse_search(SEARCH)[0]
        for label,expected in [('1,234 reviews',1234),('1\u202f234 отзыва',1234),('1,2 reviews',None),('1 23 отзыва',None)]:
            row=g.parse_detail(DETAIL+'<span aria-label="'+label+'"></span>',seed)
            self.assertEqual(row['reviews'],expected,label)
        row=g.parse_detail(DETAIL+'<span aria-label="4 stars"></span><span aria-label="5 stars"></span>',seed)
        self.assertIsNone(row['rating'])

    def test_site_reject_avoids_website_but_passing_candidate_gets_contacts(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            if '/search/' in url:return SEARCH
            if '/maps/place/' in url:return DETAIL+'<a data-item-id="authority" href="https://example.org">site</a>'
            return '<a href="mailto:sales@example.org">contact</a>'
        out=g.Reader(fetch=fetch).run(SETTINGS|dict(site_enabled=True,site_mode='without',contact_filters_version=1),lambda e:None,threading.Event())
        self.assertNotIn('https://example.org',calls)
        self.assertEqual(out['summary']['rejection_counts'],{'site_filter':1})
        out=g.Reader(fetch=fetch).run(SETTINGS|dict(email_required=True,contact_filters_version=1),lambda e:None,threading.Event())
        self.assertEqual(out['results'][0]['emails'],['sales@example.org'])

    def test_cached_auth_has_timestamp_and_expires_without_opening_profile(self):
        from google_maps_auth import GoogleMapsAuthService
        with patch('google_maps_auth.time.time',return_value=1000):
            service=GoogleMapsAuthService('unused',profile_busy=lambda p:False)
            service._set('connected','ok')
            state=service.status()
            self.assertEqual(state.get('checked_at'),1000)
            self.assertEqual(state.get('health'),'verified')
        with patch('google_maps_auth.time.time',return_value=1401):
            state=service.status()
            self.assertTrue(state['connected'])
            self.assertEqual(state['health'],'stale')
            self.assertEqual(state['checked_at'],1000)

    def test_owned_transport_checks_session_once_and_reports_health(self):
        from unittest.mock import MagicMock
        from pathlib import Path
        t=g.PublicBrowserTransport(profile_dir=Path('unused'))
        t.pw=MagicMock();t.context=MagicMock();t.page=MagicMock()
        t.page.url=URL;t.page.goto.return_value=None;t.page.evaluate.return_value={'ready':True,'metrics':True}
        reports=[];t.session_health_callback=reports.append
        with patch('google_maps_auth.LoginBrowser.signed_in',return_value=True) as signed:
            t._navigate(URL)
            t._navigate(URL)
            self.assertEqual(signed.call_count,1)
            self.assertEqual(reports,[True])
        t=g.PublicBrowserTransport(profile_dir=Path('unused'))
        t.pw=MagicMock();t.context=MagicMock();t.page=MagicMock()
        t.page.url=URL;t.page.goto.return_value=None;t.page.evaluate.return_value={'ready':True,'metrics':True};t.session_health_callback=reports.append
        with patch('google_maps_auth.LoginBrowser.signed_in',return_value=False):
            with self.assertRaises(g.m.p.Unavailable):t._navigate(URL)
        self.assertEqual(reports,[True,False])

    def test_reader_health_callback_updates_cached_auth_without_identity(self):
        from google_maps_auth import GoogleMapsAuthService
        service=GoogleMapsAuthService('unused',profile_busy=lambda p:False)
        service._set('connected','ok')
        class Transport:
            def __init__(self,*a,**kw):self.search_diagnostics=[]
            def iter_search_batches(self,url):
                self.session_health_callback(False)
                raise g.m.p.Unavailable('login expired')
                yield ''
            def close(self):pass
            def get(self,url):raise AssertionError('no detail')
        with patch.object(g,'PublicBrowserTransport',Transport):
            reader=g.Reader(profile_dir='unused',session_health_callback=service.record_session_health)
            out=reader.run(SETTINGS,lambda e:None,threading.Event())
        self.assertFalse(service.status()['connected'])
        self.assertEqual(service.status()['health'],'unconfirmed')
        self.assertFalse(out['summary']['source_retryable'])

    def test_real_navigation_waits_for_bound_main_and_bounded_metric_readiness(self):
        from unittest.mock import MagicMock
        t=g.PublicBrowserTransport();t.pw=MagicMock();t.page=MagicMock();t.page.url=URL
        t.page.goto.return_value=None
        t.page.evaluate.side_effect=[{'ready':False},{'ready':True,'metrics':False},{'ready':True,'metrics':True}]
        t._navigate(URL)
        self.assertEqual(t.page.evaluate.call_count,3)
        self.assertEqual(t.page.wait_for_timeout.call_count,2)
        t.page.evaluate.side_effect=None;t.page.evaluate.return_value={'ready':False}
        with self.assertRaises(g.m.p.Unavailable):t._navigate(URL)
        self.assertLessEqual(t.page.evaluate.call_count,63)

    def test_navigation_retries_one_request_timeout_never_429(self):
        from unittest.mock import MagicMock
        from playwright.sync_api import TimeoutError as BrowserTimeout
        t=g.PublicBrowserTransport();t.pw=MagicMock();t.search_page=MagicMock()
        t.search_page.url='https://www.google.com/maps/search/test'
        t.search_page.locator.return_value.inner_text.return_value='Loading'
        t.search_page.goto.side_effect=[BrowserTimeout('timeout'),None]
        t._navigate(t.search_page.url,search=True)
        self.assertEqual(t.search_page.goto.call_count,2)
        t.search_page.goto.side_effect=None;t.search_page.goto.return_value.status=429
        with self.assertRaises(g.m.p.Blocked):t._navigate(t.search_page.url,search=True)
        self.assertEqual(t.search_page.goto.call_count,3)

    def test_timeout_after_429_response_is_latched_without_retry(self):
        from unittest.mock import MagicMock
        from playwright.sync_api import TimeoutError as BrowserTimeout
        t=g.PublicBrowserTransport();t.pw=MagicMock();t.search_page=MagicMock()
        page=t.search_page;page.url='https://www.google.com/maps/search/test'
        page.locator.return_value.inner_text.return_value='Loading'
        listeners={}
        page.on.side_effect=lambda event,callback:listeners.update({event:callback})
        def timeout(*a,**kw):
            if 'response' in listeners:
                response=MagicMock();response.status=429;response.url=page.url
                listeners['response'](response)
            raise BrowserTimeout('timeout')
        page.goto.side_effect=timeout
        with self.assertRaises(g.m.p.Blocked):t._navigate(page.url,search=True)
        self.assertEqual(page.goto.call_count,1)
        with self.assertRaises(g.m.p.Blocked):t._navigate(page.url,search=True)
        self.assertEqual(page.goto.call_count,1)

    def test_cancel_during_readiness_preserves_pending_as_cancelled(self):
        stop=threading.Event()
        def fetch(url):
            if '/search/' in url:return SEARCH
            stop.set();raise g.m.p.Unavailable('readiness interrupted')
        out=g.Reader(fetch=fetch).run(SETTINGS,lambda e:None,stop)
        self.assertEqual(out['status'],'cancelled')
        self.assertEqual(out['summary']['reason'],'cancelled')
        self.assertEqual(out['checkpoint']['pending'][0]['maps_url'],URL)
        self.assertEqual(out['checkpoint']['seen'],[])

    def test_timeout_checkpoint_resumes_same_fifo_without_losing_state(self):
        def fail(url):
            if '/search/' in url:return SEARCH
            raise TimeoutError('request timed out')
        first=g.Reader(fetch=fail).run(SETTINGS,lambda e:None,threading.Event())
        self.assertTrue(first['checkpoint']['source_retryable'])
        self.assertTrue(first['summary']['source_retryable'])
        self.assertEqual(first['checkpoint']['seen'],[])
        calls=[]
        def good(url):calls.append(url);return DETAIL
        out=g.Reader(fetch=good).run(SETTINGS,lambda e:None,threading.Event(),resume=first['checkpoint'])
        self.assertEqual(out['status'],'completed')
        self.assertEqual(calls,[URL])
        self.assertEqual(out['progress']['reviewed'],1)
        self.assertFalse(out['summary']['source_retryable'])
