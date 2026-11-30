"""Offline isolation and self-only identity tests."""
import asyncio
import base64
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, AsyncMock, patch

class ProviderSlots(unittest.TestCase):
    def test_telegram_worker_is_given_only_its_own_session_directory(self):
        from account_telegram import AccountTelegram
        proc=Mock(); proc.poll.return_value=None
        launch=Mock(return_value=proc)
        backend=AccountTelegram(popen=launch,background=False,session_dir=Path('C:/fixture/one'))
        backend.start()
        self.assertEqual(launch.call_args.args[0][-2:],['--session-dir',str(Path('C:/fixture/one'))])
        backend.cancel()

    def test_whatsapp_uses_per_slot_profile_and_never_claims_identity(self):
        import account_whatsapp
        from test_account_whatsapp import FakePlaywright,wait_phase
        fake=FakePlaywright(); fake.context.pages[0].connected.set()
        connector=account_whatsapp.WhatsAppConnector(profile='C:/fixture/wa-two',playwright_factory=lambda:fake,profile_guard=lambda:nullcontext())
        connector.start(); wait_phase(connector,'connected'); connector._thread.join(2)
        self.assertEqual(fake.launches[0][0],'C:/fixture/wa-two')
        self.assertFalse(connector.status()['identity_verified'])
        self.assertNotIn('phone',connector.status())

    def test_telegram_accepts_only_verified_self_identity_and_local_avatar(self):
        from account_telegram import AccountTelegram
        proc=Mock(); proc.poll.return_value=None
        backend=AccountTelegram(popen=lambda *a,**k:proc,background=False)
        backend.start()
        png=b'\x89PNG\r\n\x1a\nfixture'
        backend._accept(dict(phase='connected',verified=True,reopened=True,user_id=2,name='Owner',phone='+123456789',username='owner',avatar_png=base64.b64encode(png).decode()))
        self.assertTrue(backend.status()['identity_verified'])
        self.assertEqual(backend.status()['name'],'Owner')
        self.assertEqual(backend.status()['phone'],'+123456789')
        self.assertEqual(backend.avatar(),png)
        backend.cancel()
        self.assertIsNone(backend.avatar())

class WorkerIdentity(unittest.IsolatedAsyncioTestCase):
    async def test_verified_self_profile_and_only_own_avatar(self):
        import account_telegram_worker as worker
        me=SimpleNamespace(id=2,bot=False,username='owner',first_name='Own',last_name='Name',phone='123456789')
        clients=[SimpleNamespace(connect=AsyncMock(),get_me=AsyncMock(return_value=me),disconnect=AsyncMock(),session=SimpleNamespace(save=lambda:None)),SimpleNamespace(connect=AsyncMock(),get_me=AsyncMock(return_value=me),disconnect=AsyncMock(),session=SimpleNamespace(save=lambda:None),download_profile_photo=AsyncMock(return_value=b'\x89PNG\r\n\x1a\nfixture'))]
        second=clients[1]; it=iter(clients); events=[]
        await worker.run_flow(lambda:next(it),events.append,None,None,None,None)
        self.assertEqual(events[-1]['name'],'Own Name')
        self.assertEqual(events[-1]['phone'],'123456789')
        second.download_profile_photo.assert_awaited_once_with(me,file=bytes,download_big=False)

if __name__=='__main__':unittest.main()
