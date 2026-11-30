"""TESTONLY synthetic fixtures; no live network or production writes."""
import json
import threading
import unittest
from unittest.mock import patch
import maps_reader as m
from test_maps_reader import row

SETTINGS=dict(query='TESTONLY', city='Москва', limit=1, ranges_mode=True,
              until_target=True, finish_target=True, branches_enabled=False,
              site_enabled=False, rating_max=4.2)

def seed(oid,rating=3.8):
    return row(oid)|dict(fullAddress='Москва, TESTONLY',ratingData=dict(ratingValue=rating,reviewCount=10))

class MeasuredSpeedTests(unittest.TestCase):
    def test_finish_decodes_each_search_response_only_once(self):
        with patch.object(m,'parse_businesses',wraps=m.parse_businesses) as parse:
            out=m.Reader(fetch=lambda u:json.dumps([seed('101')]),sheets=lambda:set()).run(SETTINGS,lambda _:None,threading.Event())
        self.assertEqual(len(out['results']),1)
        self.assertEqual(parse.call_count,1,'finish page already commits decoded sourcecache; reuse it')

    def test_finish_tries_trusted_matching_point_before_uncertain_detail(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            if '/org/' in url: return json.dumps([seed('101',5)])
            return json.dumps([seed('101',0),seed('102')])
        out=m.Reader(fetch=fetch,sheets=lambda:set()).run(SETTINGS,lambda _:None,threading.Event())
        self.assertEqual([c['key'] for c in out['results']],['org:102'])
        self.assertEqual(len(calls),1,'no detail request needed before target for this observed batch')

    def test_uncertain_fallback_recovers_after_trusted_contact_failure(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            if '/org/' in url: return json.dumps([seed('101')|dict(phones=[{'number':'+79991234567'}])])
            return json.dumps([seed('101',0)|dict(phones=[{'number':'+79991234567'}]),seed('102')|dict(phones=[])])
        settings=SETTINGS|dict(contact_filters_version=1,phone_required=True)
        out=m.Reader(fetch=fetch,sheets=lambda:set()).run(settings,lambda _:None,threading.Event())
        # Detail metrics cannot invent contacts: original SSR phone remains required.
        self.assertEqual([c['key'] for c in out['results']],['org:101'])
        self.assertEqual(out['summary']['rejection_counts'],{'phone_required':1})
        self.assertEqual(sum('/org/' in u for u in calls),1)

    def test_cancel_and_resume_retains_uncertain_fallback_without_refetch(self):
        event=threading.Event(); calls=[]
        def fetch(url):
            calls.append(url)
            return json.dumps([seed('101',0),seed('102')]) if '/search/' in url else json.dumps([seed('101')])
        def emit(value):
            if len(value['results'])==1:event.set()
        settings=SETTINGS|dict(limit=2)
        first=m.Reader(fetch=fetch,sheets=lambda:set()).run(settings,emit,event)
        self.assertEqual([c['key'] for c in first['results']],['org:102'])
        self.assertEqual(first['status'],'cancelled')
        event.clear()
        out=m.Reader(fetch=fetch,sheets=lambda:set()).run(settings,lambda _:None,event,resume=json.loads(json.dumps(first['checkpoint'])))
        self.assertEqual([c['key'] for c in out['results']],['org:102','org:101'])
        self.assertEqual(sum('/search/' in u for u in calls),1)
        self.assertEqual(out['status'],'completed')

if __name__=='__main__': unittest.main()
