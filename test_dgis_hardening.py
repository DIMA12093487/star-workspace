"""Offline hardening regressions: no real browser/network required."""
import copy
import threading
import unittest

import dgis_reader as d
from test_dgis_reader import settings, synthetic_detail, synthetic_search


class RetryTests(unittest.TestCase):
    def test_only_transport_failure_checkpoint_is_retryable(self):
        def timeout(url):
            raise TimeoutError('https://private.test/?token=DO_NOT_LOG')
        for fetch, retryable in [(timeout, True), (lambda u: '<main>unknown layout</main>', False),
                                  (lambda u: {'status': 500, 'html': ''}, True),
                                  (lambda u: {'status': 404, 'html': ''}, False)]:
            with self.subTest(retryable=retryable, fetch=fetch):
                result = d.Reader(fetch=fetch).run(settings(), lambda e: None, threading.Event())
                self.assertIs(result['checkpoint']['source_retryable'], retryable)
                self.assertNotIn('DO_NOT_LOG', str(result['errors']))
                if retryable:
                    d.Reader._validate_resume(result['checkpoint'], settings(), d.search_urls(settings()))
                else:
                    with self.assertRaises(ValueError):
                        d.Reader._validate_resume(result['checkpoint'], settings(), d.search_urls(settings()))
        blocked = d.Reader(fetch=lambda u: {'status':429, 'html':''}).run(settings(), lambda e: None, threading.Event())
        blocked['checkpoint']['source_retryable'] = True
        with self.assertRaises(ValueError):
            d.Reader._validate_resume(blocked['checkpoint'], settings(), d.search_urls(settings()))


class URLTests(unittest.TestCase):
    def test_malformed_observed_authority_does_not_crash_parsing(self):
        for value in ('https://[broken/', '//[broken/'):
            with self.subTest(value=value):
                self.assertIsNone(d.firm(value))
                self.assertIsNone(d.public_destination(value))

    def test_observed_paging_transport_agrees_with_reader_whitelist(self):
        import dgis_transport as t
        seed = d.search_urls(settings())[0]
        self.assertTrue(d.search_url_allowed(seed+'?page=2', [seed]))
        self.assertTrue(t.public_url_allowed(seed+'?page=2'))

    def test_encoded_delimiters_and_authority_are_rejected(self):
        import dgis_transport as t
        for suffix in ('bad%2Fpath', 'bad%5Cpath', 'bad%3Ftoken=secret', 'bad%23hash', 'bad%00path', '.', '..'):
            url = d.BASE+'/moscow/search/'+suffix
            with self.subTest(url=url):
                self.assertFalse(t.public_url_allowed(url))
                self.assertFalse(d.search_url_allowed(url, [url]))
        for authority in ('user@2gis.ru', '2gis.ru:443', '2gis.ru:9999'):
            self.assertIsNone(d.firm('https://'+authority+'/moscow/firm/1'))
        self.assertIsNone(d.firm('https://2gis.ru/moscow/firm/1\n'))


class WebsiteTests(unittest.TestCase):
    def test_contact_links_and_redirects_require_same_origin(self):
        def row():
            return dict(site='https://example.org', phones=[], emails=['old@example.org'],
                        telegram=[], whatsapp=[], vk=[], evidence=[], notes=[])
        result = row(); calls = []
        def fetch(url):
            calls.append(url)
            return '<a href="http://example.org/contact">Contacts</a><a href="https://example.org:80/contact">Contacts</a>'
        d.enrich_website(result, fetch, threading.Event())
        self.assertEqual(calls, ['https://example.org'])
        result = row()
        d.enrich_website(result, lambda u: dict(url='http://example.org', html='<a href="mailto:wrong@example.org">Email</a>'), threading.Event())
        self.assertEqual(result['emails'], ['old@example.org'])
        self.assertEqual(result['evidence'], [])


if __name__ == '__main__':
    unittest.main()
