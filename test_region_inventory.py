import copy
import unittest

def lead(chain='8471380102'):
    url='https://yandex.ru/maps/org/belfan/134649636727/'
    return dict(key='org:134649636727',maps_url=url,city='Москва',chain_id=chain,address='Москва, Ленинградское шоссе, 1',rating=4.0999999,reviews=119,evidence=[dict(kind='org_identity_from_ssr',url=url,checked_at='2026-10-20'),dict(kind='public_maps_ssr',url='https://yandex.ru/maps/search/belfan/',checked_at='2026-10-20')])

def branch(i,address):
    return dict(org_id=str(i),chain_id='8471380102',address=address,rating=4.8,reviews=20,status='open',source_url='https://yandex.ru/maps/search/belfan/',checked_at='2026-10-20')

class InventoryTests(unittest.TestCase):
    def test_selected_is_merged_once_with_original_metrics_and_timestamp(self):
        from network_inventory import apply_inventory, lead_branch
        r=lead(); before=copy.deepcopy(r)
        rows=[branch(i,'Москва, Тестовая, '+str(i)) for i in range(5)]
        rows += [branch(8,'Московская область, Химки, 2'),branch(9,'Тверь, 1')]
        apply_inventory(r,rows,settings=dict(include_moscow_region=True,rating_max=4.1))
        apply_inventory(r,rows,settings=dict(include_moscow_region=True,rating_max=4.1))
        self.assertEqual(r['branches_min'],7)
        self.assertEqual(len(r['problem_points']),1)
        self.assertEqual(r['problem_points'][0]['org_id'],'134649636727')
        self.assertEqual(lead_branch(r)['checked_at'],'2026-10-20')
        self.assertEqual(r['branch_scope'],'moscow_region')
        for k,v in before.items(): self.assertEqual(r[k],v)
    def test_identity_conflicts_and_missing_proof_fail_closed(self):
        from network_inventory import lead_branch
        r=lead(); self.assertIsNotNone(lead_branch(r))
        for change in [dict(key='org:broken'),dict(org_id='999'),dict(maps_url='https://yandex.ru/maps/org/x/999/'),dict(evidence=[]),dict(rating=0),dict(reviews=True)]:
            self.assertIsNone(lead_branch(r|change))
    def test_standalone_existence_not_company_total(self):
        from network_inventory import apply_inventory
        r=lead(None); apply_inventory(r,[],settings=dict(include_moscow_region=True))
        self.assertEqual(r['branches_min'],1)
        self.assertIsNone(r['network_count_evidence']['total_network_count'])
        self.assertFalse(r['branches_exact'])
    def test_scope_bound_exact_proof(self):
        from network_counts import count_evidence
        rows=[branch(1,'Москва, Тестовая, 1')]
        proof=dict(kind='authoritative_city_chain_inventory',authoritative=True,complete=True,scope='city',city='Москва',chain_id='8471380102',total=1,org_ids=['1'],source_url='x',checked_at='2026-10-20')
        self.assertEqual(count_evidence(rows,'Москва','8471380102',proof)['exact_city_count'],1)
        e=count_evidence(rows,'Москва','8471380102',proof,True)
        self.assertIsNone(e['exact_city_count'])
        self.assertEqual(e['scope'],'moscow_region')
    def test_org_and_address_dedup(self):
        from network_inventory import apply_inventory
        r=lead(); rows=[branch(1,'Москва, Тестовая, 1'),branch(1,'Москва, Тестовая, 2'),branch(2,'Москва, Тестовая, 2')]
        apply_inventory(r,rows)
        self.assertEqual(r['branches_min'],2)
