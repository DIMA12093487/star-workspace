"""TESTONLY diagnostics snapshots contain bounded factual data only."""
import json
import threading
import unittest
import maps_reader as m
from test_target_continuation import BASE,rows

class ParserDiagnosticsTests(unittest.TestCase):
    def test_progress_snapshots_and_discovery_reports_are_independent(self):
        events=[];calls=[]
        def fetch(url):
            calls.append(url)
            if len(calls)==2:raise m.p.Unavailable('TESTONLY no source')
            return json.dumps(rows(100) if len(calls)==1 else rows(102,8))
        result=m.Reader(fetch=fetch,sheets=lambda:set(),clock=lambda:0).run(BASE,events.append,threading.Event())
        self.assertEqual(len(result['results']),10)
        for key in ('stage','elapsed_seconds','target','frontier_size','pass_index','new_candidates','last_url'):
            self.assertIn(key,result['progress'])
        self.assertEqual(result['progress']['target'],10)
        self.assertEqual(result['progress']['pass_index'],3)
        self.assertEqual([d['status'] for d in result['summary']['discovery']],['parsed','unavailable','parsed'])
        for report in result['summary']['discovery']:
            self.assertIn('observed',report)
            self.assertIn('new',report)
        snapshot=next(e for e in events if e['results'])
        snapshot['results'][0]['notes'].append('TESTONLY mutate')
        self.assertNotIn('TESTONLY mutate',result['results'][0]['notes'])
        snapshot['summary']['discovery'][0]['status']='TESTONLY mutate'
        self.assertEqual(result['summary']['discovery'][0]['status'],'parsed')
        self.assertNotIn('last_http_status',result['progress'],'injected fetch has no factual HTTP status')

if __name__=='__main__':unittest.main()
