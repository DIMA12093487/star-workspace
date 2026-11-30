"""OFFLINE ONLY. Synthetic TESTONLY contracts, not captured source evidence."""
import unittest
import importlib

class GridPlanTests(unittest.TestCase):
    def test_bounded_grid_tiles_exact_extent_without_interior_overlap(self):
        g=importlib.import_module('grid_batch_prototype')
        cells=g.plan_grid((37.4,55.6,37.8,55.9),rows=2,columns=3)
        self.assertEqual(len(cells),6)
        self.assertEqual(cells[0],(37.4,55.6,37.53333333333333,55.75))
        self.assertEqual(cells[-1][2:],(37.8,55.9))
        for i,a in enumerate(cells):
            for b in cells[i+1:]:
                self.assertFalse(min(a[2],b[2])>max(a[0],b[0]) and min(a[3],b[3])>max(a[1],b[1]))
        for bounds in [(0,0,180,90),(38,56,37,55),(37,float('nan'),38,56)]:
            with self.assertRaises(ValueError):g.plan_grid(bounds,rows=2,columns=2)
        with self.assertRaises(ValueError):g.plan_grid((37,55,38,56),rows=100,columns=100)

class ReaderSeamTests(unittest.TestCase):
    def test_observed_links_only_no_static_map_transplant(self):
        import grid_batch_prototype as g
        base='https://yandex.ru/maps/213/moscow/search/TESTONLY/'
        good=base+'?ll=37.6%2C55.7&spn=0.1%2C0.1'
        text='<a href="'+good+'">Area</a><a href="https://static-maps.yandex.ru/?ll=37.6,55.7&spn=1,1">Static</a>'
        self.assertEqual(g.observed_grid_links(text,base),[good])
        self.assertEqual(g.observed_grid_links('<a href="'+base+'?ll=0,0&spn=1,1">Outside</a>',base),[])
        with self.assertRaises(g.CoverageGap):g.require_grid_links('<p>No surface</p>',base)

    def test_bootstrap_uses_existing_coordinator_and_multiple_batches(self):
        import json,threading
        import grid_batch_prototype as g
        import maps_reader as m
        from test_measured_speed import SETTINGS,seed
        a='https://yandex.ru/maps/213/moscow/search/TESTONLY/'
        b='https://yandex.ru/maps/213/moscow/search/OTHER/'
        settings=SETTINGS|dict(limit=5)
        cp=g.initial_checkpoint(settings,[(a,None,'TESTONLY'),(b,None,'TESTONLY')])
        calls=[]; event=threading.Event()
        def fetch(url):
            calls.append(url)
            if url==a:return json.dumps([seed(str(i),5) for i in range(101,109)])
            if url==b:return json.dumps([seed('201')])
            raise g.CoverageGap(url)
        out=m.Reader(fetch=fetch,sheets=lambda:set()).run(settings,lambda _:None,event,resume=cp)
        self.assertEqual(calls[:2],[a,b])
        self.assertEqual([r['key'] for r in out['results']],['org:201'])
        self.assertLessEqual(calls.index(b),5)
        self.assertGreaterEqual(out['progress']['reviewed'],5)
        self.assertEqual(len(calls),2)
        self.assertEqual(out['checkpoint']['cooperative_queue']['picks'],9)

class CapturedTransportTests(unittest.TestCase):
    def test_missing_capture_and_failure_do_not_become_empty_success(self):
        import grid_batch_prototype as g
        from pathlib import Path
        import os,json,tempfile
        import maps_reader as m
        with tempfile.TemporaryDirectory(dir=os.environ['TMPDIR']) as directory:
            p=Path(directory)
            (p/'a.json').write_text(json.dumps(dict(url='https://yandex.ru/maps/search/a/',http_status=429,curl_exit=0)))
            (p/'a.html').write_text('blocked')
            fetch=g.CapturedHTTP(p)
            with self.assertRaises(g.CoverageGap):fetch.get('https://yandex.ru/maps/missing/')
            with self.assertRaises(m.p.Blocked):fetch.get('https://yandex.ru/maps/search/a/')
            self.assertEqual(len(fetch.calls),1)

class RecoveryTests(unittest.TestCase):
    def test_seeded_seam_unknown_verification_cancel_resume_and_known(self):
        import json,threading
        import grid_batch_prototype as g
        import maps_reader as m
        from test_measured_speed import SETTINGS,seed
        a='https://yandex.ru/maps/213/moscow/search/TESTONLY/'
        settings=SETTINGS|dict(contact_filters_version=1,phone_required=True)
        event=threading.Event();calls=[]
        def fetch(url):
            calls.append(url)
            if url==a:return json.dumps([seed('101',0),seed('102')])
            event.set();return json.dumps([seed('101')])
        reader=m.Reader(fetch=fetch,sheets=lambda:set(),local_known=lambda:{'org:102'})
        first=reader.run(settings,lambda _:None,event,resume=g.initial_checkpoint(settings,[(a,None,'TESTONLY')]))
        self.assertEqual(first['status'],'cancelled')
        self.assertEqual(len(calls),2)
        event.clear()
        out=reader.run(settings,lambda _:None,event,resume=json.loads(json.dumps(first['checkpoint'])))
        self.assertEqual([r['key'] for r in out['results']],['org:101'])
        self.assertEqual(len(calls),2)
        self.assertEqual(out['results'][0]['rating'],3.8)

    def test_seeded_seam_tail_dedup_and_contact_rating_filters(self):
        import json,threading
        import grid_batch_prototype as g
        import maps_reader as m
        from test_measured_speed import SETTINGS,seed
        a='https://yandex.ru/maps/213/moscow/search/TESTONLY/'
        settings=SETTINGS|dict(limit=200,contact_filters_version=1,phone_required=True)
        event=threading.Event();calls=[]
        raw=[seed(str(i)) for i in range(1000,1200)]
        def emit(v):
            if v['progress']['candidates']==200:event.set()
        def fetch(url):calls.append(url);return json.dumps(raw+raw[:5])
        first=m.Reader(fetch=fetch,sheets=lambda:set()).run(settings,emit,event,resume=g.initial_checkpoint(settings,[(a,None,'TESTONLY'),(a,None,'TESTONLY')]))
        cp=json.loads(json.dumps(first['checkpoint']))
        self.assertEqual(len(cp['pendingcandidates']),128)
        self.assertEqual(len(cp['candidate_tail']),72)
        event.clear()
        out=m.Reader(fetch=lambda _:self.fail('duplicate HTTP'),sheets=lambda:set()).run(settings,lambda _:None,event,resume=cp)
        self.assertEqual(len({r['key'] for r in out['results']}),200)
        for overrides,reason in [(dict(rating_min=4.5,rating_max=5),'rating_below_min'),(dict(phone_required=True),'phone_required')]:
            s=SETTINGS|dict(contact_filters_version=1)|overrides
            text=json.dumps([seed('101')|dict(phones=[])])
            r=m.Reader(fetch=lambda _:text,sheets=lambda:set()).run(s,lambda _:None,event,resume=g.initial_checkpoint(s,[(a,None,'TESTONLY')]))
            self.assertEqual(r['results'],[])
            self.assertEqual(r['summary']['rejection_counts'].get(reason),1)

if __name__=='__main__':unittest.main()
