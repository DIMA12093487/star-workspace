"""Offline automatic bounded preparation regressions; no live database/network."""
import copy
import threading
import unittest
import contact_preparation as cp
import maps_reader as m
from test_preparation_completion import SETTINGS
from test_two_phase_collection import business, listing


class AutomaticPreparation(unittest.TestCase):
    def test_reader_drains_more_than_four_relevant_pages_past_global_budget(self):
        now = [0]
        calls = []
        def fetch(url):
            calls.append(url)
            if 'yandex.ru' in url: return listing([business(101)])
            now[0] += 40
            if url.endswith('/'):
                return ''.join('<a href="/contacts-%s">Contacts</a>' % n for n in range(6))
            return '<a href="mailto:team%s@example.com">Email</a>' % url[-1]
        out = m.Reader(fetch=fetch, sheets=lambda:set(), clock=lambda:now[0]).run(
            SETTINGS | dict(limit=1), lambda _:None, threading.Event())
        self.assertEqual(out['status'], 'completed')
        self.assertEqual(len(out['results'][0]['emails']), 6)
        state = out['results'][0]['contact_preparation']
        self.assertEqual(state['remaining'], 0)
        self.assertEqual(state['attempted'], 7)
        self.assertGreater(out['progress']['preparation_elapsed_seconds'], 180)

    def test_terminal_unavailable_is_not_pending_or_success_proof(self):
        def fetch(url):
            if 'yandex.ru' in url: return listing([business(n) for n in range(101,111)])
            if 'business101.' not in url: raise m.p.Unavailable('TESTONLY challenge')
            return '<p>TESTONLY public</p>'
        out = m.Reader(fetch=fetch, sheets=lambda:set()).run(SETTINGS, lambda _:None, threading.Event())
        self.assertEqual(out['status'], 'completed')
        self.assertEqual(out['summary']['preparation_pending'], 0)
        self.assertEqual(out['summary']['collection']['prepared'], 10)
        self.assertEqual(out['summary']['collection']['partial'], 9)
        self.assertFalse(out['results'][1]['contact_preparation']['complete'])
        self.assertEqual(out['results'][1]['contact_preparation']['remaining'], 0)

    def test_legacy_one_ready_nine_unavailable_are_exhausted(self):
        rows = [dict(preparation_status='ready')]
        for n in range(9):
            url = 'https://example.com/%s' % n
            rows.append(dict(preparation_status='partial', contact_preparation=dict(
                version=1, complete=False, queue=[], visited=[url], social_cache={},
                sources={url:dict(family='website',status='unavailable',attempts=1,history=[])})))
        self.assertEqual(sum(cp.preparation_remaining(r)>0 for r in rows), 0)
        self.assertEqual(sum(r['preparation_status']=='partial' for r in rows), 9)

    def test_social_slices_drain_and_transport_failure_is_terminal(self):
        row = dict(telegram=['https://t.me/company%02d' % n for n in range(11)])
        calls = []
        def fetch(url):
            calls.append(url)
            if url.endswith('10'): raise OSError('TESTONLY truncated response')
            return '<div class="tgme_page_description">Public company</div>'
        cp.drain_contacts(row, fetch=fetch, max_social_pages=3)
        self.assertEqual(len(calls), 11)
        state = row['contact_preparation']
        self.assertEqual(state['attempted'], 11)
        self.assertEqual(state['remaining'], 0)
        self.assertEqual(state['unavailable'], 1)
        self.assertFalse(state['complete'])
        cp.drain_contacts(row, fetch=lambda u:self.fail('automatic retry '+u))

    def test_zero_progress_expiry_stops_durably_instead_of_spinning(self):
        row = dict(site='https://example.com/')
        saved = []
        tick = [0]
        def clock():
            tick[0] += 61
            return tick[0]
        cp.drain_contacts(row, fetch=lambda u:self.fail('expired fetch'), clock=clock,
                          persist=lambda:saved.append(copy.deepcopy(row)))
        self.assertEqual(saved[-1]['contact_preparation']['stop_reason'], 'no_progress')
        self.assertEqual(saved[-1]['contact_preparation']['remaining'], 1)
        self.assertFalse(saved[-1]['contact_preparation']['complete'])

    def test_pipeline_qualification_waits_for_later_contact_slice(self):
        calls = []
        def fetch(url):
            calls.append(url)
            if 'yandex.ru' in url: return listing([business(101)])
            if url.endswith('/'):
                return ''.join('<a href="/contacts-%s">Contacts</a>' % n for n in range(6))
            if url.endswith('5'): return '<a href="mailto:late@example.com">Mail</a>'
            return '<p>Public contacts page</p>'
        out = m.Reader(fetch=fetch, sheets=lambda:set(), contact_workers=1,
                       contact_fetch_factory=lambda:fetch).run(
            SETTINGS | dict(limit=1, email_required=True), lambda _:None, threading.Event())
        self.assertEqual(out['status'], 'completed')
        self.assertEqual(out['results'][0]['emails'], ['late@example.com'])
        self.assertEqual(out['results'][0]['contact_preparation']['remaining'], 0)

    def test_resume_terminal_unavailable_never_retries(self):
        def fetch(url):
            if 'yandex.ru' in url: return listing([business(n) for n in range(101,111)])
            if 'business101.' not in url: raise m.p.Unavailable('TESTONLY challenge')
            return '<p>Public</p>'
        first = m.Reader(fetch=fetch, sheets=lambda:set()).run(SETTINGS, lambda _:None, threading.Event())
        resumed = m.Reader(fetch=lambda u:self.fail('implicit retry '+u), sheets=lambda:set()).run(
            SETTINGS, lambda _:None, threading.Event(), resume=copy.deepcopy(first['checkpoint']))
        self.assertEqual(resumed['status'], 'completed')
        self.assertEqual(resumed['summary']['preparation_pending'], 0)
        self.assertFalse(resumed['results'][1]['contact_preparation']['complete'])

    def test_expiry_before_identity_attempt_is_pending_not_complete(self):
        row = dict(key='org:123', maps_url='https://yandex.ru/maps/org/test/123/')
        now = [0]
        def clock():
            now[0] += 61
            return now[0]
        cp.prepare_contacts(row, fetch=lambda u:self.fail('expired fetch'), clock=clock)
        self.assertFalse(row['contact_preparation']['complete'])
        self.assertEqual(row['contact_preparation']['attempted'], 0)
        self.assertEqual(row['contact_preparation']['remaining'], 1)

    def test_legacy_pending_social_is_not_lost_with_empty_website_queue(self):
        row = dict(preparation_status='partial', telegram=['https://t.me/testcompany'],
                   contact_preparation=dict(version=1, sources={}, queue=[], visited=[], social_cache={}, complete=False))
        self.assertEqual(cp.preparation_remaining(row), 1)

    def test_company_cap_survives_slices_and_resumes(self):
        row = dict(site='https://example.com/')
        calls = []
        def fetch(url):
            calls.append(url)
            return ''.join('<a href="/contacts-%s">Contacts</a>' % n for n in range(30))
        cp.drain_contacts(row, fetch=fetch, max_site_pages=2)
        self.assertEqual(len(calls), 12)
        state = row['contact_preparation']
        self.assertEqual(state['remaining'], 0)
        self.assertGreater(state['limited_count'], 0)
        self.assertFalse(state['complete'])
        cp.drain_contacts(row, fetch=lambda u:self.fail('cap reset on resume'))
        self.assertEqual(state['attempted'], 12)

    def test_cancel_persists_current_slice_and_never_fetches_after_stop(self):
        row = dict(site='https://example.com/')
        calls = []; saved = []
        def fetch(url):
            calls.append(url)
            return '<a href="/contacts">Contacts</a>'
        def check():
            if calls: raise m.p.Stopped('TESTONLY cancelled')
        with self.assertRaises(m.p.Stopped):
            cp.drain_contacts(row, fetch=fetch, check=check, persist=lambda:saved.append(copy.deepcopy(row)))
        self.assertEqual(len(calls), 1)
        self.assertEqual(saved[-1]['contact_preparation']['remaining'], 1)
        cp.drain_contacts(row, fetch=lambda u:calls.append(u) or '<p>Public</p>')
        self.assertEqual(len(calls), 2)
        self.assertTrue(row['contact_preparation']['complete'])

if __name__ == '__main__': unittest.main()
