"""TESTONLY: a weak branch score is not the mean rating of the chain sample."""
import unittest,statistics
import test_network_seeds as seeds
class RatingMeanTests(unittest.TestCase):
    def test_reader_exposes_real_branch_mean_separately_from_weak_rating(self):
        ratings=[4.1,4.8,4.6,5.0]
        result,_=seeds.NetworkSeedTests().run_pages([seeds.branch(101,ratings[0])],[seeds.branch(202,ratings[1]),seeds.branch(203,ratings[2]),seeds.branch(204,ratings[3])])
        lead=result['results'][0]
        self.assertIn('rating_mean',lead)
        self.assertAlmostEqual(lead['rating_mean'],round(statistics.mean(ratings),2))
        self.assertEqual(lead['rating_mean_count'],len(ratings))
        self.assertEqual(lead['rating'],ratings[0])
        self.assertEqual(lead['rating_mean_scope'],'observed_city_branches')
        self.assertFalse(lead['branches_exact'])
    def test_conflicting_duplicate_address_is_not_arbitrarily_averaged(self):
        from network_counts import count_evidence
        base={'chain_id':'TESTONLY','address':'Россия, Москва, Тестовая улица, 1','status':'open','source_url':'https://example.org/fixture','checked_at':'2026-10-20T21:00:00Z'}
        result=count_evidence([base|{'rating':5.0},base|{'rating':2.0}],'Москва','TESTONLY')
        self.assertEqual(result['observed_city_rated_count'],0)
        self.assertIsNone(result['observed_city_rating_mean'])
        self.assertEqual(result['rating_conflicting_address_count'],1)
if __name__=='__main__':unittest.main()
