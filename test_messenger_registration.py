"""TESTONLY phone-registration tests. No real accounts or network calls."""
import unittest
import messenger_registration as reg


class PhoneValidationTests(unittest.TestCase):
    def test_international_number_is_normalized_without_guessing_country(self):
        self.assertEqual(reg.normalize_phone('+7 (900) 000-00-01'), '+79000000001')
        for value in ('89000000001', '+7***0001', 'tel:+79000000001', '+79000000001;id', '+01234567', '+' + '1' * 16, True, None):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    reg.normalize_phone(value)


class TransportBoundaryTests(unittest.TestCase):
    def test_worker_call_is_bounded_fixed_and_does_not_put_number_in_command(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        import json, subprocess
        raw = {'status': 'not_found', 'reason': 'not_resolved_or_private', 'actor_id': 8894359133}
        with patch('subprocess.run', return_value=SimpleNamespace(returncode=0, stdout=json.dumps(raw).encode())) as call:
            self.assertEqual(reg._run_probe('telegram', '+79000000001'), raw)
        args, kwargs = call.call_args
        self.assertNotIn('+79000000001', ' '.join(args[0]))
        self.assertEqual(json.loads(kwargs['input']), {'provider': 'telegram', 'phone': '+79000000001'})
        self.assertLessEqual(kwargs['timeout'], 40)
        self.assertEqual(kwargs['stderr'], subprocess.DEVNULL)
        self.assertNotIn('shell', kwargs)
        self.assertNotIn('PYTHONPATH', kwargs['env'])
        with patch('subprocess.run', side_effect=subprocess.TimeoutExpired('TESTONLY', 35)):
            self.assertEqual(reg._run_probe('telegram', '+79000000001')['reason'], 'timeout')


class RegistrationHTTPTests(unittest.TestCase):
    def setUp(self):
        import server, tempfile, threading
        from pathlib import Path
        self.temp = tempfile.TemporaryDirectory(dir='C:/Users/coolf/AppData/Local/hermes/cache/scratch')
        self.store = server.Store(Path(self.temp.name))
        self.manager = server.Manager(self.store)
        self.http = server.make_server(self.manager, 0)
        self.thread = threading.Thread(target=self.http.serve_forever)
        self.thread.start()
        self.job = self.store.create({'kind': 'maps', 'settings': {'query': 'TESTONLY', 'city': 'Москва'}})
        self.store.update(self.job['id'], {'status': 'completed', 'results': [
            {'key': 'org:TESTONLY', 'phones': ['+79000000001'], 'name': 'TESTONLY business'}]})

    def tearDown(self):
        self.http.shutdown(); self.http.server_close(); self.thread.join(3)
        self.manager.close(); self.store.close(); self.temp.cleanup()

    def request(self, body, guarded=True):
        import http.client, json
        conn = http.client.HTTPConnection('127.0.0.1', self.http.server_port, timeout=5)
        headers = {'Content-Type': 'application/json'}
        if guarded:
            headers.update({'Origin': 'http://127.0.0.1:' + str(self.http.server_port), 'X-Repustar-Request': '1'})
        try:
            conn.request('POST', '/api/registration/check', json.dumps(body), headers)
            reply = conn.getresponse()
            return reply.status, json.loads(reply.read())
        finally:
            conn.close()

    def test_actual_http_checks_only_saved_number_and_does_not_change_source(self):
        from unittest.mock import patch
        body = {'source': 'job', 'job_id': self.job['id'], 'key': 'org:TESTONLY',
                'provider': 'telegram', 'phone': '+79000000001'}
        before = self.store.get(self.job['id'])
        raw = {'status': 'confirmed', 'reason': 'resolved_phone', 'actor_id': 8894359133,
               'account_id': 12345, 'username': 'TESTONLY_public'}
        with patch.object(reg, '_run_probe', return_value=raw) as probe:
            self.assertEqual(self.request(body, guarded=False)[0], 403)
            self.assertEqual(self.request(body | {'phone': '+79000000002'})[0], 400)
            self.assertEqual(probe.call_count, 0)
            status, data = self.request(body)
            self.assertEqual(status, 200)
            self.assertEqual(data['status'], 'confirmed')
            self.assertEqual(probe.call_count, 1)
        self.assertEqual(self.store.get(self.job['id']), before)
        self.assertEqual(self.store.leads(), [])


class RegistrationServiceTests(unittest.TestCase):
    def setUp(self):
        from types import SimpleNamespace
        self.record = {'key': 'org:TESTONLY', 'phones': ['+79000000001']}
        self.store = SimpleNamespace(get=lambda job_id: {'results': [self.record]})
        self.body = {'source': 'job', 'job_id': 'a' * 32, 'key': self.record['key'],
                     'provider': 'telegram', 'phone': '+7 (900) 000-00-01'}

    def test_explicit_saved_phone_resolves_registration_without_company_identity_claim(self):
        calls = []
        def adapter(provider, phone):
            calls.append((provider, phone))
            return {'status': 'confirmed', 'reason': 'resolved_phone',
                    'actor_id': 8894359133, 'account_id': 12345,
                    'username': 'TESTONLY_public'}
        service = reg.RegistrationService(self.store, adapter=adapter)
        self.assertEqual(calls, [])
        result = service.check(self.body)
        self.assertEqual(calls, [('telegram', '+79000000001')])
        self.assertEqual(result['status'], 'confirmed')
        self.assertIs(result['exists'], True)
        self.assertEqual(result['url'], 'https://t.me/TESTONLY_public')
        self.assertFalse(result['company_identity_verified'])
        self.assertFalse(result['outbound_allowed'])
        self.assertEqual(result['messages_sent'], 0)
        self.assertEqual(result['contacts_imported'], 0)

    def test_not_found_or_private_does_not_claim_number_unregistered(self):
        service = reg.RegistrationService(self.store, adapter=lambda *args: {
            'status': 'not_found', 'reason': 'not_resolved_or_private', 'actor_id': 8894359133})
        result = service.check(self.body)
        self.assertEqual(result['status'], 'not_found')
        self.assertEqual(result['reason'], 'not_resolved_or_private')
        self.assertIsNone(result['exists'])
        self.assertIsNone(result['url'])

    def test_unavailable_and_untrusted_responses_cannot_create_contact(self):
        for raw, reason in [({'status': 'unavailable', 'reason': 'timeout'}, 'timeout'),
                            ({'status': 'unavailable', 'reason': 'rate_limited', 'retry_after': 17}, 'rate_limited'),
                            ({'status': 'confirmed', 'reason': 'resolved_phone', 'actor_id': 1, 'account_id': 2}, 'invalid_probe_response'),
                            (None, 'invalid_probe_response')]:
            with self.subTest(raw=raw):
                result = reg.RegistrationService(self.store, adapter=lambda *args: raw).check(self.body)
                self.assertEqual(result['status'], 'unavailable')
                self.assertEqual(result['reason'], reason)
                self.assertIsNone(result['exists'])
                self.assertIsNone(result['url'])
        service = reg.RegistrationService(self.store, adapter=lambda *args: (_ for _ in ()).throw(OSError('TESTONLY secret')))
        self.assertEqual(service.check(self.body)['status'], 'unavailable')
        self.assertNotIn('TESTONLY secret', str(service.check(self.body)))

    def test_lookup_rate_limit_and_positive_cache_do_not_repeat_network(self):
        tick = [100.0]
        calls = []
        def adapter(*args):
            calls.append(args)
            return {'status': 'confirmed', 'reason': 'resolved_phone', 'actor_id': 8894359133, 'account_id': 12345}
        service = reg.RegistrationService(self.store, adapter=adapter, clock=lambda: tick[0])
        first = service.check(self.body)
        self.assertFalse(first['cached'])
        cached = service.check(self.body)
        self.assertTrue(cached['cached'])
        self.assertEqual(cached['checked_at'], first['checked_at'])
        self.assertEqual(len(calls), 1)
        self.record['phones'].append('+79000000002')
        limited = service.check(self.body | {'phone': '+79000000002'})
        self.assertEqual(limited['reason'], 'rate_limited')
        self.assertEqual(limited['retry_after'], 3)
        self.assertEqual(len(calls), 1)
        tick[0] += 3
        self.assertEqual(service.check(self.body | {'phone': '+79000000002'})['status'], 'confirmed')
        self.assertEqual(len(calls), 2)

    def test_provider_flood_wait_blocks_new_number_without_retrying(self):
        tick = [100.0]
        calls = []
        def adapter(*args):
            calls.append(args)
            return {'status': 'unavailable', 'reason': 'rate_limited', 'retry_after': 60}
        service = reg.RegistrationService(self.store, adapter=adapter, clock=lambda: tick[0])
        self.assertEqual(service.check(self.body)['retry_after'], 60)
        tick[0] += 5
        self.assertEqual(service.check(self.body)['retry_after'], 55)
        self.assertEqual(len(calls), 1)

    def test_long_provider_wait_is_not_shortened_to_one_day(self):
        tick = [100.0]
        calls = []
        def adapter(*args):
            calls.append(args)
            return {'status': 'unavailable', 'reason': 'rate_limited', 'retry_after': 172800}
        service = reg.RegistrationService(self.store, adapter=adapter, clock=lambda: tick[0])
        self.assertEqual(service.check(self.body)['retry_after'], 172800)
        tick[0] += 86401
        self.assertEqual(service.check(self.body)['retry_after'], 86399)
        self.assertEqual(len(calls), 1)

    def test_unstored_or_forged_targets_are_rejected_before_lookup(self):
        calls = []
        service = reg.RegistrationService(self.store, adapter=lambda *args: calls.append(args))
        for body in [self.body | {'phone': '+79000000002'}, self.body | {'key': 'FORGED'},
                     self.body | {'send': True}, self.body | {'provider': 'vk'},
                     self.body | {'job_id': '../private'}, self.body | {'phone': '+7***01'}]:
            with self.subTest(body=body):
                with self.assertRaises((ValueError, KeyError)):
                    service.check(body)
        self.assertEqual(calls, [])


if __name__ == '__main__':
    unittest.main()
