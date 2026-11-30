"""TESTONLY simulated resolver failures; no real DNS or HTTP calls."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import maps_reader as maps


class PublicDNSFallbackTests(unittest.TestCase):
    def test_dns_failure_uses_bounded_https_fallback_without_disabling_tls(self):
        failure = SimpleNamespace(returncode=1, stdout=b'')
        answer = SimpleNamespace(returncode=0, stdout=json.dumps({'Status': 0, 'Answer': [
            {'name': 'yandex.ru', 'type': 1, 'data': '8.8.8.8'}]}).encode())
        with patch.object(maps.subprocess, 'run', side_effect=[failure, answer]) as run:
            self.assertEqual(maps.resolve_public('yandex.ru', 443), ['8.8.8.8'])
            args = run.call_args_list[1].args[0]
            self.assertIn('cloudflare-dns.com:443:1.1.1.1', args)
            self.assertNotIn('-k', args)
            self.assertNotIn('--insecure', args)
            self.assertLessEqual(run.call_args_list[1].kwargs['timeout'], 8)

    def test_private_dns_answer_is_rejected_without_an_alternative_lookup(self):
        with patch.object(maps.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout=b'["127.0.0.1"]')) as run:
            with self.assertRaises(maps.p.Unavailable):
                maps.resolve_public('yandex.ru', 443)
            self.assertEqual(run.call_count, 1)

    def test_fallback_itself_cannot_accept_private_addresses(self):
        answer = SimpleNamespace(returncode=0, stdout=json.dumps({'Status': 0, 'Answer': [
            {'name': 'yandex.ru', 'type': 1, 'data': '127.0.0.1'}]}).encode())
        with patch.object(maps.subprocess, 'run', side_effect=[SimpleNamespace(returncode=1, stdout=b''), answer]):
            with self.assertRaises(maps.p.Unavailable):
                maps.resolve_public('yandex.ru', 443)


if __name__ == '__main__':
    unittest.main()
