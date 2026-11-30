"""Offline network inventory contracts; TESTONLY observations, no HTTP/DB."""
import unittest
from network_counts import count_evidence


def branch(oid='1', address='Россия, Москва, Тестовая, 1', rating=4.0, reviews=10, **extra):
    return dict(org_id=oid, chain_id='7', address=address, rating=rating, reviews=reviews,
                status='open', source_url='https://yandex.ru/maps/213/moscow/search/test/',
                checked_at='2026-10-23T09:00:00+00:00', maps_url='https://yandex.ru/maps/org/'+oid+'/') | extra


class InventoryTests(unittest.TestCase):
    def test_merge_all_weak_preserve_original_identity_and_source_metrics(self):
        from network_inventory import apply_inventory
        record=dict(key='org:1', city='Москва',chain_id='7',rating=4.0,reviews=10,
                    address=branch()['address'], branch_evidence=[branch()])
        later=branch('2','Россия, Москва, Другая, 2',3.1,30)
        apply_inventory(record,[later],settings=dict(rating_enabled=True,rating_min=0,rating_max=4.1))
        self.assertEqual(record['key'],'org:1')
        self.assertEqual(record['rating'],4.0)
        self.assertEqual([v['org_id'] for v in record['problem_points']],['2','1'])
        self.assertEqual(record['weakest_branch']['reviews'],30)
        self.assertTrue(all(v['source_url'] and v['checked_at'] for v in record['branch_evidence']))

class BoundaryTests(unittest.TestCase):
    def test_dedup_noise_and_unverified_metrics(self):
        from network_inventory import apply_inventory
        r=dict(city='Москва',chain_id='7')
        data=[branch(),branch('2'),branch('1','Россия, Москва, Перенос, 2'),
              branch('3','Россия, Москва, Третья, 3',0,0),
              branch('4','Россия, Химки, Четвертая, 4'),branch('5',chain_id='8'),
              branch('6',status='closed'),branch('7',checked_at=None)]
        apply_inventory(r,data)
        self.assertEqual(r['branches_min'],2)
        self.assertEqual(len(r['problem_points']),1)
        self.assertIsNone(r['network_count_evidence']['exact_city_count'])

    def test_exact_requires_authoritative_consistent_city_chain_proof(self):
        proof=dict(kind='authoritative_city_chain_inventory',authoritative=True,
                   complete=True,scope='city',city='Москва',chain_id='7',total=1,
                   org_ids=['1'],source_url=branch()['source_url'],checked_at=branch()['checked_at'])
        self.assertEqual(count_evidence([branch()],'Москва','7',proof)['exact_city_count'],1)
        for changes in ({'city':'Химки'},{'chain_id':'8'},{'total':2},{'complete':False},
                        {'authoritative':False},{'org_ids':['2']},{'scope':'network'},
                        {'kind':'search_total'},{'source_url':None}):
            self.assertIsNone(count_evidence([branch()],'Москва','7',proof|changes)['exact_city_count'])

class SocialNormalizationTests(unittest.TestCase):
    def test_only_whatsapp_text_spaces_normalize_and_original_is_kept(self):
        import maps_reader as m
        self.assertEqual(m.social_link('https://wa.me/79990000000?text=Hello world'),
                         'https://wa.me/79990000000?text=Hello%20world')
        for value in ('https://wa.me/7999 000?text=ok', 'http://localhost/?text=Hi there',
                      'https://wa.me/7999?other=Hi there', 'https://wa.me/7999?text=Hi\nthere',
                      'javascript:alert(1)', 'https://wa.me@127.0.0.1/?text=Hi there'):
            self.assertIsNone(m.social_link(value),value)

class PaginationTests(unittest.TestCase):
    def test_later_pages_merged_even_existing_branch_evidence_and_no_contacts(self):
        import test_two_phase_collection as f
        from urllib.parse import unquote
        a=f.business(101,title='TESTONLY Chain',chain={'id':'777'},url=None,
                     ratingData={'ratingValue':4.0,'reviewCount':10})
        b=f.business(102,title='TESTONLY Chain',chain={'id':'777'},url=None,
                     fullAddress='Россия, Москва, Поздняя, 2',ratingData={'ratingValue':3.1,'reviewCount':40})
        calls=[]
        def fetch(url):
            calls.append(url)
            self.assertIn('yandex.ru',url)
            if '?page=2' in url: return f.listing([b])
            return f.listing([a],2)
        result=f.TwoPhaseTests().run_case(fetch,dict(limit=1,branches_min=1,rating_max=4.1))
        r=result['results'][0]
        self.assertEqual(r['key'],'org:101')
        self.assertEqual([v['org_id'] for v in r['problem_points']],['102','101'])
        self.assertEqual(r['branches_min'],2)
        self.assertEqual(sum('?page=2' in u for u in calls),2) # niche and chain are distinct sources
        self.assertIsNone(r['network_count_evidence']['exact_city_count'])

if __name__=='__main__':unittest.main()
