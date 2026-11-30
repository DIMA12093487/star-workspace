"""Offline source boundary: unavailable business websites never block Maps."""
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
import maps_reader as m


class WebsiteSkip(unittest.TestCase):
    def request(self, status, maps=False, page_error=None, curl_exit=0):
        response = SimpleNamespace(stdout=f'HTTP/1.1 {status} Test\r\nRetry-After: 60\r\n\r\nOFFLINE FIXTURE'.encode(), returncode=curl_exit)
        pacing = Mock()
        with patch.object(m, 'resolve_public', return_value=['8.8.8.8']), patch.object(m.subprocess, 'run', return_value=response), patch.object(m, '_MAPS_PACING', pacing), patch.object(m.p, 'assert_page', side_effect=page_error):
            try:
                value = m.SafeHTTP()._hop('https://yandex.ru/maps/' if maps else 'https://example.org/', time.monotonic(), maps)
            except m.p.Unavailable as exc:
                return exc, pacing
            return value, pacing

    def test_business_http_failures_are_local(self):
        for status in (403, 429, 404, 500, 503):
            with self.subTest(status=status):
                result, pacing = self.request(status)
                self.assertIsInstance(result, m.p.Unavailable)
                self.assertNotIsInstance(result, m.p.Blocked)
                pacing.block.assert_not_called()

    def test_maps_blocks_still_halt(self):
        for status in (403, 429):
            with self.subTest(status=status):
                result, pacing = self.request(status, maps=True)
                self.assertIsInstance(result, m.p.Blocked)
                pacing.block.assert_called_once_with(f'Источник остановлен: HTTP {status}', '60')

    def test_business_captcha_is_skipped_without_bypass(self):
        result, pacing = self.request(200, page_error=m.p.Blocked('CAPTCHA'))
        self.assertIsInstance(result, m.p.Unavailable)
        self.assertNotIsInstance(result, m.p.Blocked)
        pacing.block.assert_not_called()

    def test_maps_captcha_still_halts(self):
        result, _ = self.request(200, maps=True, page_error=m.p.Blocked('CAPTCHA'))
        self.assertIsInstance(result, m.p.Blocked)

    def test_business_transport_error_is_local(self):
        result, pacing = self.request(0, curl_exit=28)
        self.assertIsInstance(result, m.p.Unavailable)
        self.assertNotIsInstance(result, m.p.Blocked)
        pacing.block.assert_not_called()

    def test_reader_keeps_company_and_continues_after_site_403(self):
        import json
        import threading
        from test_maps_reader import row
        calls = []
        def fetch(url):
            calls.append(url)
            if url.startswith('https://yandex.ru/'):
                return json.dumps([row('901', url='https://example.org/') | {'title': 'TESTONLY First'}, row('902') | {'title': 'TESTONLY Second'}])
            response = SimpleNamespace(stdout=b'HTTP/1.1 403 Forbidden\r\n\r\nOFFLINE FIXTURE', returncode=0)
            with patch.object(m, 'resolve_public', return_value=['8.8.8.8']), patch.object(m.subprocess, 'run', return_value=response):
                return m.SafeHTTP()._hop(url, time.monotonic(), False)[1]
        settings = m.validate_settings({'query': 'цветы', 'city': 'Москва', 'limit': 2})
        result = m.Reader(fetch=fetch, sheets=lambda: set()).run(settings, lambda _: None, threading.Event())
        self.assertEqual([r['key'] for r in result['results']], ['org:901', 'org:902'])
        self.assertEqual(result['results'][0]['phones'], ['+79991234567'])
        self.assertEqual(calls.count('https://example.org/'), 1)
        self.assertNotEqual(result['summary']['reason'], 'source_unavailable')

    def test_successful_site_still_returns_document(self):
        result, _ = self.request(200)
        self.assertEqual(result, (None, 'OFFLINE FIXTURE'))


if __name__ == '__main__':
    unittest.main()
