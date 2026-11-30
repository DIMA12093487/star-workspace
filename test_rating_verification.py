"""Offline TESTONLY regressions for sparse Maps metrics."""
import json
import threading
import unittest
from pathlib import Path
import maps_reader as m
from test_maps_reader import row

BASE=dict(query='цветы', city='Москва', ranges_mode=True, rating_max=4.1,
          branches_enabled=False, site_enabled=False, reviews_enabled=False,
          include_unrated=True, limit=20)

def business(oid='101', rating=0, reviews=0, **extra):
    return row(oid) | dict(seoname='testonly', ratingData=dict(ratingValue=rating,
        reviewCount=reviews, ratingCount=0), **extra)

class RatingVerificationTests(unittest.TestCase):
    def run_pages(self, detail, settings=None, seeds=None, event=None, clock=None):
        calls=[]
        event=event or threading.Event()
        def fetch(url):
            calls.append(url)
            if '/org/' in url:
                if callable(detail): return detail(event)
                return json.dumps(detail)
            if '/search/' in url: return json.dumps(seeds or [business(url='https://testonly.example/')])
            return '<html>TESTONLY</html>'
        result=m.Reader(fetch=fetch, sheets=lambda:set(), clock=clock).run(
            BASE | (settings or {}), lambda value:None, event)
        return result,calls

    def test_search_zero_detail_five_rejected_before_site(self):
        result,calls=self.run_pages([business(rating=5,reviews=321)])
        self.assertEqual(result['results'], [])
        self.assertEqual(result['summary']['rejection_counts'], {'rating_above_max':1})
        self.assertEqual(len(calls),2)
        self.assertIn('/org/testonly/101/',calls[1])

    def test_detail_positive_keeps_identity_and_raw_evidence_before_website(self):
        result,calls=self.run_pages([business(rating=3.8,reviews=12)])
        lead=result['results'][0]
        self.assertEqual((lead['key'],lead['rating'],lead['reviews']),('org:101',3.8,12))
        evidence=next(e for e in lead['evidence'] if e['kind']=='public_maps_detail_metrics')
        self.assertEqual(evidence['ratingData'], business(rating=3.8,reviews=12)['ratingData'])
        self.assertEqual(evidence['org_id'],'101')
        self.assertIn('/org/',calls[1]); self.assertEqual(calls[2],lead['site'])

    def test_unknown_and_zero_fail_closed_even_include_unrated(self):
        for detail in ([],[business()],[business(rating=None,reviews=None)]):
            with self.subTest(detail=detail):
                result,calls=self.run_pages(detail)
                self.assertEqual(result['results'],[])
                self.assertEqual(result['summary']['rejection_counts'],{'rating_unverified':1})
                self.assertEqual(len(calls),2)

    def test_unrated_review_counts_do_not_invent_absent_values(self):
        for detail,expected in ((business(),0),(business(rating=None,reviews=None),None)):
            with self.subTest(expected=expected):
                result,calls=self.run_pages([detail],dict(rating_enabled=False,reviews_enabled=False,reviews_max_enabled=False))
                lead=result['results'][0]
                self.assertIsNone(lead['rating']); self.assertEqual(lead['reviews'],expected)
                self.assertEqual(lead['rating_verification'],'unverified')
                self.assertTrue(lead['notes'])

    def test_unrelated_positive_schema_and_conflicting_ids_are_ignored(self):
        detail=[business('999',5,100),{'@type':'Organization','aggregateRating':{'ratingValue':3.8,'reviewCount':12}},business(businessId='999',rating=3.8,reviews=12)]
        result,_=self.run_pages(detail)
        self.assertEqual(result['summary']['rejection_counts'],{'rating_unverified':1})

    def test_duplicate_positive_beats_zero_in_both_orders_but_conflict_closes(self):
        for detail in ([business(),business(rating=3.8,reviews=12)], [business(rating=3.8,reviews=12),business()]):
            result,_=self.run_pages(detail)
            self.assertEqual(result['results'][0]['rating'],3.8)
        for detail in ([business(rating=3.8,reviews=12),business(rating=5,reviews=100)], [business(rating=5,reviews=100),business(rating=3.8,reviews=12)]):
            result,_=self.run_pages(detail)
            self.assertEqual(result['summary']['rejection_counts'],{'rating_unverified':1})

    def test_legacy_direct_numeric_needs_no_detail_and_keeps_filters(self):
        for rating,expected in ((3.8,1),(5,0)):
            result,calls=self.run_pages([],dict(ranges_mode=False),[business(rating=rating,reviews=12)])
            self.assertEqual(len(result['results']),expected)
            self.assertFalse(any('/org/' in u for u in calls))

    def test_review_ceiling_applied_to_detail_not_zero_placeholder(self):
        result,_=self.run_pages([business(rating=3.8,reviews=321)],dict(reviews_enabled=True,reviews_max_enabled=True,reviews_max=20))
        self.assertEqual(result['summary']['rejection_counts'],{'reviews_above_max':1})

    def test_cancel_block_and_deadline_stop_at_detail_without_site(self):
        clock=[0]
        def cancelled(event): event.set(); return json.dumps([business(rating=3.8,reviews=12)])
        def blocked(event): return '<div class="smartcaptcha"></div>'
        def unavailable(event): raise m.p.Unavailable('TESTONLY unavailable')
        def deadline(event): clock[0]=11; return json.dumps([business(rating=3.8,reviews=12)])
        for detail,reason in ((cancelled,'cancelled'),(blocked,'source_unavailable'),(unavailable,'source_exhausted'),(deadline,'deadline')):
            clock[0]=0
            result,calls=self.run_pages(detail,dict(budget_seconds=10),clock=lambda:clock[0])
            self.assertEqual(result['results'],[])
            self.assertEqual(result['summary']['reason'],reason)
            self.assertEqual(len(calls),2)

    def test_selected_branch_verified_and_detail_cache_reused(self):
        seeds=[business('101',5,100,chain={'id':'TESTONLY'}),business('102',0,0,chain={'id':'TESTONLY'},fullAddress='Россия, Москва, Тестовая, 2')]
        result,calls=self.run_pages([business('102',5,321)],dict(branches_enabled=True,branches_min=2),seeds)
        self.assertEqual(result['results'],[])
        self.assertEqual(sum('/org/' in u for u in calls),1)
        result,calls=self.run_pages([business('102',3.8,12)],dict(branches_enabled=True,branches_min=2),seeds)
        self.assertEqual(result['results'][0]['key'],'org:102')
        self.assertEqual(result['results'][0]['rating'],3.8)
        self.assertEqual(result['results'][0]['rating_scope'],'selected_branch')

    def test_cached_detail_fetched_once_when_branch_reconsidered(self):
        # One branch can be reconsidered after contact rejection by another seed.
        seeds=[business('101',5,100,chain={'id':'TESTONLY'}),business('102',0,0,chain={'id':'TESTONLY'},fullAddress='Россия, Москва, Тестовая, 2')]
        result,calls=self.run_pages([business('102',3.8,12)],dict(branches_enabled=True,branches_min=2,telegram_required=True),seeds)
        self.assertEqual(sum('/org/' in u for u in calls),1)
        self.assertGreaterEqual(result['summary']['rejection_counts'].get('telegram_required',0),2)

    def test_actual_capture_five_exported_zero_points_fail_closed_without_detail(self):
        audit=json.loads(Path('scratch/rating-audit-latest.json').read_text(encoding='utf-8'))
        if len(audit['results'])!=5: self.fail('Expected the actual five-point audit')
        for original in audit['results']:
            oid=original['key'].split(':',1)[1]
            source=original['evidence'][0]['url']
            capture=next(page for page in audit['pages'] if page['url']==source)
            text=Path(capture['file']).read_text(encoding='utf-8')
            raw=[obj for obj in m.p.objects(text) if str(obj.get('id'))==oid and 'fullAddress' in obj and 'ratingData' in obj]
            self.assertTrue(raw, 'Actual source business must be present')
            self.assertTrue(all(obj['ratingData'].get('ratingValue')==0 for obj in raw))
            result,calls=self.run_pages([],seeds=raw)
            self.assertEqual(result['results'],[])
            self.assertEqual(result['summary']['rejection_counts'],{'rating_unverified':1})

if __name__=='__main__': unittest.main()
