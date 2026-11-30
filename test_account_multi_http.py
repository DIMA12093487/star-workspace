"""Offline HTTP contract for account slots. Does not bind/restart a server."""
import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch
import server
from test_selected_exports_http import Connection

class FakeService:
    def __init__(self): self.calls=[]
    def status(self): return dict(phase='connected',name='Owner',phone='+123456789',username='own',identity_verified=True,profile_observed=True,outbound_allowed=True,secret='SECRET',avatar_url='https://evil.example/avatar')
    def start(self,*args): self.calls.append(('start',args)); return self.status()
    def password(self,value): self.calls.append(('password',)); return self.status()
    def cancel(self): self.calls.append(('cancel',)); return self.status()
    def avatar(self):
        import io
        from PIL import Image
        output=io.BytesIO()
        Image.new('RGB',(4,4),'red').save(output,format='PNG')
        return output.getvalue()
    def qr_png(self): return b'\x89PNG\r\n\x1a\nFIXTURE'

class MultiRoutes(unittest.TestCase):
    def setUp(self):
        from account_registry import AccountRegistry
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.services={}
        def factory(provider,ident,path):
            service=FakeService(); self.services[ident]=service; return service
        self.registry=AccountRegistry(self.temp.name,factory=factory,include_legacy=False)
        self.fake=types.SimpleNamespace(server_port=8766,manager=types.SimpleNamespace(store=object()),crm=types.SimpleNamespace(dispatch=lambda *a:False),account_registry=self.registry)

    def request(self,path,method='GET',body=None,*,origin='http://127.0.0.1:8766',site=None,host='127.0.0.1:8766',raw_body=None):
        raw=raw_body if raw_body is not None else json.dumps(body).encode() if body is not None else b''
        headers=f'Host: {host}\r\n'
        if origin is not None: headers+=f'Origin: {origin}\r\n'
        if site: headers+=f'Sec-Fetch-Site: {site}\r\n'
        if method=='POST': headers+=f'X-Repustar-Request: 1\r\nContent-Type: application/json\r\nContent-Length: {len(raw)}\r\n'
        connection=Connection((method+' '+path+' HTTP/1.1\r\n'+headers+'\r\n').encode()+raw)
        server.Handler(connection,('127.0.0.1',1),self.fake)
        head,data=connection.output.getvalue().split(b'\r\n\r\n',1)
        return int(head.split()[1]),data,head

    def test_create_list_explicit_start_and_local_avatar(self):
        for provider in ('telegram','whatsapp','email'):
            base='/api/account-connections/'+provider+'/accounts'
            code,raw,_=self.request(base,'POST',{'label':'Work'})
            self.assertEqual(code,201)
            account=json.loads(raw); ident=account['id']; service=self.services[ident]
            self.assertEqual(service.calls,[])
            self.assertFalse(account['outbound_allowed'])
            self.assertNotIn(b'SECRET',raw)
            self.assertNotIn(b'https://evil',raw)
            self.assertEqual(account['avatar_url'],base+'/'+ident+'/avatar')
            self.assertEqual(json.loads(self.request(base)[1])['accounts'][0]['id'],ident)
            if provider!='email':
                self.assertEqual(self.request(base+'/'+ident+'/start','POST',{})[0],200)
                self.assertEqual(service.calls,[('start',())])
            self.assertEqual(self.request(base+'/'+ident+'/avatar')[0],200)
            self.assertEqual(self.request(base+'/'+ident+'/status')[0],200)

    def test_guards_body_whitelist_unknown_id_and_methods(self):
        base='/api/account-connections/telegram/accounts'
        self.assertEqual(self.request(base,'POST',{},origin=None)[0],403)
        self.assertEqual(self.request(base,site='cross-site')[0],403)
        self.assertEqual(self.request(base,host='evil.example')[0],403)
        self.assertEqual(self.request(base,'POST',{'path':'escape'})[0],400)
        self.assertEqual(self.request(base,'POST',raw_body=b'{"label":"x","label":"y"}')[0],400)
        self.assertEqual(self.request(base,'POST',raw_body=b' '*65537)[0],413)
        self.assertEqual(self.request(base+'/'+'f'*32+'/status')[0],404)
        self.assertEqual(self.request(base+'/../../status')[0],404)
        ident=json.loads(self.request(base,'POST',{})[1])['id']
        self.assertEqual(self.request(base+'/'+ident+'/start')[0],405)
        self.assertEqual(self.request(base+'/'+ident+'/status','POST',{})[0],405)
        self.assertEqual(self.request(base+'/'+ident+'/start','POST',{'path':'escape'})[0],400)
        self.assertEqual(self.services[ident].calls,[])

    def test_email_configuration_is_validated_before_transport(self):
        from test_account_email import CONFIG
        base='/api/account-connections/email/accounts'
        ident=json.loads(self.request(base,'POST',{})[1])['id']
        start=base+'/'+ident+'/start'
        self.assertEqual(self.request(start,'POST',dict(CONFIG,smtp_port=25))[0],400)
        self.assertEqual(self.request(start,'POST',dict(CONFIG,imap_port=143))[0],400)
        self.assertEqual(self.request(start,'POST',CONFIG)[0],400)
        self.assertEqual(self.services[ident].calls,[])
        self.assertEqual(self.request(start,'POST',{'provider':'google'})[0],200)
        self.assertEqual(self.services[ident].calls,[('start',({'provider':'google'},))])
        self.assertEqual(self.request(base+'/'+ident+'/password','POST',{'password':'secret'})[0],400)

    def test_email_oauth_start_url_is_returned_only_for_explicit_start(self):
        from account_registry import AccountRegistry
        from account_email_oauth import EmailOAuthConnector
        client=Path(self.temp.name)/'client.json'
        client.write_text(json.dumps({'installed':{'client_id':'fixture','client_secret':'fixture','auth_uri':'https://accounts.google.com/o/oauth2/auth','token_uri':'https://oauth2.googleapis.com/token'}}))
        services=[]
        def factory(provider,ident,path):
            connector=EmailOAuthConnector(path,client_path=client);services.append(connector);return connector
        self.fake.account_registry=AccountRegistry(Path(self.temp.name)/'oauth',factory=factory,include_legacy=False)
        self.addCleanup(lambda:[s.cancel() for s in services])
        base='/api/account-connections/email/accounts'
        created=json.loads(self.request(base,'POST',{})[1]);ident=created['id']
        self.assertTrue(created['oauth_providers'][0]['available'])
        self.assertFalse(created['oauth_providers'][1]['available'])
        self.assertNotIn('authorization_url',created)
        code,raw,_=self.request(base+'/'+ident+'/start','POST',{'provider':'google'})
        self.assertEqual(code,200)
        self.assertTrue(json.loads(raw)['authorization_url'].startswith('https://accounts.google.com/'))
        state=json.loads(self.request(base+'/'+ident+'/status')[1])
        self.assertEqual(state['phase'],'waiting');self.assertNotIn('authorization_url',state)
        self.assertFalse(state['conversations_allowed']);self.assertFalse(state['outbound_allowed'])

    def test_new_static_asset_routes_registered(self):
        for path in ('/account-workspace.js','/account-workspace.css'):
            self.assertIn(path,server.STATIC_ROUTES)

    def test_whatsapp_unknown_identity_cannot_be_promoted_by_snapshot(self):
        value=server.account_connection_response('whatsapp',dict(phase='connected',identity_verified=True,name='Unproven',phone='+123456789',username='unproven',outbound_allowed=True,avatar_url='https://external.example'), 'a'*32)
        self.assertFalse(value['identity_verified'])
        self.assertFalse(value['outbound_allowed'])
        for key in ('name','phone','username','avatar_url'): self.assertNotIn(key,value)

    def test_registry_lifecycle_is_lazy_singleton_and_cancelled_on_server_close(self):
        registry=types.SimpleNamespace(cancel=unittest.mock.Mock())
        with patch('account_registry.AccountRegistry',return_value=registry) as factory:
            http=server.LocalServer(('127.0.0.1',0),server.Handler)
            try:
                factory.assert_not_called()
                self.assertIs(http.account_registry,registry)
                self.assertIs(http.account_registry,registry)
                factory.assert_called_once()
            finally: http.server_close()
        registry.cancel.assert_called_once()

if __name__=='__main__': unittest.main()
