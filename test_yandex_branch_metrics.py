"""Offline fixtures for the missing sibling metrics seen in a saved network."""
import json
import unittest
from copy import deepcopy
import maps_reader as m
from selected_card_refresh import refresh


def html(oid, rating=3.4, reviews=31, chain='6003312'):
    return '<script>'+json.dumps(dict(type='business',id=oid,title='Аптека 36,6',fullAddress='Москва, улица Покрышкина, 4',status='open',chain=dict(id=chain),ratingData=dict(ratingValue=rating,reviewCount=reviews,ratingCount=63)))+'</script>'


def row():
    return dict(key='org:224420750051',source='maps',city='Москва',chain_id='6003312',maps_url='https://yandex.ru/maps/org/224420750051/',rating=1.6,reviews=42,branches_min=103,branch_evidence=[dict(org_id='166604595119',chain_id='6003312',address='Москва, улица Покрышкина, 4',maps_url='https://yandex.ru/maps/org/166604595119/',rating=0,reviews=0,promoted=True)])


class BranchMetricTests(unittest.TestCase):
    def test_saved_refresh_reads_sibling_detail_not_search_zero(self):
        value=row(); calls=[]
        def fetch(url):
            calls.append(url)
            return html('166604595119') if '166604595119' in url else html('224420750051',1.6,42)
        refresh(value,'maps',fetch)
        self.assertEqual(value['branch_evidence'][0]['rating'],3.4)
        self.assertEqual(value['branch_evidence'][0]['reviews'],31)
        self.assertEqual(value['branches_min'],103)
        self.assertEqual(len(calls),2)


    def test_preserves_known_siblings_and_manual_locks(self):
        from yandex_branch_metrics import refresh_missing_branch_metrics as run
        value=row(); value['branch_evidence'][0].update(rating=4.2,reviews=12)
        original=deepcopy(value)
        self.assertEqual(run(value,lambda url:self.fail('known point was fetched')),0)
        self.assertEqual(value,original)
        from unittest.mock import patch
        value=row(); original=deepcopy(value)
        with patch('social_contact_overlay._field_locked',side_effect=lambda row,key:key=='rating'):
            self.assertEqual(run(value,lambda url:self.fail('manual lock was fetched')),0)
        self.assertEqual(value,original)

    def test_wrong_org_and_foreign_chain_cannot_replace_zeros(self):
        from yandex_branch_metrics import refresh_missing_branch_metrics as run
        for body in (html('999'),html('166604595119',chain='999')):
            value=row(); original=deepcopy(value)
            self.assertEqual(run(value,lambda url:body),0)
            self.assertEqual(value,original)

    def test_deduplicates_exact_points_and_preserves_counts(self):
        from yandex_branch_metrics import refresh_missing_branch_metrics as run
        value=row();value['branch_evidence'].append(deepcopy(value['branch_evidence'][0]));calls=[]
        self.assertEqual(run(value,lambda url:(calls.append(url) or html('166604595119'))),2)
        self.assertEqual(len(calls),1)
        self.assertEqual(value['branches_min'],103)
        self.assertTrue(all(point['reviews']==31 for point in value['branch_evidence']))

    def test_restrictions_stop_without_losing_saved_metrics(self):
        from yandex_branch_metrics import refresh_missing_branch_metrics as run
        value=row();original=deepcopy(value)
        def blocked(url):raise m.p.Blocked('blocked fixture')
        with self.assertRaises(m.p.Blocked):run(value,blocked)
        self.assertEqual(value,original)
        def unavailable(url):raise m.p.Unavailable('unavailable fixture')
        self.assertEqual(run(value,unavailable),0)
        self.assertEqual(value,original)

    def test_unverified_detail_keeps_explicit_reviews_not_rating(self):
        from yandex_branch_metrics import refresh_missing_branch_metrics as run
        value=row();run(value,lambda url:html('166604595119',0,7))
        self.assertEqual(value['branch_evidence'][0]['reviews'],7)
        self.assertEqual(value['branch_evidence'][0]['rating'],0)


if __name__=='__main__':unittest.main()
