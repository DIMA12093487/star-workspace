"""Offline saved-card detail transport contracts; no browser/network/real DB."""
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

class SavedCardTransportTests(unittest.TestCase):
    def test_dgis_uses_its_owned_public_browser_and_closes_on_failure(self):
        self.assertIsNotNone(importlib.util.find_spec('saved_card_transport'), 'Missing provider-specific saved-card transport')
        from saved_card_transport import detail_transport
        calls=[]
        class Transport:
            def __init__(self,**kwargs):calls.append(('open',kwargs))
            def get(self,url):calls.append(('get',url));return 'TESTONLY public detail'
            def close(self):calls.append(('close',))
        with TemporaryDirectory() as tmp:
            root=Path(tmp);manager=SimpleNamespace(store=SimpleNamespace(path=root),dgis_profile_dir=root/'2gis-public-profile')
            with patch('dgis_transport.PublicBrowserTransport',Transport):
                with self.assertRaisesRegex(ValueError,'TESTONLY stop'):
                    with detail_transport(manager,dict(id='a'*32,kind='dgis')) as fetch:
                        self.assertEqual(fetch('https://2gis.ru/moscow/firm/1'),'TESTONLY public detail')
                        raise ValueError('TESTONLY stop')
            self.assertEqual(calls[0][1],dict(profile_dir=manager.dgis_profile_dir,evidence_dir=root/'evidence'/('card-refresh-'+'a'*32),headless=False))
            self.assertEqual([c[0] for c in calls],['open','get','close'])

    def test_normal_exit_keeps_browser_lifecycle_on_the_calling_worker(self):
        import threading
        from saved_card_transport import detail_transport
        calls=[]
        class Transport:
            def __init__(self,**kwargs):calls.append(('open',threading.get_ident()))
            def get(self,url):calls.append(('get',threading.get_ident()));return 'TESTONLY'
            def close(self):calls.append(('close',threading.get_ident()))
        with TemporaryDirectory() as tmp:
            manager=SimpleNamespace(store=SimpleNamespace(path=Path(tmp)),dgis_profile_dir=Path(tmp)/'2gis-public-profile')
            with patch('dgis_transport.PublicBrowserTransport',Transport):
                with detail_transport(manager,dict(id='b'*32,kind='dgis')) as fetch:
                    self.assertEqual(fetch('https://2gis.ru/moscow/firm/1'),'TESTONLY')
        self.assertEqual([event for event,_ in calls],['open','get','close'])
        self.assertEqual({tid for _,tid in calls},{threading.get_ident()})

    def test_detail_envelope_rejects_blocks_partial_frames_and_foreign_documents(self):
        from saved_card_transport import detail_transport
        import maps_reader as m
        url='https://2gis.ru/moscow/firm/1'
        base=dict(html='<html>TESTONLY</html>',status=200,url=url,complete=True)
        invalid=[None,dict(base,html={}),dict(base,status=500),dict(base,complete=False),dict(base,url='https://2gis.ru/moscow/firm/2'),dict(base,url='https://foreign.example/')]
        with TemporaryDirectory() as tmp:
            manager=SimpleNamespace(store=SimpleNamespace(path=Path(tmp)),dgis_profile_dir=Path(tmp)/'2gis-public-profile')
            for response in invalid+[dict(base,status=403),dict(base,status=429)]:
                with self.subTest(response=response),patch('dgis_transport.PublicBrowserTransport') as browser:
                    browser.return_value.get.return_value=response
                    expected=m.p.Blocked if isinstance(response,dict) and response.get('status') in (403,429) else m.p.Unavailable
                    with self.assertRaises(expected):
                        with detail_transport(manager,dict(id='c'*32,kind='dgis')) as fetch:fetch(url)
                    browser.return_value.close.assert_called_once()

    def test_injected_fetch_never_constructs_a_browser(self):
        from saved_card_transport import detail_transport
        provided=lambda url:'TESTONLY injected'
        with patch('dgis_transport.PublicBrowserTransport') as browser:
            with detail_transport(None,dict(id='a'*32,kind='dgis'),fetch=provided) as fetch:
                self.assertIs(fetch,provided)
            browser.assert_not_called()

    def test_other_sources_keep_their_public_http_and_validate_operation(self):
        from saved_card_transport import detail_transport
        with patch('maps_reader.SafeHTTP') as http, patch('dgis_transport.PublicBrowserTransport') as browser:
            for kind in ('maps','google_maps'):
                with detail_transport(None,dict(id='a'*32,kind=kind)) as fetch:
                    self.assertEqual(fetch,http.return_value.get)
            for operation in (dict(id='../bad',kind='dgis'),dict(id='a'*32,kind='bad')):
                with self.assertRaises(ValueError):
                    with detail_transport(None,operation):pass
            browser.assert_not_called()

if __name__=='__main__':unittest.main()
