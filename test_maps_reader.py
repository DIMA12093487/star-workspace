"""TESTONLY fixtures; never production runtime."""
import unittest
import maps_reader as m

class SettingsTests(unittest.TestCase):
    def test_explicit_defaults_and_strict_settings(self):
        self.assertEqual(m.validate_settings({'query':' цветы ','city':'Москва'})['query'],'цветы')
        for bad in ({}, {'query':None,'city':'Москва'}, {'query':'x','city':'http://127.0.0.1'}, {'query':'x','city':'Москва','limit':True}, {'query':'x','city':'Москва','hide_networks':'false'}, {'query':'x','city':'Москва','rating_min':float('nan')}, {'query':'x','city':'Москва','tg':True}):
            with self.subTest(bad=bad), self.assertRaises(ValueError): m.validate_settings(bad)

import json
import threading

def row(oid='101',**extra):
    return dict(id=oid,title='TESTONLY Цветы',fullAddress='Россия, Москва, Тестовая, 1',ratingData={'ratingValue':4.9,'reviewCount':20},status='open',categories=[{'name':'Цветы'}],phones=[{'number':'+7 999 123-45-67'}],**extra)

class ReaderTests(unittest.TestCase):
    def run_reader(self,rows,**kw):
        calls=[]
        def fetch(url): calls.append(url); return json.dumps(rows,ensure_ascii=False)
        r=m.Reader(fetch=fetch,sheets=lambda:set(),**kw)
        result=r.run(m.validate_settings({'query':'цветы','city':'Москва','limit':3}),lambda x:None,threading.Event())
        return result,calls
    def test_local_shortlist_and_owner_known_brands_are_not_new(self):
        rows=[row(),row('102')|{'title':'Cofix'},row('103')|{'title':'Слепая Курица'},row('104')|{'title':'TESTONLY New'}]
        result,calls=self.run_reader(rows,local_known=lambda:{'org:101'})
        self.assertEqual([r['key'] for r in result['results']],['org:104'])
        self.assertEqual(result['progress']['rejected'],3)

    def test_public_provenance_ad_geo_filters(self):
        result,calls=self.run_reader([row(),row('102',isAdvertisement=True),row('103')|{'fullAddress':'Москва область, Химки, 1'}])
        self.assertEqual(len(result['results']),1)
        c=result['results'][0]
        self.assertEqual(c['key'],'org:101'); self.assertEqual(c['rating'],4.9)
        self.assertEqual(c['telegram'],[]); self.assertTrue(c['maps_url'].startswith('https://yandex.ru/maps/org/'))
        self.assertTrue(c['evidence']); self.assertEqual(result['status'],'partial')
        self.assertEqual(len(calls),1)
    def test_sheets_fail_closed_before_discovery(self):
        calls=[]
        def fail(): raise m.p.Unavailable('TESTONLY Sheets blocked')
        r=m.Reader(fetch=lambda u:calls.append(u),sheets=fail)
        result=r.run(m.validate_settings({'query':'цветы','city':'Москва'}),lambda x:None,threading.Event())
        self.assertEqual(result['status'],'failed'); self.assertEqual(calls,[])
    def test_cancel_before_external_operation(self):
        event=threading.Event(); event.set()
        r=m.Reader(fetch=lambda u:self.fail('network after cancel'),sheets=lambda:self.fail('sheets after cancel'))
        result=r.run(m.validate_settings({'query':'цветы','city':'Москва'}),lambda x:None,event)
        self.assertEqual(result['status'],'cancelled')
    def test_deadline_after_sheets(self):
        clock=[0]
        def sheets(): clock[0]=12; return set()
        r=m.Reader(fetch=lambda u:self.fail('network after deadline'),sheets=sheets,clock=lambda:clock[0])
        result=r.run(m.validate_settings({'query':'цветы','city':'Москва','budget_seconds':10}),lambda x:None,threading.Event())
        self.assertEqual(result['summary']['reason'],'deadline')
    def test_documented_filters_and_known_dedup(self):
        rows=[row(),row('102',chain={'id':'chain-test'})|{'title':'TESTONLY Network'},row('103')|{'ratingData':{}},row('104')|{'phones':[]},row('105',url='https://testonly.example/')|{'title':'TESTONLY Website'}]
        cases=[({'rating_min':4.9},['101','102','104','105']),({'reviews_min':1},['101','102','104','105']),({'hide_networks':True},['101','103','104','105']),({'phone_required':True},['101','102','103','105']),({'site_mode':'without'},['101','102','103','104']),({'site_mode':'with'},['105'])]
        for changes,ids in cases:
            with self.subTest(changes=changes):
                def fetch(url):
                    if url.startswith('https://yandex.ru/'): return json.dumps(rows)
                    return '<html>TESTONLY contacts</html>'
                r=m.Reader(fetch=fetch,sheets=lambda:set())
                result=r.run(m.validate_settings({'query':'цветы','city':'Москва','limit':100}|changes),lambda x:None,threading.Event())
                self.assertEqual([x['key'] for x in result['results']],['org:'+x for x in ids])
        r=m.Reader(fetch=lambda u:json.dumps(rows[:1]),sheets=lambda:{'org:101'})
        self.assertEqual(r.run(m.validate_settings({'query':'цветы','city':'Москва'}),lambda x:None,threading.Event())['results'],[])
    def test_only_explicit_public_contact_links_are_used(self):
        def fetch(url):
            if url.startswith('https://yandex.ru/'): return json.dumps([row(url='https://testonly.example/')])
            return '<html>TESTONLY <a href="mailto:business@testonly.example">почта</a><a href="https://t.me/testonlybusiness">TG</a><a href="https://wa.me/79990000001">WA</a><a href="https://vk.com/testonlybusiness">VK</a></html>'
        result=m.Reader(fetch=fetch,sheets=lambda:set()).run(m.validate_settings({'query':'цветы','city':'Москва'}),lambda x:None,threading.Event())
        c=result['results'][0]
        self.assertEqual(c['emails'],['business@testonly.example']); self.assertEqual(c['telegram'],['https://t.me/testonlybusiness']); self.assertEqual(c['whatsapp'],['https://wa.me/79990000001']); self.assertTrue(any(e['kind']=='public_contacts' for e in c['evidence']))
    def test_captcha_is_not_an_empty_success(self):
        result=m.Reader(fetch=lambda u:'<div class="smartcaptcha">TESTONLY</div>',sheets=lambda:set()).run(m.validate_settings({'query':'цветы','city':'Москва'}),lambda x:None,threading.Event())
        self.assertEqual(result['status'],'failed'); self.assertEqual(result['progress']['fetched'],1); self.assertTrue(result['errors'])
    def test_cancel_during_failed_fetch_wins_at_boundary(self):
        event=threading.Event()
        def fetch(url): event.set(); raise m.p.Unavailable('TESTONLY failed request')
        r=m.Reader(fetch=fetch,sheets=lambda:set())
        result=r.run(m.validate_settings({'query':'цветы','city':'Москва'}),lambda x:None,event)
        self.assertEqual(result['status'],'cancelled')
    def test_without_site_does_not_mislabel_unsafe_website_as_absent(self):
        r=m.Reader(fetch=lambda u:json.dumps([row(url='http://127.0.0.1/private')]),sheets=lambda:set())
        result=r.run(m.validate_settings({'query':'цветы','city':'Москва','site_mode':'without'}),lambda x:None,threading.Event())
        self.assertEqual(result['results'],[])
    def test_private_and_unsafe_links_rejected(self):
        for u in ('http://127.0.0.1/a','http://169.254.169.254/','javascript:alert(1)','https://user:pass@yandex.ru/','http://2130706433/a','http://127.1/','http://0x7f000001/'):
            self.assertIsNone(m.safe_link(u))

from unittest.mock import patch
import subprocess
import tempfile
from types import SimpleNamespace

class TransportTests(unittest.TestCase):
    def test_dns_boundary_timeout_is_finite(self):
        with patch.object(m.subprocess,'run',side_effect=subprocess.TimeoutExpired('TESTONLY resolver',5)) as run:
            with self.assertRaises(m.p.Unavailable): m.resolve_public('yandex.ru',443)
            self.assertLessEqual(run.call_args.kwargs['timeout'],5)
    def test_redirect_private_destination_is_not_requested(self):
        response=SimpleNamespace(returncode=0,stdout=b'HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1/private\r\n\r\n')
        with patch.object(m,'resolve_public',return_value=['77.88.55.55']),patch.object(m.subprocess,'run',return_value=response) as run:
            with self.assertRaises(m.p.Unavailable): m.SafeHTTP().get('https://yandex.ru/maps/')
            self.assertEqual(run.call_count,1)
            self.assertIn('--resolve',run.call_args.args[0]); self.assertNotIn('-L',run.call_args.args[0])

if __name__=='__main__': unittest.main()
