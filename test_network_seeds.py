"""TESTONLY vertical regressions: public business seeds are not qualified leads."""
import json
import threading
import unittest
import maps_reader as m
from test_maps_reader import row

BASE=dict(query='стоматологии',city='Москва',rating_max=4.2,branches_min=4)

def branch(oid,rating=5,**extra):
    return row(str(oid),chain={'id':'TESTONLY-network'}) | dict(fullAddress=f'Россия, Москва, Проверочная улица, {oid}',ratingData=dict(ratingValue=rating,reviewCount=30)) | extra

class NetworkSeedTests(unittest.TestCase):
    def run_pages(self,seed,branches,settings=None,known=None):
        calls=[]
        def fetch(url):
            calls.append(url)
            if not url.startswith('https://yandex.ru/'): return '<html>TESTONLY contacts</html>'
            return json.dumps(seed if len(calls)==1 else branches,ensure_ascii=False)
        result=m.Reader(fetch=fetch,sheets=lambda:set(known or [])).run(BASE|(settings or {}),lambda v:None,threading.Event())
        return result,calls

    def test_high_rated_seed_selects_actual_weak_sibling_with_own_identity(self):
        seed=branch(101,5,title='TESTONLY Network')
        weak=branch(204,4.1,title='TESTONLY Network weak',url='https://weak.testonly.example/',phones=[{'number':'+7 999 000-00-04'}])
        result,calls=self.run_pages([seed],[branch(202),branch(203),weak])
        self.assertEqual(len(result['results']),1)
        lead=result['results'][0]
        self.assertEqual((lead['key'],lead['rating'],lead['name'],lead['address']),('org:204',4.1,weak['title'],weak['fullAddress']))
        self.assertEqual(lead['site'],weak['url'])
        self.assertEqual(lead['phones'],['+79990000004'])
        self.assertTrue(lead['maps_url'].endswith('/204/'))
        self.assertEqual(lead['evidence'][0]['url'],calls[1])
        self.assertTrue(lead['evidence'][0]['checked_at'])
        self.assertEqual(lead['branches_min'],4)
        self.assertEqual(len(calls),3)

    def test_promoted_structured_business_seed_and_siblings_are_discoverable_only_in_network_mode(self):
        seed=branch(101,5,isAdvertisement=True)
        weak=branch(204,4.1,advert={'campaign':'TESTONLY'})
        rows=[branch(202,5,isPromoted=True),branch(203,5,isAd=True),weak]
        result,calls=self.run_pages([seed],rows)
        self.assertEqual(len(result['results']),1)
        lead=result['results'][0]
        self.assertEqual((lead['key'],lead['rating'],lead['promoted']),('org:204',4.1,True))
        self.assertTrue(all(v['promoted'] for v in lead['branch_evidence']))
        self.assertEqual(lead['evidence'][0]['url'],calls[1])
        self.assertEqual(m.parse_businesses(json.dumps([seed])),[])
        normal,_=self.run_pages([weak],rows,{'branches_min':1})
        self.assertEqual(normal['results'],[])

    def test_phone_filter_selects_later_weak_branch_not_first_uncontactable(self):
        seed=branch(101)
        result,calls=self.run_pages([seed],[branch(202,4.1,phones=[]),branch(203,4.1,phones=[]),branch(204,4.1)],{'phone_required':True})
        self.assertEqual([v['key'] for v in result['results']],['org:204'])

    def test_selected_branch_dedup_site_review_and_unknown_rating_filters(self):
        seed=branch(101,url='https://seed.testonly.example/')
        weak=branch(205,4.1,url='https://chosen.testonly.example/')
        variants=[branch(202,4.1,url='https://known.testonly.example/'),branch(203,4.1,ratingData={'ratingValue':4.1,'reviewCount':1}),branch(204,4.1,url='http://127.0.0.1/private'),branch(206,ratingData={}),weak]
        result,calls=self.run_pages([seed],variants,{'site_mode':'with','reviews_min':10},known=['site:known.testonly.example'])
        self.assertEqual([v['key'] for v in result['results']],['org:205'])
        self.assertEqual(result['results'][0]['site'],weak['url'])
        self.assertNotIn(seed['url'],calls)
        self.assertNotIn('http://127.0.0.1/private',calls)

    def test_banner_unmatched_inactive_foreign_and_duplicate_org_cannot_prove_network(self):
        seed=branch(101,5,isPromoted=True)
        banner={'id':'999','title':'TESTONLY advertisement','isAd':True,'text':'four Moscow branches 4.1'}
        noise=[banner,branch(202,4.1,chain={'id':'other'}),branch(203,4.1,status='closed'),branch(204,4.1,fullAddress='Россия, Химки, Проверочная, 1'),branch(101,4.1,fullAddress='Россия, Москва, Другая, 1')]
        result,calls=self.run_pages([seed],noise)
        self.assertEqual(result['results'],[])
        self.assertEqual(result['summary']['rejection_counts'],{'branches_below_min':1})
        self.assertEqual(len(calls),2)

    def test_no_actual_weak_branch_is_explained_and_chain_fetch_cached(self):
        seeds=[branch(101),branch(102)]
        result,calls=self.run_pages(seeds,[branch(202),branch(203)])
        self.assertEqual(result['results'],[])
        self.assertEqual(result['summary']['rejection_counts'],{'no_matching_branch':2})
        self.assertEqual(len(calls),2)
        self.assertEqual(sum(result['summary']['rejection_counts'].values()),result['progress']['rejected'])

    def test_minimum_one_mode_keeps_every_previous_point_filter(self):
        points=[branch(101,4.1,url='https://one.testonly.example/'),branch(102,4.1),branch(103,4.1,ratingData={'ratingValue':4.1,'reviewCount':1}),branch(105,4.1,fullAddress='Россия, Химки, Проверочная, 5'),branch(106,4.1,phones=[])]
        result,calls=self.run_pages(points,points,{'branches_min':1,'site_mode':'without','reviews_min':10,'phone_required':True})
        self.assertEqual([c['key'] for c in result['results']],['org:102'])
        self.assertEqual(result['summary']['rejection_counts'],{'site_excluded':1,'reviews_below_min':1,'other_city':1,'phone_required':1})
        self.assertEqual(result['results'][0]['rating'],4.1)
        self.assertEqual(len(calls),1)



