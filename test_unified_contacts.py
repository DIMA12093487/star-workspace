"""TESTONLY offline unified public contact requirements."""
import json
import threading
import unittest
import maps_reader as m
from test_maps_reader import row

BASE=dict(query='цветы',city='Москва',limit=1,budget_seconds=10)
HOME='https://testonly.example/'

class UnifiedContactsTests(unittest.TestCase):
    def test_network_selects_contacts_and_ranges_on_same_real_branch(self):
        data=[row(str(100+i),chain={'id':'TESTONLY-chain'},url=f'https://branch{i}.example/')|dict(title='TESTONLY Network',fullAddress=f'Россия, Москва, Тестовая, {i}',ratingData={'ratingValue':3 if i<2 else 5,'reviewCount':10}) for i in range(3)]
        calls=[]
        def fetch(url):
            calls.append(url)
            if 'yandex.ru' in url:return json.dumps(data)
            return '<p>Email: office@testonly.example</p>' if url=='https://branch1.example/' else '<p>TESTONLY no contacts</p>'
        result=m.Reader(fetch=fetch,sheets=lambda:set()).run(BASE|dict(branches_min=3,rating_max=4,email_required=True,ranges_mode=True),lambda _:None,threading.Event())
        self.assertEqual([x['key'] for x in result['results']],['org:101'])
        self.assertEqual(result['results'][0]['site'],'https://branch1.example/')
        self.assertNotIn('https://branch2.example/',calls)

    def test_ranges_mode_strict_and_unrated_never_bypasses_reviews_or_contacts(self):
        self.assertIs(m.validate_settings(BASE)['ranges_mode'],False)
        for value in (1,'true',None):
            with self.assertRaises(ValueError):m.validate_settings(BASE|{'ranges_mode':value})
        data=[row()|{'ratingData':{'reviewCount':50}}]
        for changes,reason in (({'reviews_max_enabled':True,'reviews_max':20},'reviews_above_max'),({'reviews_min':51},'reviews_below_min'),({'reviews_enabled':False,'email_required':True},'email_required')):
            result,_=self.run_case(dict(ranges_mode=True,include_unrated=True)|changes,rows=data)
            self.assertEqual(result['results'],[])
            self.assertIn(reason,result['summary']['rejection_counts'])

    def test_ranges_inclusive_disabled_and_unknown_reviews(self):
        data=[row()|{'ratingData':{'ratingValue':4,'reviewCount':20}}]
        result,_=self.run_case(dict(ranges_mode=True,rating_min=4,rating_max=4,reviews_min=20,reviews_max_enabled=True,reviews_max=20),rows=data)
        self.assertEqual(len(result['results']),1)
        result,_=self.run_case(dict(ranges_mode=True,rating_enabled=False,rating_min=5,rating_max=0,reviews_enabled=False,reviews_min=50,reviews_max_enabled=True,reviews_max=0),rows=data)
        self.assertEqual(len(result['results']),1)
        result,_=self.run_case(dict(ranges_mode=True),rows=[row()|{'ratingData':{'ratingValue':4}}])
        self.assertEqual(result['results'],[])
    def run_case(self, settings, html='', rows=None):
        calls=[]
        def fetch(url):
            calls.append(url)
            if 'yandex.ru/maps/' in url: return json.dumps(rows or [row(url=HOME)])
            return html if url==HOME else '<a href=https://t.me/testonly>Telegram</a><a href=https://wa.me/79990000001>WA</a><a href=https://vk.com/testonly>VK</a><p>Email: office@testonly.example</p>'
        result=m.Reader(fetch=fetch,sheets=lambda:set()).run(BASE|settings,lambda _:None,threading.Event())
        return result,calls

    def test_new_flags_strict_boolean_defaults(self):
        for key in ('telegram_required','whatsapp_required','email_required','until_target'):
            self.assertIs(m.validate_settings(BASE)[key],False)
            for value in (1,'true',None,[]):
                with self.subTest(key=key,value=value),self.assertRaises(ValueError):m.validate_settings(BASE|{key:value})

    def test_requirements_reject_only_after_public_enrichment(self):
        for key in ('telegram_required','whatsapp_required','email_required','phone_required'):
            with self.subTest(key=key):
                result,calls=self.run_case({key:True},rows=[row(url=HOME)|{'phones':[]}])
                self.assertEqual(result['results'],[])
                self.assertEqual(result['summary']['rejection_counts'],{key:1})
                self.assertIn(HOME,calls)

    def test_contact_page_merges_all_public_links_without_script_guess(self):
        result,calls=self.run_case(dict(telegram_required=True,whatsapp_required=True,email_required=True),'<a href=/contact>Contacts</a>')
        self.assertEqual(len(result['results']),1)
        self.assertEqual(calls[1:],[HOME,HOME+'contact'])
        self.assertEqual(result['results'][0]['whatsapp'],['https://wa.me/79990000001'])
        self.assertEqual(result['results'][0]['vk'],['https://vk.com/testonly'])
        result,_=self.run_case({'whatsapp_required':True},'<script>let x=\'<a href="https://wa.me/79990000001">WA</a>\';</script>')
        self.assertEqual(result['results'],[])

if __name__=='__main__':unittest.main()
