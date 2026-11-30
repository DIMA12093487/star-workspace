"""Offline account persistence contracts; fixture data and temporary roots only."""
import io
import tempfile
import unittest
from pathlib import Path
from PIL import Image
from account_registry import AccountRegistry

class Service:
    def __init__(self):
        self.state={'phase':'disconnected'}
        self.image=None
    def status(self): return dict(self.state)
    def avatar(self): return self.image
    def cancel(self): self.state={'phase':'disconnected'}

def png():
    stream=io.BytesIO(); Image.new('RGB',(4,4),'red').save(stream,format='PNG'); return stream.getvalue()

class PersistenceTests(unittest.TestCase):
    def test_verified_photo_survives_restart_without_claiming_live_connection(self):
        with tempfile.TemporaryDirectory() as root:
            service=Service()
            registry=AccountRegistry(root,factory=lambda *a:service,include_legacy=False)
            ident=registry.create('telegram')['id']
            service.state=dict(phase='connected',identity_verified=True,name='Owner',user_id=42,avatar_kind='provider_photo',session_saved=True)
            service.image=png()
            live=registry.snapshot('telegram',ident)
            self.assertEqual(live.get('avatar_kind'),'provider_photo')
            self.assertGreater(live['last_verified'],0)
            restored=AccountRegistry(root,factory=lambda *a:Service(),include_legacy=False)
            state=restored.snapshot('telegram',ident)
            self.assertEqual(state['phase'],'disconnected')
            self.assertFalse(state['identity_verified'])
            self.assertTrue(state['restored'])
            self.assertTrue(state['stale'])
            self.assertEqual(state['name'],'Owner')
            self.assertEqual(state['avatar_revision'],live['avatar_revision'])
            self.assertEqual(restored.avatar('telegram',ident),service.image)

    def test_registry_save_does_not_overwrite_preexisting_temporary_link(self):
        import os
        with tempfile.TemporaryDirectory() as root:
            directory=Path(root)/'accounts'; directory.mkdir()
            victim=Path(root)/'unrelated.txt'; victim.write_text('do not overwrite')
            os.link(victim,directory/'accounts.json.tmp')
            registry=AccountRegistry(directory,factory=lambda *a:Service(),include_legacy=False)
            registry.create('email')
            self.assertEqual(victim.read_text(),'do not overwrite')
            self.assertEqual(len(AccountRegistry(directory,factory=lambda *a:Service(),include_legacy=False).accounts('email')),1)

    def test_registry_refuses_redirected_metadata_and_provider_slot(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as root:
            registry=AccountRegistry(root,factory=lambda *a:Service(),include_legacy=False)
            ident=registry.create('email')['id']
            metadata=Path(root)/'accounts.json'
            slot=Path(root)/'email'/ident
            for target in (metadata,slot):
                with self.subTest(target=target.name):
                    with patch.object(Path,'is_symlink',autospec=True,side_effect=lambda path:path==target):
                        with self.assertRaises(ValueError):
                            restored=AccountRegistry(root,factory=lambda *a:Service(),include_legacy=False)
                            restored.service('email',ident)

    def test_label_edit_is_revision_checked_and_persistent(self):
        with tempfile.TemporaryDirectory() as root:
            registry=AccountRegistry(root,factory=lambda *a:Service(),include_legacy=False)
            state=registry.create('email')
            changed=registry.update_label('email',state['id'],'Work',expected_revision=state.get('revision',0))
            self.assertEqual(changed['label'],'Work')
            with self.assertRaises(ValueError): registry.update_label('email',state['id'],'Old',expected_revision=0)
            restored=AccountRegistry(root,factory=lambda *a:Service(),include_legacy=False)
            self.assertEqual(restored.accounts('email')[0]['label'],'Work')
            self.assertEqual(restored.accounts('email')[0]['revision'],1)

    def test_telegram_photo_provenance_and_observation_timestamp(self):
        import base64
        from unittest.mock import Mock
        from account_telegram import AccountTelegram
        service=AccountTelegram(background=False,clock=lambda:1234)
        service._proc=Mock()
        service._accept(dict(phase='connected',verified=True,reopened=True,user_id=42,avatar_png=base64.b64encode(png()).decode()))
        self.assertEqual(service.status().get('avatar_kind'),'provider_photo')
        self.assertEqual(service.status()['last_verified'],1234)
        self.assertTrue(service.status()['session_saved'])
        service._accept(dict(phase='connected',verified=True,reopened=True,user_id=42))
        service.avatar()
        self.assertEqual(service.status()['avatar_kind'],'initials')

    def test_cached_photo_kind_is_not_overwritten_by_disconnected_defaults(self):
        from account_cache import OwnProfileCache
        with tempfile.TemporaryDirectory() as root:
            cache=OwnProfileCache(root)
            cache.decorate(dict(phase='connected',identity_verified=True,avatar_kind='provider_photo'),png())
            state=OwnProfileCache(root).decorate(dict(phase='disconnected',avatar_kind='none',avatar_available=False,session_saved=False),None)
            self.assertEqual(state['avatar_kind'],'provider_photo')
            self.assertTrue(state['avatar_available'])
            (Path(root)/'own-avatar.png').write_bytes(b'\x89PNG\r\n\x1a\ncorrupt')
            broken=OwnProfileCache(root).decorate({'phase':'disconnected'},None)
            self.assertFalse(broken['avatar_available'])
            self.assertEqual(broken['avatar_kind'],'none')

    def test_restored_oauth_receipt_is_not_current_identity_or_mailbox_access(self):
        import json
        from account_email_oauth import EmailOAuthConnector
        with tempfile.TemporaryDirectory() as root:
            (Path(root)/'identity.json').write_text(json.dumps(dict(sub='fixture',email='owner@example.com',email_verified=True,name='Owner')))
            service=EmailOAuthConnector(root,client_path=Path(root)/'missing')
            state=service.status()
            self.assertEqual(state['phase'],'disconnected')
            self.assertFalse(state['identity_verified'])
            self.assertTrue(state['restored'])
            self.assertFalse(state['mailbox_read_available'])
            self.assertFalse(service.cancel()['identity_verified'])

    def test_whatsapp_observed_photo_is_not_verified_identity(self):
        from account_whatsapp import WhatsAppConnector
        service=WhatsAppConnector()
        service._avatar=png()
        service._publish('connected','fixture')
        state=service.status()
        self.assertEqual(state.get('avatar_kind'),'provider_photo')
        self.assertFalse(state['identity_verified'])
        self.assertIsNone(state['last_verified'])
        self.assertTrue(state['session_saved'])
        self.assertGreater(state['last_observed'],0)

if __name__=='__main__': unittest.main()
