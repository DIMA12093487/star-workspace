"""Offline regressions; reduced fixtures, not live HTTP responses.

Public evidence: .runtime/evidence/fc14aeb3971c4cedae554527db6b5f7f/
8b6e95682adb05364ad1.html has org 1255357901, status=open,
ratingData={ratingCount:88,ratingValue:0,reviewCount:29}.
Anonymous HTTP 200 on 2026-11-13 confirmed the same metrics with
currentWorkingStatus.text='Закрыто до понедельника'. No DOM rating inferred.
"""
import json
import unittest

from selected_card_refresh import refresh


class ClosedScheduleTests(unittest.TestCase):
    def test_closed_until_weekday_keeps_explicit_reviews_when_rating_is_placeholder(self):
        # Reduced real-source fields; no invented positive rating or branch count.
        raw = dict(type='business', id='1255357901',
                   title='Общественная палата Москвы', fullAddress='Москва',
                   status='open', ratingData=dict(ratingCount=88, ratingValue=0, reviewCount=29),
                   currentWorkingStatus=dict(isOpenNow=False,
                                             text='Закрыто до понедельника',
                                             shortText='Закрыто до пн.', tag=[]))
        row = dict(key='org:1255357901', source='maps', city='Москва',
                   maps_url='https://yandex.ru/maps/org/1255357901/',
                   rating=None, reviews=None)
        original = json.dumps(raw, ensure_ascii=False)
        refresh(row, 'maps', lambda url: '<script>' + original + '</script>')
        self.assertEqual(row['reviews'], 29)
        self.assertIsNone(row['rating'])
        self.assertNotIn('branches_min', row)
        self.assertEqual(json.dumps(raw, ensure_ascii=False), original)

    def test_review_fallback_requires_unambiguous_exact_identity(self):
        import maps_reader as m
        def obj(oid='1', count=29, **extra):
            return dict(id=oid, ratingData=dict(ratingValue=0, reviewCount=count), **extra)
        cases = [[], [obj('2')], [obj(businessId='2')],
                 [obj(count=-1)], [obj(count=True)],
                 [obj(count='29')], [obj(), obj(count=30)]]
        for objects in cases:
            with self.subTest(objects=objects):
                result = m.detail_metrics(iter(objects), '1')
                self.assertIsNone(result['rating'])
                self.assertIsNone(result['reviews'])
                self.assertEqual(result['status'], 'unverified')
        result = m.detail_metrics(iter([obj(), obj(), obj(count=0)]), '1')
        self.assertEqual(result['reviews'], 29)
        self.assertEqual(result['status'], 'unverified')

    def test_explicit_zero_reviews_are_distinct_from_absent_count(self):
        import maps_reader as m
        raw=dict(id='1',fullAddress='Москва',ratingData=dict(ratingValue=0,reviewCount=0))
        result=m.detail_metrics([raw],'1')
        self.assertEqual(result['reviews'],0)
        self.assertIsNone(result['rating'])
        self.assertEqual(result['status'],'unverified')
        self.assertIsNone(m.detail_metrics([dict(id='1',ratingData={})],'1')['reviews'])
        self.assertIsNone(m.detail_metrics([raw],'2')['reviews'])
        row=dict(key='org:1',source='maps',city='Москва',maps_url='https://yandex.ru/maps/org/1/',rating=None,reviews=None)
        refresh(row,'maps',lambda url:'<script>'+json.dumps(raw)+'</script>')
        self.assertEqual(row['reviews'],0)

    def test_positive_pairs_and_conflicts_still_use_strict_verifier(self):
        import maps_reader as m
        good = dict(id='1', ratingData=dict(ratingValue=3.8, reviewCount=2))
        result = m.detail_metrics(iter([good]), '1')
        self.assertEqual((result['rating'], result['reviews'], result['status']),
                         (3.8, 2, 'verified'))
        other = dict(id='1', ratingData=dict(ratingValue=4.2, reviewCount=3))
        result = m.detail_metrics(iter([good, other]), '1')
        self.assertEqual(result['status'], 'conflict')
        self.assertIsNone(result['reviews'])

    def test_hours_closure_does_not_make_permanent_closure_active(self):
        import maps_reader as m
        # Synthetic network fixture using observed public schema. Never treat
        # currentWorkingStatus.isOpenNow=False as permanent business closure.
        rows = [dict(type='business', id=str(i), title='Fixture',
                     fullAddress='Москва, улица ' + str(i), status=status,
                     ratingData=dict(ratingValue=3.8, reviewCount=2),
                     chain=dict(id='99'),
                     currentWorkingStatus=dict(isOpenNow=False,
                                               text='Закрыто до понедельника'))
                for i, status in enumerate(('open', 'closed', 'temporarily_closed'), 1)]
        parsed = m.parse_businesses(json.dumps(rows), include_promoted=True)
        network = m.scoped_network(parsed, '99', 'Москва')
        self.assertEqual([row['id'] for row in network], ['1'])
        self.assertEqual((network[0]['rating'], network[0]['reviews']), (3.8, 2))


if __name__ == '__main__':
    unittest.main()
