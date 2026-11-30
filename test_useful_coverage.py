"""Offline targeted modern coverage regressions; no live transport."""
import json
import threading
import unittest
from urllib.parse import quote
import maps_reader as m


def business(oid='101', **changes):
    return dict(id=oid,title='TESTONLY Flowers',fullAddress='Россия, Москва, Тестовая, 1',ratingData=dict(ratingValue=3.8,reviewCount=20),status='open',categories=[dict(name='Цветы')],phones=[dict(number='+7 999 123-45-67')],url='https://testonly.example/') | changes


class UsefulCoverageTests(unittest.TestCase):
    def run_case(self, fetch, **settings):
        return m.Reader(fetch=fetch,sheets=lambda:set()).run(dict(query='цветы',city='Москва',ranges_mode=True,until_target=True,rating_max=4.1,limit=1)|settings,lambda x:None,threading.Event())

    def test_all_niche_roots_precede_site_qualification(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            return json.dumps([business()]) if 'yandex.ru' in url else '<html>TESTONLY</html>'
        result=self.run_case(fetch,queries=['цветы','мебель'])
        self.assertEqual(len(result['results']),1)
        self.assertIn(quote('мебель Москва',safe=''),calls[1])
        self.assertEqual(calls[2],'https://testonly.example/')

    def test_promoted_real_business_obeys_rating_and_identity_filters(self):
        rows=[business(isAdvertisement=True),business('102',isAdvertisement=True,ratingData=dict(ratingValue=5,reviewCount=20)),business('103',isAdvertisement=True,fullAddress='Россия, Химки, Тестовая, 1'),business('104',isAdvertisement=True,status='closed'),business('105',type='advertisement',isAdvertisement=True),dict(id='106',type='banner',title='TESTONLY Banner',isAdvertisement=True)]
        result=self.run_case(lambda u:json.dumps(rows) if 'yandex.ru' in u else '<html>TESTONLY</html>',limit=10,discovery_passes=1)
        self.assertEqual([r['key'] for r in result['results']],['org:101'])
        self.assertIs(result['results'][0]['promoted'],True)

    def contact_case(self, ssr=False, homepage_wa=False, **settings):
        calls=[]
        def fetch(url):
            calls.append(url)
            if 'yandex.ru' in url:
                return json.dumps([business(urls=['https://wa.me/79991234567'] if ssr else [])])
            wa='<a href="https://wa.me/79991234567">WA</a>'
            return '<html>TESTONLY <a href="/contacts">Contacts</a>'+ (wa if homepage_wa or url.endswith('/contacts') else '')+'</html>'
        result=self.run_case(fetch,whatsapp_required=True,**settings)
        return result,calls

    def test_ssr_required_contacts_skip_optional_site(self):
        result,calls=self.contact_case(ssr=True)
        self.assertEqual(len(result['results']),1)
        self.assertEqual(len(calls),1)

    def test_homepage_wa_does_not_trigger_optional_email_crawl(self):
        result,calls=self.contact_case(homepage_wa=True)
        self.assertEqual(len(result['results']),1)
        self.assertEqual(len(calls),2)

    def test_missing_wa_uses_actual_contact_anchor(self):
        result,calls=self.contact_case()
        self.assertEqual(len(result['results']),1)
        self.assertEqual(calls[-1],'https://testonly.example/contacts')

    def test_observed_pagination_breadth_precedes_streets(self):
        calls=[]
        roots=['https://yandex.ru/maps/213/moscow/search/'+quote(n+' Москва',safe='')+'/' for n in ['цветы','мебель']]
        def fetch(url):
            calls.append(url)
            if url in roots:
                return json.dumps([business(str(101+roots.index(url)),ratingData=dict(ratingValue=5,reviewCount=20))])+'<a href="'+url+'?page=2">2</a>'
            return '{"total":0}'
        self.run_case(fetch,queries=['цветы','мебель'],limit=10)
        self.assertEqual(calls[2:4],[u+'?page=2' for u in roots])

    def test_roots_precede_detail_verification(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            return json.dumps([business(ratingData=dict(ratingValue=0,reviewCount=0))])
        self.run_case(fetch,queries=['цветы','мебель'])
        self.assertIn(quote('мебель Москва',safe=''),calls[1])
        self.assertIn('/org/',calls[2])

    def test_prefetch_respects_cancel_and_true_block(self):
        for stop in ('cancel','block'):
            with self.subTest(stop=stop):
                calls=[]; event=threading.Event()
                def fetch(url):
                    calls.append(url)
                    if stop=='cancel': event.set()
                    else: raise m.p.Blocked('TESTONLY blocked')
                    return json.dumps([business()])
                result=m.Reader(fetch=fetch,sheets=lambda:set()).run(dict(queries=['цветы','мебель'],city='Москва',ranges_mode=True,until_target=True),lambda x:None,event)
                self.assertEqual(len(calls),1)
                self.assertEqual(result['results'],[])
                self.assertEqual(result['status'],'cancelled' if stop=='cancel' else 'failed')

    def test_prefetch_uses_shared_deadline_without_site_after_expiry(self):
        calls=[]; clock=[0]
        def fetch(url):
            calls.append(url); clock[0]+=6
            return json.dumps([business()])
        result=m.Reader(fetch=fetch,sheets=lambda:set(),clock=lambda:clock[0]).run(dict(queries=['цветы','мебель'],city='Москва',ranges_mode=True,until_target=True,budget_seconds=10),lambda x:None,threading.Event())
        self.assertEqual(len(calls),2)
        self.assertEqual(result['summary']['reason'],'deadline')
        self.assertTrue(all('yandex.ru' in u for u in calls))

    def test_observed_extensions_keep_cap_and_origin(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            page=len(calls)+1
            base=url.split('?')[0]
            return json.dumps([business(str(100+len(calls)),ratingData=dict(ratingValue=5,reviewCount=20))])+'<a href="'+base+'?page='+str(page)+'">'+str(page)+'</a>'
        result=self.run_case(fetch,queries=['цветы','мебель'],limit=10)
        self.assertEqual(len(calls),60)
        self.assertEqual(result['summary']['reason'],'discovery_cap')
        reports=result['summary']['discovery']
        for report in reports[2:]:
            self.assertEqual(report['seed']['strategy'],'observed_pagination')
            self.assertEqual(report['url'].split('?')[0],report['seed']['source_url'].split('?')[0])
            self.assertIn(quote(report['query_niche']+' Москва',safe=''),report['url'])

if __name__=='__main__': unittest.main()
