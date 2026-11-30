"""Offline accepted-verdict scheduler tests: no Google, accounts or runtime DB."""
import copy
import json
import threading
import unittest
from unittest.mock import patch
from urllib.parse import quote
import google_maps_reader as g

SEEDS = ['https://www.google.com/maps/search/'+quote(x+' в городе Казань Россия', safe='')+'/?hl=ru' for x in ('A','B','C')]
SETTINGS = dict(city='Казань', queries=[], limit=6, rating_enabled=False,
                reviews_enabled=False, branches_enabled=False, site_enabled=False)

def link(cid):
    return '<a href="https://www.google.com/maps/place/x/data=!1s0x1:0x%x">x</a>' % cid

def detail(cid, city='Казань'):
    return '<h1>%s</h1><span data-item-id="address" aria-label="Адрес: %s"></span>' % (cid, city)

class RotationTests(unittest.TestCase):
    def run_fixture(self, feeds=None, resume=None, emit=None, stop=None, settings=None, rejected=(), known=()):
        feeds = feeds if feeds is not None else dict(zip(SEEDS, ([11,12,13],[21,22,23],[31,32,33])))
        calls=[]
        def fetch(url):
            calls.append(url)
            if url in feeds:return ''.join(link(cid) for cid in feeds[url])
            cid=int(url.split(':0x')[-1],16)
            return detail(cid, 'Москва' if cid in rejected else 'Казань')
        with patch.object(g,'search_urls',return_value=list(SEEDS)):
            out=g.Reader(fetch=fetch,local_known=lambda:set(known)).run(
                settings or SETTINGS,emit or (lambda e:None),stop or threading.Event(),resume=resume)
        return out,calls

    def test_accepts_rotate_and_preserve_all_observed_leftovers(self):
        # Existing fixed order must become a once-shuffled ring, not a global tail.
        # Randomness is controlled through the stdlib seam, not by altering URLs.
        with patch('random.SystemRandom.shuffle',lambda self,rows:None):
            out,calls=self.run_fixture()
        self.assertEqual([r['name'] for r in out['results']],['11','21','31','12','22','32'])
        cp=out['checkpoint']
        queued=cp['pending']+[r for rows in cp['deferred'].values() for r in rows]
        self.assertEqual({r['key'] for r in queued},{'google:13','google:23','google:33'})
        self.assertEqual(len(calls),len(set(calls)))
        self.assertEqual(out['progress']['frontier_size'],len(cp['seeds'])+len(queued))

    def test_deferred_identity_tampering_refused_before_transport_even_cancelled(self):
        with patch('random.SystemRandom.shuffle',lambda self,rows:None):
            out,_=self.run_fixture()
        cp=out['checkpoint'];cp['reason']='cancelled'
        row=next(iter(cp['deferred'].values()))[0]
        row['google_cid']='999999'
        stop=threading.Event();stop.set()
        with patch.object(g,'search_urls',return_value=list(SEEDS)),patch.object(g,'PublicBrowserTransport') as transport:
            with self.assertRaises(ValueError):
                g.Reader().run(SETTINGS,lambda e:None,stop,resume=cp)
            transport.assert_not_called()

    def test_rejections_do_not_consume_turn_and_known_ids_stay_excluded(self):
        with patch('random.SystemRandom.shuffle',lambda self,rows:None):
            out,calls=self.run_fixture(feeds=dict(zip(SEEDS,([10,11,12,13,14],[21,22,23],[31,32,33]))),
                                       rejected=(11,),known=('google:10',))
        self.assertEqual([r['name'] for r in out['results']],['12','21','31','13','22','32'])
        self.assertEqual(out['summary']['rejection_counts'],{'already_known':1,'outside_city':1})
        self.assertFalse(any('/place/' in u and ':0xa' in u for u in calls))

    def test_empty_overlap_and_exhausted_deferred_frontiers_end_finitely(self):
        with patch('random.SystemRandom.shuffle',lambda self,rows:None):
            out,calls=self.run_fixture(feeds=dict(zip(SEEDS,([11,12,13],[],[11,31,12,32,33]))),
                                       settings=dict(SETTINGS,limit=20))
        self.assertEqual([r['name'] for r in out['results']],['11','31','12','32','13','33'])
        self.assertEqual(out['summary']['reason'],'coverage_limit')
        self.assertEqual(out['checkpoint']['seeds'],[])
        self.assertEqual(out['checkpoint']['exhausted'],[])
        self.assertEqual(out['checkpoint']['deferred'],{})
        self.assertEqual(out['progress']['discovered'],6)
        self.assertEqual(out['progress']['frontier_size'],0)
        self.assertEqual(len(calls),len(set(calls)))

    def test_cancel_at_committed_rotation_json_resume_keeps_all_rows_and_order(self):
        stop=threading.Event()
        def emit(e):
            if e['progress']['accepted']==1:stop.set()
        with patch('random.SystemRandom.shuffle',lambda self,rows:None):
            first,calls1=self.run_fixture(emit=emit,stop=stop)
        cp=json.loads(json.dumps(first['checkpoint']))
        self.assertEqual(first['status'],'cancelled')
        self.assertEqual(cp['seeds'],[SEEDS[1],SEEDS[2],SEEDS[0]])
        self.assertEqual([r['key'] for r in cp['deferred'][SEEDS[0]]],['google:12','google:13'])
        with patch('random.SystemRandom.shuffle',side_effect=AssertionError('resume reshuffled')):
            out,calls2=self.run_fixture(resume=cp)
        self.assertEqual([r['name'] for r in out['results']],['11','21','31','12','22','32'])
        details=[u for u in calls1+calls2 if '/place/' in u]
        self.assertEqual(len(details),len(set(details)))

    def test_full_catalog_is_shuffled_once_and_exact_order_survives_resume(self):
        stop=threading.Event();stop.set()
        def reverse(rows):rows.reverse()
        expected=g.search_urls(g.m.validate_settings(SETTINGS))
        with patch('random.SystemRandom.shuffle',side_effect=reverse) as shuffle:
            out=g.Reader(fetch=lambda u:self.fail('network')).run(SETTINGS,lambda e:None,stop)
        shuffle.assert_called_once()
        cp=out['checkpoint']
        self.assertEqual(len(cp['seeds']),4047)
        self.assertEqual(cp['seeds'],expected[::-1])
        self.assertEqual(cp['seed_order'],list(range(4047))[::-1])
        with patch('random.SystemRandom.shuffle',side_effect=AssertionError('reshuffled')):
            again=g.Reader(fetch=lambda u:self.fail('network')).run(SETTINGS,lambda e:None,stop,
                                                                   resume=json.loads(json.dumps(cp)))
        self.assertEqual(again['checkpoint']['seeds'],cp['seeds'])

    def test_old_fixed_catalog_checkpoint_drains_original_tail_without_shuffle(self):
        stop=threading.Event();stop.set()
        with patch('random.SystemRandom.shuffle',lambda self,rows:None):
            out,_=self.run_fixture(stop=stop)
        cp=out['checkpoint']
        for key in ('category_scheduler','seed_order','deferred','exhausted'):cp.pop(key)
        cp['pending']=g.parse_search(link(11)+link(12)+link(13))
        cp['seeds']=SEEDS[1:]
        with patch('random.SystemRandom.shuffle',side_effect=AssertionError('old job shuffled')):
            out,_=self.run_fixture(resume=cp)
        self.assertEqual([r['name'] for r in out['results']],['11','12','13','21','22','23'])
        self.assertNotIn('category_scheduler',out['checkpoint'])

    def test_scheduler_and_all_deferred_binding_tampering_fail_before_construction(self):
        with patch('random.SystemRandom.shuffle',lambda self,rows:None):
            first,_=self.run_fixture()
        base=first['checkpoint'];base['reason']='cancelled'
        def row(cp):return next(iter(cp['deferred'].values()))[0]
        mutations=[lambda cp:cp.update(category_scheduler='future-version'),
                   lambda cp:cp.pop('category_scheduler'),
                   lambda cp:cp.update(source='maps'),
                   lambda cp:cp['settings'].update(city='Москва'),
                   lambda cp:cp['deferred'].update({'https://evil.test/search/':[]}),
                   lambda cp:cp['deferred'].update({SEEDS[0].replace('A','Foreign'):[]}),
                   lambda cp:row(cp).update(key='google:invalid'),
                   lambda cp:row(cp).update(maps_url='https://evil.test/maps/place/x/data=!1s0x1:0xd'),
                   lambda cp:row(cp).update(source='maps'),
                   lambda cp:row(cp).update(google_feature_id='0x1:0xff'),
                   lambda cp:cp.update(seed_order=[SEEDS[0]]*3)]
        stop=threading.Event();stop.set()
        for mutate in mutations:
            cp=copy.deepcopy(base);mutate(cp)
            with self.subTest(mutate=mutate),patch.object(g,'search_urls',return_value=list(SEEDS)),patch.object(g,'PublicBrowserTransport') as transport:
                with self.assertRaises(ValueError):g.Reader().run(SETTINGS,lambda e:None,stop,resume=cp)
                transport.assert_not_called()

    def test_browser_ring_reopens_observed_feed_without_losing_later_windows(self):
        trace=[];closed=[];owner=threading.get_ident()
        class Transport:
            def __init__(self,*args):self.search_diagnostics=[]
            def iter_search_batches(self,url):
                assert threading.get_ident()==owner
                base=(SEEDS.index(url)+1)*10
                trace.append(('search',url))
                yield link(base+1)+link(base+2)+link(base+3)
                yield link(base+4)
            def get(self,url):
                assert threading.get_ident()==owner
                trace.append(('detail',url));return detail(int(url.split(':0x')[-1],16))
            def close(self):closed.append(True)
        with patch.object(g,'search_urls',return_value=list(SEEDS)),patch.object(g,'PublicBrowserTransport',Transport),patch('random.SystemRandom.shuffle',lambda self,rows:None):
            out=g.Reader().run(dict(SETTINGS,limit=20),lambda e:None,threading.Event())
        self.assertEqual([r['name'] for r in out['results']],['11','21','31','12','22','32','13','23','33','14','24','34'])
        details=[u for kind,u in trace if kind=='detail']
        self.assertEqual(len(details),len(set(details)))
        self.assertEqual(out['summary']['reason'],'coverage_limit')
        self.assertEqual(out['checkpoint']['seeds'],[])
        self.assertEqual(closed,[True])

if __name__=='__main__':unittest.main()
