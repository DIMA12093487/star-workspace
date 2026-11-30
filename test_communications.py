"""TESTONLY offline status-probe regression tests; never uses real accounts."""
import asyncio
from contextlib import ExitStack
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import communications as comm


class CommunicationsTests(unittest.TestCase):
    def setUp(self):
        self.cache = {p: comm._result(p, 'not_checked') for p in comm._PROVIDERS}
        self.cache_patch = patch.object(comm, '_cache', self.cache)
        self.cache_patch.start()
        self.addCleanup(self.cache_patch.stop)

    def assert_closed(self, value):
        self.assertIs(value['outbound_allowed'], False)
        self.assertIs(value['conversations_allowed'], False)

    def test_sanitizer_drops_all_untrusted_fields(self):
        value = comm._sanitize('telegram', dict(provider='telegram', reason='identity_verified',
            phone='TESTONLY_PRIVATE', auth_key='TESTONLY_PRIVATE', error='TESTONLY_PRIVATE',
            session='TESTONLY_PRIVATE', username='TESTONLY_PRIVATE',
            outbound_allowed=True, conversations_allowed=True, checked_at='TESTONLY_PRIVATE'))
        self.assertEqual(set(value), {'provider', 'state', 'reason', 'identity_verified',
                                     'checked_at', 'outbound_allowed', 'conversations_allowed'})
        self.assertNotIn('TESTONLY_PRIVATE', json.dumps(value))
        self.assertEqual(value['state'], 'verified')
        self.assert_closed(value)

    def test_sanitizer_rejects_invalid_envelopes(self):
        for raw in (None, [], '', 1, {'provider': 'whatsapp', 'reason': 'identity_verified'},
                    {'provider': 'telegram'}, {'provider': 'telegram', 'reason': []},
                    {'provider': 'telegram', 'reason': 'not_checked'},
                    {'provider': 'telegram', 'reason': 'TESTONLY_PRIVATE'}):
            with self.subTest(kind=type(raw).__name__):
                value = comm._sanitize('telegram', raw)
                self.assertEqual(value['reason'], 'invalid_probe_response')
                self.assert_closed(value)

    def test_whatsapp_cannot_claim_verified_identity(self):
        value = comm._sanitize('whatsapp', {'provider': 'whatsapp', 'reason': 'identity_verified'})
        self.assertEqual(value['reason'], 'invalid_probe_response')
        self.assertIs(value['identity_verified'], False)

    def test_all_known_worker_reasons_remain_closed(self):
        for provider in comm._PROVIDERS:
            for reason in comm._REASONS - {'not_checked'}:
                with self.subTest(provider=provider, reason=reason):
                    self.assert_closed(comm._sanitize(provider, {'provider': provider, 'reason': reason}))

    def test_permissions_deny_even_verified_explicit_approval(self):
        self.cache['telegram'] = comm._result('telegram', 'identity_verified')
        for kwargs in ({}, {'approved': True}, {'peer': 8894359133, 'allowlist': [8894359133]},
                       {'outbound_allowed': True, 'conversations_allowed': True}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(PermissionError):
                    comm.require_messaging_permission(**kwargs)

    def test_strict_provider_input_rejected_before_probe(self):
        with patch.object(comm, '_run_probe') as probe:
            for provider in (None, True, 1, [], {}, 'Telegram', ' telegram', 'telegram ',
                             'telegram;TESTONLY', '../telegram', 'all\n'):
                with self.subTest(kind=type(provider).__name__):
                    with self.assertRaises(ValueError):
                        comm.check_connections(provider, 5)
            probe.assert_not_called()

    def test_strict_timeout_input_rejected_before_probe(self):
        with patch.object(comm, '_run_probe') as probe:
            for seconds in (None, True, False, 5.0, '5', 4, 61, float('nan'), [], {}):
                with self.subTest(kind=type(seconds).__name__):
                    with self.assertRaises(ValueError):
                        comm.check_connections('telegram', seconds)
            probe.assert_not_called()
        for seconds in (5, 60):
            comm._validate('telegram', seconds)

    def test_identity_requires_every_approved_component(self):
        identity = dict(id=comm._APPROVED_ID, username=comm._APPROVED_USERNAME,
                        phone=comm._APPROVED_PHONE, bot=False)
        self.assertTrue(comm._identity_matches(SimpleNamespace(**identity)))
        for field, wrong in (('id', 0), ('username', 'TESTONLY_OTHER'),
                             ('phone', 'TESTONLY_OTHER'), ('bot', True)):
            with self.subTest(field=field):
                self.assertFalse(comm._identity_matches(SimpleNamespace(**{**identity, field: wrong})))
                missing = dict(identity)
                missing.pop(field)
                self.assertFalse(comm._identity_matches(SimpleNamespace(**missing)))
        self.assertFalse(comm._identity_matches(None))

    def test_snapshot_is_passive_and_deep_copied(self):
        with ExitStack() as stack:
            mocks = [stack.enter_context(patch(target, side_effect=AssertionError('TESTONLY forbidden IO')))
                     for target in ('communications._run_probe', 'communications.subprocess.run',
                                    'communications.build_opener', 'communications.sqlite3.connect',
                                    'pathlib.Path.open', 'socket.socket', 'builtins.open')]
            first = comm.connection_status()
            first['providers']['telegram']['state'] = 'TESTONLY_MUTATED'
            second = comm.connection_status()
            self.assertEqual(second['providers']['telegram']['state'], 'unchecked')
            self.assert_closed(second)
            for mock in mocks:
                mock.assert_not_called()

    def test_import_does_not_probe(self):
        spec = importlib.util.spec_from_file_location('TESTONLY_communications_import', comm.__file__)
        module = importlib.util.module_from_spec(spec)
        with patch('subprocess.run', side_effect=AssertionError('TESTONLY forbidden subprocess')), \
             patch('socket.socket', side_effect=AssertionError('TESTONLY forbidden network')), \
             patch('sqlite3.connect', side_effect=AssertionError('TESTONLY forbidden session')):
            spec.loader.exec_module(module)
            self.assertEqual(module.connection_status()['providers']['telegram']['reason'], 'not_checked')

    def test_explicit_checks_share_total_deadline(self):
        def fake(provider, seconds):
            return comm._result(provider, 'network_unavailable', comm._stamp())
        with patch.object(comm.time, 'monotonic', side_effect=[100, 101, 105]), \
             patch.object(comm, '_run_probe', side_effect=fake) as probe:
            value = comm.check_connections('all', 10)
        self.assertEqual(probe.call_args_list[0].args, ('telegram', 9))
        self.assertEqual(probe.call_args_list[1].args, ('whatsapp', 5))
        self.assert_closed(value)

    def test_exhausted_deadline_skips_second_provider(self):
        with patch.object(comm.time, 'monotonic', side_effect=[100, 101, 111]), \
             patch.object(comm, '_run_probe', return_value=comm._result('telegram', 'timeout')) as probe:
            value = comm.check_connections('all', 10)
        self.assertEqual(probe.call_count, 1)
        self.assertEqual(value['providers']['whatsapp']['reason'], 'timeout')

    def test_concurrent_check_fails_closed(self):
        comm._lock.acquire()
        try:
            with patch.object(comm, '_run_probe') as probe:
                with self.assertRaises(RuntimeError):
                    comm.check_connections('telegram', 5)
                probe.assert_not_called()
        finally:
            comm._lock.release()

    def test_probe_exception_releases_lock(self):
        with patch.object(comm, '_run_probe', side_effect=RuntimeError('TESTONLY')):
            with self.assertRaises(RuntimeError):
                comm.check_connections('telegram', 5)
        self.assertTrue(comm._lock.acquire(blocking=False))
        comm._lock.release()

    def test_subprocess_is_fixed_isolated_bounded_and_redacted(self):
        done = SimpleNamespace(returncode=0, stdout=b'{"provider":"telegram","reason":"identity_verified","phone":"TESTONLY_PRIVATE"}')
        with patch.dict(comm.os.environ, {'PYTHONPATH': 'TESTONLY', 'PYTHONSTARTUP': 'TESTONLY',
                                         'PYTHONINSPECT': 'TESTONLY'}), \
             patch.object(comm.subprocess, 'run', return_value=done) as run:
            value = comm._run_probe('telegram', 7)
        args, kwargs = run.call_args
        self.assertEqual(args[0], [str(comm._INTERPRETER), '-I', '-B',
                                  str(Path(comm.__file__).resolve()), '--probe', 'telegram'])
        self.assertEqual(kwargs['timeout'], 7)
        self.assertEqual(kwargs['stdin'], subprocess.DEVNULL)
        self.assertEqual(kwargs['stderr'], subprocess.DEVNULL)
        self.assertNotIn('shell', kwargs)
        for key in ('PYTHONPATH', 'PYTHONSTARTUP', 'PYTHONINSPECT'):
            self.assertNotIn(key, kwargs['env'])
        self.assertNotIn('TESTONLY_PRIVATE', json.dumps(value))
        self.assert_closed(value)

    def test_subprocess_failures_are_sanitized(self):
        for done in (SimpleNamespace(returncode=1, stdout=b'TESTONLY_PRIVATE'),
                     SimpleNamespace(returncode=0, stdout=b'x' * 4097),
                     SimpleNamespace(returncode=0, stdout=b'not json')):
            with patch.object(comm.subprocess, 'run', return_value=done):
                value = comm._run_probe('telegram', 5)
                self.assertEqual(value['reason'], 'probe_failed')
                self.assertNotIn('TESTONLY_PRIVATE', json.dumps(value))
        for error, reason in ((subprocess.TimeoutExpired('TESTONLY', 5), 'timeout'),
                              (OSError('TESTONLY_PRIVATE'), 'probe_failed')):
            with patch.object(comm.subprocess, 'run', side_effect=error):
                self.assertEqual(comm._run_probe('telegram', 5)['reason'], reason)

    def test_whatsapp_only_exact_existing_profile_is_discovered(self):
        rows = [dict(CommandLine='chrome --user-data-dir="' + comm._WA_PROFILE + '" --remote-debugging-port=9222'),
                dict(CommandLine='chrome --user-data-dir="' + comm._WA_PROFILE + '-other" --remote-debugging-port=9223'),
                dict(CommandLine='chrome --other="' + comm._WA_PROFILE + '" --remote-debugging-port=9224')]
        with patch.object(comm, '_powershell', return_value=rows):
            self.assertEqual(comm._wa_process_ports(), (True, [9222]))

    def test_whatsapp_existing_status_only_never_target_list(self):
        response = Mock(status=200)
        response.read.return_value = b'{}'
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        opener = Mock()
        opener.open.return_value = response
        with patch.object(comm, '_wa_process_ports', return_value=(True, [9222])), \
             patch.object(comm, 'build_opener', return_value=opener):
            self.assertEqual(comm._whatsapp_check(), 'identity_unavailable')
        opener.open.assert_called_once_with('http://127.0.0.1:9222/json/version', timeout=2)
        response.read.assert_called_once_with(8193)

    def test_whatsapp_not_running_or_not_debuggable(self):
        for discovered, reason in (((False, []), 'browser_not_running'),
                                   ((True, []), 'debugging_unavailable')):
            with patch.object(comm, '_wa_process_ports', return_value=discovered), \
                 patch.object(comm, 'build_opener') as opener:
                self.assertEqual(comm._whatsapp_check(), reason)
                opener.assert_not_called()

    def test_telegram_memory_only_no_dialogs_history_or_login(self):
        memory = Mock()
        me = SimpleNamespace(id=comm._APPROVED_ID, username=comm._APPROVED_USERNAME,
                             phone=comm._APPROVED_PHONE, bot=False)
        client = SimpleNamespace(connect=AsyncMock(), get_me=AsyncMock(return_value=me),
                                 disconnect=AsyncMock())
        factory = Mock(return_value=client)
        modules = {'telethon': SimpleNamespace(TelegramClient=factory),
                   'telethon.crypto': SimpleNamespace(AuthKey=Mock(return_value=object())),
                   'telethon.sessions': SimpleNamespace(MemorySession=Mock(return_value=memory))}
        with patch.dict(sys.modules, modules), \
             patch.object(comm, '_session_state', return_value=(2, '2001:db8::1', 443, b'x' * 256)), \
             patch.object(comm, '_credential_literals', return_value=(1, 'TESTONLY')), \
             patch.object(comm, '_warp_address', return_value='2001:db8::2'):
            self.assertEqual(asyncio.run(comm._telegram_check()), 'identity_verified')
        memory.set_dc.assert_called_once_with(2, '2001:db8::1', 443)
        self.assertIs(factory.call_args.args[0], memory)
        for flag in ('receive_updates', 'catch_up', 'auto_reconnect'):
            self.assertIs(factory.call_args.kwargs[flag], False)
        client.connect.assert_awaited_once()
        client.get_me.assert_awaited_once()
        client.disconnect.assert_awaited_once()


if __name__ == '__main__':
    unittest.main()
