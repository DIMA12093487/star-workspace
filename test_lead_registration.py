"""TESTONLY reserved fictional numbers; never performs network I/O."""
import copy
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import messenger_registration as reg
from server import Store


class EnrichmentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir='C:/Users/coolf/AppData/Local/hermes/cache/scratch')
        self.store = Store(Path(self.temp.name))
        self.job = self.store.create({'kind': 'maps', 'settings': {'query': 'TESTONLY', 'city': 'Москва'}})
        self.cancel = threading.Event()
        self.tick = 100.0
        self.calls = []
        self.raw = {'status': 'confirmed', 'reason': 'resolved_phone', 'actor_id': 8894359133,
                    'account_id': 12345, 'username': 'TESTONLY_public'}
        self.store.registration = reg.RegistrationService(self.store, adapter=self.adapter, clock=self.clock)

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def clock(self):
        return self.tick

    def wait(self, seconds):
        self.tick += seconds
        return self.cancel.is_set()

    def adapter(self, provider, phone):
        self.calls.append((provider, phone, self.tick))
        # Verify publication precedes lookup (the service independently validates binding).
        self.assertTrue(self.store.get(self.job['id'])['results'])
        return self.raw

    def run_enrich(self, rows, **kwargs):
        from lead_registration import enrich_registration
        result = {'results': rows, 'status': 'completed', 'summary': {'reason': 'limit'},
                  'progress': {'stage': 'done', 'accepted': len(rows)}}
        return enrich_registration(self.store, self.job['id'], result, self.cancel,
                                   kwargs.pop('deadline', 1000), clock=self.clock, wait=kwargs.pop('wait', self.wait), **kwargs)

    def test_publishes_saved_rows_and_preserves_source_without_finishing_job(self):
        row = {'key': 'org:TESTONLY', 'phones': ['+1 (202) 555-0101'],
               'telegram': [], 'source': {'url': 'TESTONLY'}, 'unknown': {'keep': [1]}}
        before = copy.deepcopy(row)
        result = self.run_enrich([row])
        checked = result['results'][0]
        self.assertEqual({k: checked[k] for k in before}, before)
        self.assertEqual(row, before)
        tg, wa, vk = checked['registration_checks']
        self.assertEqual(tg['status'], 'confirmed')
        self.assertFalse(tg['company_identity_verified'])
        self.assertFalse(tg['outbound_allowed'])
        self.assertEqual(checked['telegram'], [])
        self.assertEqual((wa['reason'], vk['reason']), ('no_account_session', 'unsupported_lookup'))
        saved = self.store.get(self.job['id'])
        self.assertEqual(saved['status'], 'running')
        self.assertIsNone(saved['finished_at'])
        self.assertEqual(saved['results'], result['results'])
        self.assertEqual(saved['progress']['stage'], 'registration')

    def test_serial_pacing_dedupe_and_private_negative_cache(self):
        self.raw = {'status': 'not_found', 'reason': 'not_resolved_or_private', 'actor_id': 8894359133}
        rows = [{'key': 'org:TESTONLY1', 'phones': ['+12025550101', '+1 (202) 555-0101', '+12025550102']},
                {'key': 'org:TESTONLY2', 'phones': ['+12025550101']}]
        result = self.run_enrich(rows)
        self.assertEqual([c[2] for c in self.calls], [100, 103])
        tg = result['results'][1]['registration_checks'][0]
        self.assertTrue(tg['cached'])
        self.assertEqual(tg['status'], 'not_found')
        self.assertIsNone(tg['exists'])
        self.assertEqual(tg['checked_at'], result['results'][0]['registration_checks'][0]['checked_at'])

    def test_budget_cancel_and_masked_numbers_never_probe(self):
        rows = [{'key': 'org:TESTONLY1', 'phones': ['+12025550101']},
                {'key': 'org:TESTONLY2', 'phones': ['+12025550102']},
                {'key': 'org:TESTONLY3', 'phones': ['+1***0103', '2025550103']}]
        expired = self.run_enrich(rows, deadline=100)
        self.assertEqual(self.calls, [])
        self.assertEqual(expired['results'][0]['registration_checks'][0]['status'], 'pending')
        self.assertIsNone(expired['results'][0]['registration_checks'][0]['checked_at'])
        self.assertEqual(expired['results'][2]['registration_checks'][0]['reason'], 'no_full_phone')
        self.cancel.set()
        cancelled = self.run_enrich(rows)
        self.assertEqual(self.calls, [])
        self.assertEqual(cancelled['results'][0]['registration_checks'][0]['reason'], 'cancelled')
        self.cancel.clear()
        capped = self.run_enrich(rows, max_lookups=1)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(capped['results'][1]['registration_checks'][0]['reason'], 'skipped_budget')

    def test_default_cap_is_32_and_wait_does_not_exceed_deadline(self):
        rows = [{'key': 'org:TESTONLY' + str(i), 'phones': ['+120255501' + str(i).zfill(2)]} for i in range(40)]
        result = self.run_enrich(rows)
        self.assertEqual(len(self.calls), 32)
        self.assertEqual(result['results'][32]['registration_checks'][0]['status'], 'skipped')
        self.calls.clear()
        self.store.registration.next_query = 0
        self.store.registration.cache.clear()
        self.tick = 100
        result = self.run_enrich(rows[:2], deadline=102)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.tick, 100)
        self.assertEqual(result['results'][1]['registration_checks'][0]['reason'], 'deadline_exhausted')

    def test_flood_network_auth_and_unknown_fields_open_circuit_without_retry(self):
        rows = [{'key': 'org:TESTONLY' + str(i), 'phones': ['+1202555010' + str(i)]} for i in range(3)]
        for raw, reason in [({'status': 'unavailable', 'reason': 'rate_limited', 'retry_after': 999}, 'rate_limited'),
                            ({'status': 'unavailable', 'reason': 'network_unavailable'}, 'network_unavailable'),
                            ({'status': 'unavailable', 'reason': 'not_authorized'}, 'not_authorized'),
                            (self.raw | {'unexpected': 'TESTONLY_secret'}, 'invalid_probe_response')]:
            with self.subTest(reason=reason):
                self.raw = raw
                self.calls.clear()
                self.store.registration.next_query = 0
                result = self.run_enrich(rows)
                self.assertEqual(len(self.calls), 1)
                self.assertEqual(result['results'][1]['registration_checks'][0]['reason'], reason)
                self.assertIsNone(result['results'][1]['registration_checks'][0]['checked_at'])
                self.assertNotIn('TESTONLY_secret', str(result))

    def test_cancellation_during_wait_stops_next_probe_and_persists_first(self):
        def cancel_wait(seconds):
            self.cancel.set()
            return True
        rows = [{'key': 'org:TESTONLY1', 'phones': ['+12025550101']},
                {'key': 'org:TESTONLY2', 'phones': ['+12025550102']}]
        result = self.run_enrich(rows, wait=cancel_wait)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(result['results'][1]['registration_checks'][0]['reason'], 'cancelled')
        self.assertEqual(self.store.get(self.job['id'])['results'], result['results'])

    def test_service_revalidates_source_even_for_cached_number(self):
        body = {'source': 'job', 'job_id': self.job['id'], 'key': 'org:TESTONLY',
                'provider': 'telegram', 'phone': '+12025550101'}
        self.store.update(self.job['id'], {'results': [{'key': 'org:TESTONLY', 'phones': ['+12025550101']}]})
        self.store.registration.check(body)
        for invalid in [body | {'key': 'forged'}, body | {'phone': '+12025550102'}, body | {'extra': True}]:
            with self.assertRaises((KeyError, ValueError)):
                self.store.registration.check(invalid)
        self.assertEqual(len(self.calls), 1)

    def test_helper_passes_remaining_budget_to_real_service_transport(self):
        from types import SimpleNamespace
        import json
        self.store.registration = reg.RegistrationService(self.store, clock=self.clock)
        raw = {'status': 'not_found', 'reason': 'not_resolved_or_private', 'actor_id': 8894359133}
        with patch('subprocess.run', return_value=SimpleNamespace(returncode=0, stdout=json.dumps(raw).encode())) as run:
            self.run_enrich([{'key': 'org:TESTONLY', 'phones': ['+12025550101']}], deadline=101.25)
        self.assertLessEqual(run.call_args.kwargs['timeout'], 1.25)

    def test_expired_service_timeout_does_not_launch_worker(self):
        body = {'source': 'job', 'job_id': self.job['id'], 'key': 'org:TESTONLY',
                'provider': 'telegram', 'phone': '+12025550101'}
        self.store.update(self.job['id'], {'results': [{'key': 'org:TESTONLY', 'phones': ['+12025550101']}]})
        with patch('subprocess.run') as run:
            checked = self.store.registration.check(body, timeout=0)
        self.assertFalse(run.called)
        self.assertEqual(checked['reason'], 'timeout')


if __name__ == '__main__':
    unittest.main()
