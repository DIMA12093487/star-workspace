"""Offline deletion: exact slot, durable tombstones and reversible local archive."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from account_registry import AccountRegistry, DEFAULT_IDS

class DeletionTests(unittest.TestCase):
    def test_delete_archives_exact_session_and_legacy_tombstone_survives_reload(self):
        with tempfile.TemporaryDirectory() as directory:
            services={}
            def factory(p,i,path):
                service=Mock(status=lambda: {'phase':'disconnected'}, avatar=lambda:None)
                services[i]=service
                return service
            registry=AccountRegistry(directory,factory=factory)
            first=registry.create('telegram'); second=registry.create('telegram')
            session=Path(directory)/'telegram'/first['id'];session.mkdir(parents=True)
            (session/'panel.session').write_bytes(b'TESTONLY SESSION')
            registry.delete('telegram',first['id'])
            services[first['id']].cancel.assert_called_once()
            services[second['id']].cancel.assert_not_called()
            self.assertFalse(session.exists())
            archived=list((Path(directory)/'archive').rglob('panel.session'))
            self.assertEqual(len(archived),1)
            self.assertEqual(archived[0].read_bytes(),b'TESTONLY SESSION')
            legacy=DEFAULT_IDS['email']; registry.delete('email',legacy)
            reloaded=AccountRegistry(directory,factory=factory)
            self.assertNotIn(legacy,[r['id'] for r in reloaded.accounts('email')])
            self.assertNotIn(first['id'],[r['id'] for r in reloaded.accounts('telegram')])
            with self.assertRaises(KeyError):registry.service('telegram',first['id'])
            with self.assertRaises(ValueError):registry.delete('telegram','../escape')

    def test_failed_metadata_write_restores_session_and_slot(self):
        with tempfile.TemporaryDirectory() as directory:
            service=Mock(status=lambda:{'phase':'disconnected'},avatar=lambda:None)
            registry=AccountRegistry(directory,factory=lambda *a:service,include_legacy=False)
            ident=registry.create('whatsapp')['id']
            session=Path(directory)/'whatsapp'/ident; session.mkdir(parents=True)
            (session/'marker').write_text('TESTONLY')
            with patch.object(registry,'_save',side_effect=OSError('TESTONLY disk failure')):
                with self.assertRaises(OSError):registry.delete('whatsapp',ident)
            self.assertEqual((session/'marker').read_text(),'TESTONLY')
            self.assertEqual(registry.accounts('whatsapp')[0]['id'],ident)

    def test_busy_browser_profile_is_not_moved_or_tombstoned(self):
        with tempfile.TemporaryDirectory() as directory:
            service=Mock(status=lambda:{'phase':'disconnected'},avatar=lambda:None,wait_closed=lambda timeout:False)
            registry=AccountRegistry(directory,factory=lambda *a:service,include_legacy=False)
            ident=registry.create('whatsapp')['id']
            source=Path(directory)/'whatsapp'/ident;source.mkdir(parents=True)
            with self.assertRaises(ValueError):registry.delete('whatsapp',ident)
            self.assertTrue(source.exists())
            self.assertEqual(registry.accounts('whatsapp')[0]['id'],ident)

    def test_windows_reparse_point_is_rejected_before_archiving(self):
        import os
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            service=Mock(status=lambda:{'phase':'disconnected'},avatar=lambda:None)
            registry=AccountRegistry(directory,factory=lambda *a:service,include_legacy=False)
            ident=registry.create('telegram')['id']
            source=Path(directory)/'telegram'/ident;source.mkdir(parents=True)
            original=os.lstat
            def lstat(path,*a,**kw):
                if Path(path)==source:return SimpleNamespace(st_mode=0o40755,st_file_attributes=0x400)
                return original(path,*a,**kw)
            with patch('account_registry.os.lstat',side_effect=lstat):
                with self.assertRaises(ValueError):registry.delete('telegram',ident)
            self.assertTrue(source.exists())

if __name__=='__main__':unittest.main()
