"""TESTONLY: partial public SSR is a lower bound, not network size."""
import unittest
import test_network_seeds as seeds
branch = seeds.branch

class CountContractTests(unittest.TestCase):
    def test_partial_reader_result_has_explicit_unknown_exact_not_small_network(self):
        result,_=seeds.NetworkSeedTests().run_pages([branch(101,4.1)],[branch(202),branch(203),branch(204)])
        lead=result['results'][0]
        self.assertFalse(lead['branches_exact'])
        self.assertIn('network_count_evidence',lead, 'Legacy minimum alone can be rendered as exact small network')
        evidence=lead['network_count_evidence']
        self.assertEqual(evidence['observed_city_minimum'],4)
        self.assertIsNone(evidence['exact_city_count'])
        self.assertIsNone(evidence['total_network_count'])
        self.assertEqual(evidence['city'],'Москва')
        self.assertEqual(evidence['completeness'],'partial')
        self.assertTrue(evidence['limitations'])
        self.assertTrue(evidence['sources'])
        self.assertIn('≥4',lead['branches_display'])

class EvidenceBoundaryTests(unittest.TestCase):
    def test_only_active_sourced_unique_city_addresses_of_same_chain_count(self):
        from network_counts import count_evidence
        base=dict(chain_id='7',address='Россия, Москва, Тестовая, 1',status='open',source_url='https://example.org/source',checked_at='2026-10-20T21:00:00+00:00')
        noise=[base,base|{'address':'Россия, МОСКВА, Тестовая, 1'},base|{'status':'closed','address':'Россия, Москва, Тестовая, 2'},base|{'chain_id':'8'},base|{'address':'Россия, Московская область, Химки, 1'},base|{'checked_at':None}]
        e=count_evidence(noise,'Москва','7')
        self.assertEqual(e['observed_city_minimum'],1)
        self.assertIsNone(e['exact_city_count'])
        self.assertIsNone(e['total_network_count'])
        self.assertEqual(len(e['sources']),1)

    def test_partial_is_not_exact_even_when_result_is_empty(self):
        from network_counts import count_evidence
        e=count_evidence([], 'Москва','7')
        self.assertEqual(e['observed_city_minimum'],0)
        self.assertIsNone(e['exact_city_count'])
        self.assertEqual(e['completeness'],'partial')

if __name__=='__main__': unittest.main()
