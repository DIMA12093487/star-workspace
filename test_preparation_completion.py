"""Deterministic offline preparation budget/continuation regressions."""
import copy
import json
import threading
import unittest
from unittest.mock import patch
import maps_reader as m
from test_two_phase_collection import business, listing

SETTINGS = dict(query='TESTONLY', city='Москва', limit=10, ranges_mode=True,
                until_target=True, finish_target=True, branches_enabled=False,
                budget_seconds=180, contact_filters_version=1)

class PreparationCompletion(unittest.TestCase):
    def test_preparation_drains_past_search_budget_without_city_rescan(self):
        now = [0]
        calls = []
        def fetch(url):
            calls.append(url)
            if 'yandex.ru' in url:
                return listing([business(n) for n in range(101,111)])
            now[0] += 100
            return '<p>TESTONLY</p>'
        first = m.Reader(fetch=fetch, sheets=lambda:set(), clock=lambda:now[0]).run(
            SETTINGS, lambda _:None, threading.Event())
        # Search time budget no longer leaves ordinary preparation for the user.
        self.assertEqual(first['progress']['prepared'], 10)
        self.assertEqual(first['status'], 'completed')
        self.assertEqual(first['summary']['preparation_pending'], 0)
        original = copy.deepcopy(first['results'])
        def resumed_fetch(url):
            self.fail('exhausted checkpoint must not refetch: '+url)
        resumed = m.Reader(fetch=resumed_fetch, sheets=lambda:set(), clock=lambda:now[0]).run(
            SETTINGS, lambda _:None, threading.Event(), resume=json.loads(json.dumps(first['checkpoint'])))
        self.assertEqual(resumed['status'], 'completed')
        self.assertEqual(resumed['progress']['prepared'], 10)
        self.assertEqual(resumed['summary']['preparation_pending'], 0)
        self.assertEqual(resumed['results'][0], original[0])
        self.assertEqual([r['key'] for r in resumed['results']], [r['key'] for r in original])
        self.assertGreaterEqual(resumed['progress']['preparation_elapsed_seconds'], 200)

    def test_unavailable_attempts_are_not_nine_unprocessed_companies(self):
        def fetch(url):
            if 'yandex.ru' in url:
                return listing([business(n) for n in range(101,111)])
            if 'business101.' not in url:
                raise m.p.Unavailable('TESTONLY bounded website unavailable')
            return '<p>TESTONLY</p>'
        out = m.Reader(fetch=fetch, sheets=lambda:set()).run(SETTINGS, lambda _:None, threading.Event())
        self.assertEqual(out['status'], 'completed')
        self.assertEqual(out['summary']['preparation_pending'], 0)
        self.assertEqual(out['progress']['prepared'], 10)
        self.assertEqual(out['summary']['collection']['ready'], 1)
        self.assertEqual(out['summary']['collection']['partial'], 9)
        self.assertEqual([r['preparation_outcome'] for r in out['results']], ['completed'] + ['unavailable']*9)
        self.assertTrue(all(r['phones'] for r in out['results']))

    def test_bounded_relevant_pages_and_existing_v2_public_social_contacts(self):
        calls = []
        def fetch(url):
            calls.append(url)
            if 'yandex.ru' in url: return listing([business(101)])
            if url == 'https://business101.example/':
                return '<a href="/contacts">Contacts</a><a href="/contact-team">Contacts team</a><a href="/contact-third">Contact</a><a href="/contact-fourth">Contact</a><a href="https://other.example/contacts">Contacts</a>'
            if url.endswith('/contacts'): return '<a href="/contacts">Contacts</a><p>TESTONLY</p>'
            if url.endswith('/contact-team'): return '<a href="https://t.me/testcompany">TG</a>'
            if url.endswith('/contact-third'): return '<a href="mailto:office@business101.example">Office</a>'
            if url.endswith('/contact-fourth'): return '<p>TESTONLY final relevant page</p>'
            if url == 'https://t.me/testcompany':
                return '<div class="tgme_page_description">Manager @testmanager</div>'
            if url == 'https://t.me/testmanager': return '<p>TESTONLY</p>'
            self.fail('out of bounded scope: '+url)
        out = m.Reader(fetch=fetch, sheets=lambda:set()).run(SETTINGS | dict(limit=1, contact_filters_version=2), lambda _:None, threading.Event())
        c = out['results'][0]
        self.assertEqual(c['emails'], ['office@business101.example'])
        self.assertIn('https://t.me/testmanager', c['telegram'])
        self.assertTrue(any(d['label'] == 'Manager' for d in c['public_contact_details']))
        self.assertEqual(len([u for u in calls if 'business101.example' in u]), 5)
        self.assertTrue(c['contact_preparation']['attempts_exhausted'])

    def test_homepage_contacts_do_not_skip_bounded_contact_pages(self):
        def fetch(url):
            if 'yandex.ru' in url: return listing([business(101)])
            if url.endswith('/contacts'):
                return '<a href="mailto:manager@business101.example">Manager</a>'
            return '<a href="mailto:office@business101.example">Office</a><a href="https://t.me/testcompany">TG</a><a href="https://wa.me/79990000000">WA</a><a href="https://vk.com/testcompany">VK</a><a href="/contacts">Contacts</a>'
        out = m.Reader(fetch=fetch, sheets=lambda:set()).run(SETTINGS | dict(limit=1), lambda _:None, threading.Event())
        self.assertIn('manager@business101.example', out['results'][0]['emails'])

class PreparationResumeManager(unittest.TestCase):
    def test_full_shortlist_with_pending_preparation_resumes_same_job(self):
        import tempfile
        from pathlib import Path
        import server
        from search_checkpoint import validate_checkpoint
        event = threading.Event()
        def emit(update):
            if len(update['results']) == 10: event.set()
        first = m.Reader(fetch=lambda _:listing([business(n) for n in range(101,111)]), sheets=lambda:set()).run(SETTINGS, emit, event)
        with tempfile.TemporaryDirectory(dir='C:/Users/coolf/AppData/Local/hermes/cache/scratch', prefix='TESTONLY-preparation-') as temp:
            store = server.Store(Path(temp))
            manager = server.Manager(store)
            try:
                job = store.create(dict(kind='maps', settings=SETTINGS))
                store.update(job['id'], first | dict(status='partial', summary=first['summary'] | dict(reason='preparation_budget', preparation_pending=10)))
                with patch.object(manager, '_launch') as launch:
                    resumed = manager.resume(job['id'])
                self.assertEqual(resumed['id'], job['id'])
                self.assertEqual(resumed['status'], 'running')
                self.assertEqual(resumed['progress']['stage'], 'preparing')
                self.assertEqual(resumed['results'], first['results'])
                self.assertEqual(len(store.jobs()), 1)
                validate_checkpoint(store.get_checkpoint(job['id']), resumed['settings'])
                launch.assert_called_once()
                # A public counter alone cannot turn terminal ready rows into work.
                store.update(job['id'], dict(status='partial', results=[r | dict(preparation_status='ready') for r in first['results']]))
                with self.assertRaises(server.Conflict): manager.resume(job['id'])
            finally:
                manager.close()
                store.close()

if __name__ == '__main__':
    unittest.main()
