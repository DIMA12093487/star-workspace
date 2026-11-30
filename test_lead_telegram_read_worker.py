import asyncio
from datetime import datetime, timezone
import importlib
from types import SimpleNamespace as NS
import unittest

class Client:
    def __init__(self): self.calls=[]; self.session=NS(close=lambda:None)
    async def connect(self): self.calls.append('connect')
    async def disconnect(self): self.calls.append('disconnect')
    async def get_me(self): self.calls.append('get_me'); return NS(id=7,bot=False)
    async def __call__(self,request):
        self.calls.append(request)
        from telethon import types, functions
        if isinstance(request,functions.contacts.ResolveUsernameRequest):
            return NS(peer=types.PeerUser(8),users=[NS(id=8,access_hash=123,username='client_name')],chats=[])
        if isinstance(request,functions.messages.GetHistoryRequest):
            return NS(messages=[NS(id=10,peer_id=types.PeerUser(8),out=False,date=datetime(2026,11,9,tzinfo=timezone.utc),message='hello',edit_date=None)])
        raise AssertionError('Forbidden RPC')

class TelegramTests(unittest.TestCase):
    def test_complete_rpc_window_counts_service_and_empty_separately(self):
        from telethon import types, functions
        from lead_telegram_read_worker import run_read
        date=datetime(2026,11,9,tzinfo=timezone.utc)
        class WindowClient(Client):
            async def __call__(self, request):
                if isinstance(request, functions.messages.GetHistoryRequest):
                    return types.messages.MessagesSlice(count=3,messages=[
                        types.Message(id=10,peer_id=types.PeerUser(8),date=date,message='hi'),
                        types.MessageService(id=11,peer_id=types.PeerUser(8),date=date,action=types.MessageActionHistoryClear()),
                        types.MessageEmpty(id=12,peer_id=types.PeerUser(8))],chats=[],users=[],topics=[])
                return await super().__call__(request)
        result=asyncio.run(run_read(WindowClient(),dict(action='read',endpoint='@client_name',peer_id='telegram:7:user:8')))
        self.assertEqual([m['id'] for m in result['messages']],['10'])
        self.assertTrue(result['coverage']['complete'])
        self.assertTrue(result['coverage']['history_complete'])
        self.assertEqual(result['coverage']['reconcile'],dict(kind='telegram_latest_ids',min_id=1,observed_ids=['10','11','12']))

    def test_malformed_dated_message_cannot_authorize_reconciliation(self):
        from telethon import types, functions
        from lead_telegram_read_worker import run_read
        class BadClient(Client):
            async def __call__(self,request):
                if isinstance(request,functions.messages.GetHistoryRequest):
                    return types.messages.MessagesSlice(count=1,messages=[types.Message(id=10,peer_id=types.PeerUser(8),date=None,message='x')],chats=[],users=[],topics=[])
                return await super().__call__(request)
        with self.assertRaisesRegex(ValueError,'date'):
            asyncio.run(run_read(BadClient(),dict(action='read',endpoint='@client_name',peer_id='telegram:7:user:8')))

    def test_empty_recent_or_inexact_window_is_not_complete_history(self):
        from telethon import types, functions
        from lead_telegram_read_worker import run_read
        for count,inexact in [(1,False),(0,True)]:
            class PartialClient(Client):
                async def __call__(self,request):
                    if isinstance(request,functions.messages.GetHistoryRequest):
                        return types.messages.MessagesSlice(count=count,inexact=inexact,messages=[],chats=[],users=[],topics=[])
                    return await super().__call__(request)
            result=asyncio.run(run_read(PartialClient(),dict(action='read',endpoint='@client_name',peer_id='telegram:7:user:8')))
            self.assertFalse(result['coverage']['complete'])
            self.assertFalse(result['coverage']['history_complete'])
            self.assertNotIn('reconcile',result['coverage'])

    def test_verified_exact_peer_history_only(self):
        mod=importlib.import_module('lead_telegram_read_worker'); client=Client()
        result=asyncio.run(mod.run_read(client,{'endpoint':'https://t.me/client_name','action':'read','peer_id':'telegram:7:user:8'}))
        self.assertEqual(result['messages'][0]['text'],'hello')
        self.assertEqual(result['peer_id'],'telegram:7:user:8')
        self.assertFalse(result['coverage']['complete'])
        self.assertFalse(result['coverage']['history_complete'])
        self.assertEqual(result['coverage']['since'],result['messages'][0]['timestamp'])
        self.assertLessEqual(result['coverage']['since'],result['coverage']['through'])
        self.assertLessEqual(result['coverage']['through'],result['coverage']['checked_at'])
        self.assertEqual(result['coverage']['scope'],'selected_peer_latest_window')
        self.assertEqual([type(c).__name__ for c in client.calls if not isinstance(c,str)],['ResolveUsernameRequest','GetHistoryRequest'])
        self.assertEqual(client.calls[-1],'disconnect')

class TelegramSafetyTests(unittest.TestCase):
    def test_channel_rejected_before_history(self):
        from telethon import types, functions
        from lead_telegram_read_worker import run_read
        class ChannelClient(Client):
            async def __call__(self, request):
                if isinstance(request, functions.contacts.ResolveUsernameRequest):
                    return NS(peer=types.PeerChannel(8), users=[], chats=[NS(id=8, username='client_name', access_hash=123)])
                return await super().__call__(request)
        client=ChannelClient()
        with self.assertRaisesRegex(ValueError, 'personal'):
            asyncio.run(run_read(client, dict(action='read', endpoint='@client_name',peer_id='telegram:7:channel:8')))
        self.assertFalse(any(type(c).__name__=='GetHistoryRequest' for c in client.calls))

    def test_missing_auth_key_rejected_before_connect(self):
        mod=importlib.import_module('lead_telegram_read_worker')
        client=Client(); client.session.auth_key=None
        worker=NS(client_factory=lambda *a:lambda:client)
        with self.assertRaisesRegex(ValueError,'Saved authorization'):
            mod.saved_client(worker,1,'fixture',None)
        self.assertEqual(client.calls,[])

    def test_peer_identity_change_never_reads_history(self):
        mod=importlib.import_module('lead_telegram_read_worker'); client=Client()
        with self.assertRaisesRegex(ValueError,'Binding identity'):
            asyncio.run(mod.run_read(client,dict(action='read',endpoint='@client_name',peer_id='telegram:9:user:8')))
        self.assertFalse(any(type(c).__name__=='GetHistoryRequest' for c in client.calls))
        self.assertEqual(client.calls[-1],'disconnect')

    def test_private_and_nonpublic_endpoints_rejected(self):
        mod=importlib.import_module('lead_telegram_read_worker')
        for endpoint in ['https://t.me/+invite','https://t.me/c/123/4','12345','../panel.session','https://evil.test/client_name','https://t.me/client_name/4','https://t.me/client_name?start=x']:
            with self.subTest(endpoint=endpoint), self.assertRaises(ValueError): mod.public_username(endpoint)

if __name__=='__main__': unittest.main()

