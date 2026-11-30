"""Offline authorization tests: never connect to Telegram."""
import unittest
from unittest.mock import patch


class PassiveTests(unittest.TestCase):
    def test_passive_status_never_launches_worker(self):
        import account_telegram as service
        with patch('subprocess.Popen', side_effect=AssertionError('network')):
            result = service.status()
        self.assertEqual(result['provider'], 'telegram')
        self.assertEqual(result['phase'], 'disconnected')
        self.assertIs(result['outbound_allowed'], False)
        self.assertIsNone(service.qr_png())


class TransportTests(unittest.TestCase):
    def setUp(self):
        import account_telegram as service
        self.service = service
        self.proc = unittest.mock.MagicMock()
        self.proc.poll.return_value = None
        self.proc.stdout = iter(())
        self.clock = 1000.0
        self.backend = service.AccountTelegram(popen=lambda *a, **k: self.proc,
                                               clock=lambda: self.clock,
                                               background=False)

    def test_explicit_start_idempotent_and_cancel_preserves_session(self):
        self.assertEqual(self.backend.start()['phase'], 'starting')
        self.assertEqual(self.backend.start()['phase'], 'starting')
        self.assertEqual(self.backend.cancel()['phase'], 'disconnected')
        self.proc.terminate.assert_called_once()

    def test_qr_is_image_only_and_secrets_are_dropped(self):
        import base64
        self.backend.start()
        png = b'\x89PNG\r\n\x1a\n' + b'test'
        self.backend._accept({'phase': 'qr_ready', 'expires_at': 1020,
            'png': base64.b64encode(png).decode(), 'message': 'secret',
            'url': 'tg://secret', 'session_path': 'private'})
        state = self.backend.status()
        self.assertEqual(state['phase'], 'qr_ready')
        self.assertNotIn('secret', str(state))
        self.assertEqual(self.backend.qr_png(), png)
        self.clock = 1021
        self.assertIsNone(self.backend.qr_png())

    def test_connected_requires_two_verifications(self):
        self.backend.start()
        self.backend._accept({'phase': 'connected', 'username': 'worker'})
        self.assertEqual(self.backend.status()['phase'], 'error')

    def test_verified_identity_and_password_pipe(self):
        self.backend.start()
        self.backend._accept({'phase': 'password_required', 'expires_at': 1300})
        self.assertEqual(self.backend.password('do-not-log')['phase'], 'checking')
        self.assertIn('do-not-log', self.proc.stdin.write.call_args.args[0])
        self.backend._accept({'phase': 'connected', 'verified': True,
            'reopened': True, 'user_id': 123, 'username': 'work_account'})
        state = self.backend.status()
        self.assertEqual(state['phase'], 'connected')
        self.assertEqual(state['user_id'], 123)
        self.assertFalse(state['outbound_allowed'])
        self.assertNotIn('do-not-log', str(state))

    def test_deadline_and_bad_transport_fail_closed(self):
        self.backend.start()
        self.clock = 2000
        self.backend._tick()
        self.assertEqual(self.backend.status()['phase'], 'expired')
        self.proc.terminate.assert_called_once()

    def test_clean_worker_exit_without_verification_is_error(self):
        import io
        self.backend.start()
        self.proc.stdout = io.StringIO('{"phase":"checking"}\n')
        self.backend._read(self.proc)
        self.assertEqual(self.backend.status()['phase'], 'error')
        self.assertTrue(self.proc.stdout.closed)
        self.proc.stdin.close.assert_called_once()

    def test_verified_worker_eof_keeps_connected_without_open_handles(self):
        import io
        self.backend.start()
        self.proc.stdout = io.StringIO('{"phase":"connected","verified":true,"reopened":true,"user_id":42}\n')
        self.backend._read(self.proc)
        self.assertEqual(self.backend.status()['phase'], 'connected')
        self.assertIsNone(self.backend._proc)
        self.assertTrue(self.proc.stdout.closed)

    def test_launch_failure_is_sanitized(self):
        service = self.service.AccountTelegram(popen=unittest.mock.Mock(
            side_effect=OSError('credential-secret-session-path')), background=False)
        result = service.start()
        self.assertEqual(result['phase'], 'error')
        self.assertNotIn('secret', str(result))

    def test_invalid_password_does_not_spawn(self):
        self.assertEqual(self.backend.password('x')['phase'], 'disconnected')
        self.proc.stdin.write.assert_not_called()


class WorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_saved_session_requires_reopen_and_matching_identity(self):
        import account_telegram_worker as worker
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        me = SimpleNamespace(id=765, username='selected_work', bot=False)
        first = SimpleNamespace(connect=AsyncMock(), get_me=AsyncMock(return_value=me),
                                disconnect=AsyncMock(), session=SimpleNamespace(save=lambda: None))
        second = SimpleNamespace(connect=AsyncMock(), get_me=AsyncMock(return_value=me),
                                 disconnect=AsyncMock(), session=SimpleNamespace(save=lambda: None))
        clients = iter([first, second])
        events = []
        await worker.run_flow(lambda: next(clients), events.append, None, None, None, None)
        self.assertEqual(events[-1]['phase'], 'connected')
        self.assertTrue(events[-1]['reopened'])
        first.get_me.assert_awaited_once()
        second.get_me.assert_awaited_once()
        second.disconnect.assert_awaited_once()

    async def test_initial_and_recreated_qr_password_transitions(self):
        import account_telegram_worker as worker
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        class PasswordNeeded(Exception): pass
        class PasswordInvalid(Exception): pass
        errors = SimpleNamespace(SessionPasswordNeededError=PasswordNeeded,
                                 PasswordHashInvalidError=PasswordInvalid)
        for transition in ('initial', 'recreate'):
            with self.subTest(transition=transition):
                now = [1000]
                qr = SimpleNamespace(url='tg://private',
                    expires=SimpleNamespace(timestamp=lambda: 1001),
                    recreate=AsyncMock(side_effect=PasswordNeeded()))
                me = SimpleNamespace(id=7, bot=False)
                first = SimpleNamespace(connect=AsyncMock(),
                    get_me=AsyncMock(side_effect=[None, me]), disconnect=AsyncMock(),
                    session=SimpleNamespace(save=lambda: None),
                    qr_login=AsyncMock(side_effect=PasswordNeeded() if transition == 'initial' else None,
                                       return_value=qr),
                    sign_in=AsyncMock(side_effect=[PasswordInvalid(), None]))
                second = SimpleNamespace(connect=AsyncMock(), get_me=AsyncMock(return_value=me),
                    disconnect=AsyncMock(), session=SimpleNamespace(save=lambda: None))
                async def sleep(delay):
                    now[0] += delay
                clients = iter([first, second])
                events = []
                await worker.run_flow(lambda: next(clients), events.append,
                    AsyncMock(return_value='private'), errors, lambda url: b'PNG',
                    AsyncMock(return_value=None), clock=lambda: now[0], sleep=sleep)
                prompts = [e for e in events if e['phase'] == 'password_required']
                self.assertEqual(len(prompts), 2)
                self.assertEqual(prompts[0]['expires_at'], now[0] + 300)
                self.assertEqual(prompts[0]['expires_at'], prompts[1]['expires_at'])
                self.assertEqual(events[-1]['phase'], 'connected')

    async def test_poll_uses_existing_migration_response_before_another_export(self):
        import account_telegram_worker as worker
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        class Token: pass
        class Migrate:
            dc_id = 4
            token = b'private'
        class Success:
            authorization = SimpleNamespace(user=SimpleNamespace(id=1))
        types = SimpleNamespace(auth=SimpleNamespace(LoginToken=Token,
            LoginTokenMigrateTo=Migrate, LoginTokenSuccess=Success))
        functions = SimpleNamespace(auth=SimpleNamespace(ImportLoginTokenRequest=lambda token: ('import', token)))
        client = AsyncMock(return_value=Success())
        client._switch_dc = AsyncMock()
        client._on_login = AsyncMock()
        qr = SimpleNamespace(_request='export', _resp=Migrate())
        with patch.dict('sys.modules', {'telethon': SimpleNamespace(types=types, functions=functions)}):
            result = await worker.poll_login(client, qr)
        self.assertEqual(result.id, 1)
        client._switch_dc.assert_awaited_once_with(4)
        client.assert_awaited_once_with(('import', b'private'))

    async def test_initial_qr_can_already_be_accepted_without_image_fields(self):
        import account_telegram_worker as worker
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        class PasswordNeeded(Exception): pass
        me = SimpleNamespace(id=9, bot=False)
        first = SimpleNamespace(connect=AsyncMock(), get_me=AsyncMock(side_effect=[None, me]),
            qr_login=AsyncMock(return_value=object()), disconnect=AsyncMock(),
            session=SimpleNamespace(save=lambda: None))
        second = SimpleNamespace(connect=AsyncMock(), get_me=AsyncMock(return_value=me),
            disconnect=AsyncMock(), session=SimpleNamespace(save=lambda: None))
        clients = iter([first, second])
        events = []
        await worker.run_flow(lambda: next(clients), events.append, None,
            SimpleNamespace(SessionPasswordNeededError=PasswordNeeded), None,
            AsyncMock(return_value=me), clock=lambda: 1000)
        self.assertEqual(events[-1]['phase'], 'connected')

    async def test_eight_minute_budget_stops_before_renewal(self):
        import account_telegram_worker as worker
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        class PasswordNeeded(Exception): pass
        now = [1000]
        qr = SimpleNamespace(url='tg://private', expires=SimpleNamespace(timestamp=lambda: 1001),
                             recreate=AsyncMock())
        client = SimpleNamespace(connect=AsyncMock(), get_me=AsyncMock(return_value=None),
            qr_login=AsyncMock(return_value=qr), disconnect=AsyncMock(),
            session=SimpleNamespace(save=lambda: None))
        async def sleep(delay): now[0] += 500
        events = []
        await worker.run_flow(lambda: client, events.append, None,
            SimpleNamespace(SessionPasswordNeededError=PasswordNeeded), lambda url: b'PNG',
            AsyncMock(return_value=None), clock=lambda: now[0], sleep=sleep)
        self.assertEqual(events[-1]['phase'], 'expired')
        qr.recreate.assert_not_awaited()
        client.disconnect.assert_awaited_once()

    async def test_factory_login_never_fetches_update_difference_and_preserves_dc(self):
        import account_telegram_worker as worker
        from types import SimpleNamespace
        from unittest.mock import Mock
        class BaseClient:
            def __init__(self, session, *args, **options):
                self.session = session
                self.options = options
                self._mb_entity_cache = SimpleNamespace(set_self_user=Mock())
            async def _on_login(self, user):
                raise AssertionError('Telethon base _on_login fetches message updates')
        for fresh in (True, False):
            with self.subTest(fresh=fresh):
                session = SimpleNamespace(server_address='2001:67c:4e8:f004::a',
                                          set_dc=Mock(), close=Mock())
                path = Mock()
                path.exists.return_value = not fresh
                modules = {'telethon': SimpleNamespace(TelegramClient=BaseClient),
                    'telethon.sessions': SimpleNamespace(SQLiteSession=lambda p: session)}
                with patch.dict('sys.modules', modules), patch.object(worker, '_SESSION', path):
                    client = worker.client_factory(1, 'private', '2606:4700::1')()
                    user = SimpleNamespace(id=8, bot=False, access_hash=123)
                    self.assertIs(await client._on_login(user), user)
                self.assertFalse(client.options['receive_updates'])
                self.assertFalse(client.options['catch_up'])
                self.assertTrue(client._authorized)
                if fresh:
                    session.set_dc.assert_called_once_with(2, '2001:67c:4e8:f002::a', 443)
                else:
                    session.set_dc.assert_not_called()

    async def test_qr_success_still_requires_get_me(self):
        import account_telegram_worker as worker
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        class PasswordNeeded(Exception): pass
        errors = SimpleNamespace(SessionPasswordNeededError=PasswordNeeded)
        qr = SimpleNamespace(url='tg://private', expires=SimpleNamespace(timestamp=lambda: 1020))
        client = SimpleNamespace(connect=AsyncMock(), get_me=AsyncMock(return_value=None),
            disconnect=AsyncMock(), session=SimpleNamespace(save=lambda: None),
            qr_login=AsyncMock(return_value=qr))
        me = SimpleNamespace(id=42, bot=False)
        events = []
        from unittest.mock import Mock
        factory = Mock(return_value=client)
        with self.assertRaises(ValueError):
            await worker.run_flow(factory, events.append, None, errors,
                lambda url: b'PNG', AsyncMock(return_value=me), clock=lambda: 1000)
        factory.assert_called_once()
        self.assertNotIn('connected', [e['phase'] for e in events])

    async def test_mismatch_on_reopen_never_connected(self):
        import account_telegram_worker as worker
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        clients = iter([SimpleNamespace(connect=AsyncMock(),
            get_me=AsyncMock(return_value=SimpleNamespace(id=i, bot=False)),
            disconnect=AsyncMock(), session=SimpleNamespace(save=lambda: None)) for i in (1, 2)])
        events = []
        with self.assertRaises(ValueError):
            await worker.run_flow(lambda: next(clients), events.append, None, None, None, None)
        self.assertNotIn('connected', [e['phase'] for e in events])

    async def test_qr_and_two_factor_use_same_client(self):
        import account_telegram_worker as worker
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        class PasswordNeeded(Exception): pass
        class PasswordInvalid(Exception): pass
        errors = SimpleNamespace(SessionPasswordNeededError=PasswordNeeded,
                                 PasswordHashInvalidError=PasswordInvalid)
        me = SimpleNamespace(id=42, username='chosen', bot=False)
        qr = SimpleNamespace(url='tg://private', expires=SimpleNamespace(timestamp=lambda: 1020))
        first = SimpleNamespace(connect=AsyncMock(), get_me=AsyncMock(side_effect=[None, me]),
            disconnect=AsyncMock(), session=SimpleNamespace(save=lambda: None),
            qr_login=AsyncMock(return_value=qr), sign_in=AsyncMock())
        second = SimpleNamespace(connect=AsyncMock(), get_me=AsyncMock(return_value=me),
            disconnect=AsyncMock(), session=SimpleNamespace(save=lambda: None))
        clients = iter([first, second])
        events = []
        poll = AsyncMock(side_effect=PasswordNeeded())
        password = AsyncMock(return_value='local-only')
        await worker.run_flow(lambda: next(clients), events.append, password, errors,
            lambda url: b'PNG', poll, clock=lambda: 1000)
        first.sign_in.assert_awaited_once_with(password='local-only')
        self.assertIn('password_required', [e['phase'] for e in events])
        self.assertEqual(events[-1]['phase'], 'connected')
        self.assertNotIn('tg://', str(events))
        self.assertNotIn('local-only', str(events))


if __name__ == '__main__':
    unittest.main()
