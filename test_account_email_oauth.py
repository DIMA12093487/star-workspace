"""Offline OAuth fixtures only; no provider login or mail access."""
import json
from pathlib import Path
import tempfile
import unittest
from urllib.parse import parse_qs, urlsplit, urlencode
from urllib.request import urlopen

class EmailOAuthTests(unittest.TestCase):
    def test_google_popup_callback_identity_only_separate_storage(self):
        from account_email_oauth import EmailOAuthConnector
        from google_auth_ui import _GoogleFlow
        calls=[]
        class Credentials:
            token='fixture-access'
            scopes=['openid','email','profile']
            granted_scopes=scopes
        class Flow(_GoogleFlow):
            def fetch_token(self, **kwargs):
                calls.append(kwargs); self.credentials=Credentials()
        with tempfile.TemporaryDirectory() as d:
            home=Path(d); client=home/'client.json'; slot=home/'slot'
            client.write_text(json.dumps({'installed':{'client_id':'fixture','client_secret':'fixture','auth_uri':'https://accounts.google.com/o/oauth2/auth','token_uri':'https://oauth2.googleapis.com/token','redirect_uris':['http://localhost']}}))
            sheets=home/'google_token.json'; sheets.write_text('untouched')
            service=EmailOAuthConnector(slot, client_path=client, flow_factory=Flow, identity_verifier=lambda c:{'sub':'fixture-sub','email':'owner@example.com','email_verified':True,'name':'Owner'})
            self.addCleanup(service.cancel)
            self.assertEqual(service.status()['phase'],'disconnected'); self.assertEqual(calls,[])
            result=service.start({'provider':'google'})
            self.assertEqual(result['phase'],'waiting'); self.assertNotIn('authorization_url',service.status())
            q=parse_qs(urlsplit(result['authorization_url']).query)
            self.assertEqual(set(q['scope'][0].split()),{'openid','email','profile'})
            self.assertNotIn('include_granted_scopes',q)
            self.assertEqual(q['access_type'],['online'])
            from urllib.error import HTTPError
            with self.assertRaises(HTTPError) as bad:
                urlopen(q['redirect_uri'][0]+'?'+urlencode({'state':'wrong-state','code':'fixture-code'}))
            self.assertEqual(bad.exception.code,400)
            self.assertEqual(calls,[])
            self.assertEqual(service.status()['phase'],'waiting')
            url=q['redirect_uri'][0]+'?'+urlencode({'state':q['state'][0],'code':'fixture-code'})
            with urlopen(url) as r:self.assertEqual(r.status,200)
            state=service.status(); self.assertEqual(state['phase'],'connected')
            self.assertEqual(state['email'],'owner@example.com'); self.assertFalse(state['outbound_allowed']);self.assertFalse(state['conversations_allowed'])
            self.assertEqual(sheets.read_text(),'untouched')
            self.assertNotIn('fixture-access',(slot/'identity.json').read_text())
            self.assertEqual(EmailOAuthConnector(slot,client_path=client).status()['email'],'owner@example.com')

    def test_missing_providers_and_password_payload_never_start(self):
        from account_email_oauth import EmailOAuthConnector, validate_config
        with tempfile.TemporaryDirectory() as d:
            service=EmailOAuthConnector(Path(d)/'slot',client_path=Path(d)/'missing')
            self.assertFalse(service.status()['oauth_providers'][0]['available'])
            for p in ['google','yandex','mailru']:
                self.assertEqual(service.start({'provider':p})['phase'],'error')
            with self.assertRaises(ValueError):validate_config({'email':'a@b.ru','password':'no'})
            self.assertFalse((Path(d)/'slot').exists())

if __name__=='__main__':unittest.main()
