"""TESTONLY: replaces retired two-page/full-batch-drain contract.
Approved policy gives discovery a slot after <=4 consumer steps, with capacity.
"""
import json
import threading
import unittest
import re
import maps_reader as m
from test_measured_speed import SETTINGS,seed
from test_cooperative_queue import ROOT

def body(rows,page=None):
    return json.dumps(rows)+(('<a rel="next" href="'+ROOT+'?page='+str(page)+'">next</a>') if page else '')

class CooperativePaginationTests(unittest.TestCase):
    def test_observed_page_precedes_full_fallback_drain_and_target_stops(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            if url==ROOT:return body([seed(str(n),0) for n in range(101,121)],2)
            if url==ROOT+'?page=2':return body([seed('201')],3)
            oid=re.search(r'/([0-9]+)/',url)[1]
            return body([seed(oid,5)])
        out=m.Reader(fetch=fetch,sheets=lambda:set()).run(SETTINGS,lambda _:None,threading.Event())
        self.assertEqual(calls.index(ROOT+'?page=2'),5)
        self.assertNotIn(ROOT+'?page=3',calls)
        self.assertEqual(out['results'][0]['key'],'org:201')
        self.assertEqual(len(out['checkpoint']['pendingcandidates']),16)

    def test_cancel_producer_commit_resumes_without_refetch_or_lost_ids(self):
        event=threading.Event();calls=[]
        def fetch(url):
            calls.append(url)
            if url==ROOT:return body([seed(str(n),0) for n in range(101,121)],2)
            if url==ROOT+'?page=2':
                event.set();return body([seed('201')],3)
            oid=re.search(r'/([0-9]+)/',url)[1]
            return body([seed(oid,5)])
        first=m.Reader(fetch=fetch,sheets=lambda:set()).run(SETTINGS,lambda _:None,event)
        event.clear()
        out=m.Reader(fetch=lambda u:self.fail('repeated/unneeded HTTP '+u),sheets=lambda:set()).run(SETTINGS,lambda _:None,event,resume=json.loads(json.dumps(first['checkpoint'])))
        self.assertEqual(out['results'][0]['key'],'org:201')
        self.assertEqual(len(calls),6)
        retained={r['id'] for r in out['checkpoint']['pendingcandidates']}
        self.assertTrue({str(n) for n in range(105,121)}<=retained)
        self.assertIn(ROOT+'?page=3',{r[0] for r in out['checkpoint']['frontier']})

if __name__=='__main__':unittest.main()