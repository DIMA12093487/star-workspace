"""Offline multi-account tests; no live providers."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

class RegistryTests(unittest.TestCase):
    def test_create_is_passive_isolated_persistent_and_rejects_paths(self):
        import account_registry
        with tempfile.TemporaryDirectory() as directory:
            factory = Mock(side_effect=lambda provider, ident, path: Mock(status=lambda: {'phase':'disconnected','outbound_allowed':True}))
            registry = account_registry.AccountRegistry(directory, factory=factory, include_legacy=False)
            first = registry.create('telegram', 'One')
            second = registry.create('telegram', 'Two')
            self.assertRegex(first['id'], r'^[a-f0-9]{32}$')
            self.assertNotEqual(first['id'], second['id'])
            self.assertFalse(first['outbound_allowed'])
            for call in factory.mock_calls:
                self.assertNotIn('start', str(call))
            reloaded = account_registry.AccountRegistry(directory, factory=factory, include_legacy=False)
            self.assertEqual([a['id'] for a in reloaded.accounts('telegram')], [first['id'],second['id']])
            with self.assertRaises(ValueError): registry.service('telegram', '../escape')
            with self.assertRaises(KeyError): registry.service('telegram', 'f'*32)

    def test_real_provider_slots_are_passive_and_only_metadata_is_persisted(self):
        import account_registry
        import json
        import concurrent.futures
        with tempfile.TemporaryDirectory() as directory, patch('subprocess.Popen',side_effect=AssertionError('No worker')), patch('socket.socket.connect',side_effect=AssertionError('No network')):
            registry=account_registry.AccountRegistry(directory,include_legacy=False)
            for provider in account_registry.PROVIDERS:
                first=registry.create(provider,'Work')
                second=registry.create(provider,'Another')
                self.assertEqual(len(registry.accounts(provider)),2)
                self.assertEqual(first['phase'],'disconnected')
                self.assertIsNot(registry.service(provider,first['id']),registry.service(provider,second['id']))
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                accounts=list(pool.map(lambda _:registry.create('email'),range(8)))
            self.assertEqual(len({a['id'] for a in accounts}),8)
            data=json.loads((Path(directory)/'accounts.json').read_text())
            self.assertEqual(len(data),14)
            self.assertTrue(all(set(r)=={'provider','id','label'} for r in data))

    def test_default_slots_reuse_legacy_services_and_existing_paths(self):
        import account_registry
        import account_telegram
        import account_whatsapp
        with tempfile.TemporaryDirectory() as directory:
            registry=account_registry.AccountRegistry(directory)
            self.assertIs(registry.service('telegram',account_registry.DEFAULT_IDS['telegram']),account_telegram)
            self.assertIs(registry.service('whatsapp',account_registry.DEFAULT_IDS['whatsapp']),account_whatsapp)
            self.assertIsNone(account_telegram._backend._session_dir)
            self.assertEqual(account_whatsapp._connector._profile,account_whatsapp._PROFILE)
            self.assertFalse((Path(directory)/'accounts.json').exists())

    def test_invalid_labels_and_failed_write_do_not_leave_ghost_slots(self):
        import account_registry
        with tempfile.TemporaryDirectory() as directory:
            registry=account_registry.AccountRegistry(directory,include_legacy=False)
            for label in ('x'*101,'bad\nlabel',123):
                with self.assertRaises(ValueError): registry.create('email',label)
            with patch('account_registry.os.replace',side_effect=OSError('disk unavailable')):
                with self.assertRaises(OSError): registry.create('email')
            self.assertEqual(registry.accounts('email'),[])

if __name__ == '__main__': unittest.main()
