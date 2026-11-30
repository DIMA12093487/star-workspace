"""TESTONLY: don't stop an expanded search after one repeated refinement."""
import json
import threading
import unittest
import maps_reader as m
from test_maps_reader import row

class ExpandedCoverage(unittest.TestCase):
    def test_repeated_refinement_does_not_abandon_other_queued_streets(self):
        rows=[row(str(101+i))|{'fullAddress':f'Россия, Москва, Улица номер {i+1}, 1'} for i in range(5)]
        pages=[rows[:3],rows[:3],[rows[3]],[rows[4]]];calls=[]
        def fetch(url):
            calls.append(url)
            return json.dumps(pages[len(calls)-1],ensure_ascii=False)
        settings={'query':'цветы','city':'Москва','limit':10,'discovery_passes':4}
        result=m.Reader(fetch=fetch,sheets=lambda:set()).run(settings,lambda change:None,threading.Event())
        self.assertEqual(len(calls),4,'a repeated page must not discard distinct queued searches')
        self.assertEqual(result['progress']['candidates'],5)
        self.assertEqual(len({r['key'] for r in result['results']}),5)
        self.assertEqual(result['summary']['discovery'][1]['status'],'repeated_page')
        self.assertEqual([r['new_candidates'] for r in result['summary']['discovery']],[3,0,1,1])
        self.assertEqual(result['summary']['reason'],'source_exhausted')

if __name__=='__main__':unittest.main()
