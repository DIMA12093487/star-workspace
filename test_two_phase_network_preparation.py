"""TESTONLY optional network facts belong to preparation, not contact filtering."""
import unittest
import test_two_phase_collection as fixtures
business=fixtures.business
listing=fixtures.listing

class OptionalNetwork(unittest.TestCase):
    run_case=fixtures.TwoPhaseTests.run_case
    def test_branch_filter_off_still_prepares_observed_network_minimum(self):
        calls=[]; updates=[]
        weak=business(101,chain={'id':'777'},ratingData={'ratingValue':3.8,'reviewCount':5})
        sibling=business(102,chain={'id':'777'},fullAddress='Россия, Москва, TESTONLY другая улица, 2',ratingData={'ratingValue':3.5,'reviewCount':10})
        def fetch(url):
            calls.append(url)
            if 'yandex.ru' not in url:return '<p>TESTONLY</p>'
            if len(calls)==1:return listing([weak])
            self.assertTrue(any(u['results'] for u in updates),'network preparation before shortlist publication')
            return listing([weak,sibling])
        result=self.run_case(fetch,{'limit':1,'branches_enabled':False,'rating_max':4},emit=updates.append)
        row=result['results'][0]
        self.assertEqual(row.get('branches_min'),2)
        self.assertIs(row.get('branches_exact'),False)
        self.assertEqual(len(row.get('branch_evidence',[])),2)
        self.assertEqual(row['key'],'org:101')
        self.assertEqual(result['summary']['rejection_counts'],{})
        self.assertTrue(all('yandex.ru' in u for u in calls[:2]))

if __name__=='__main__':unittest.main()
