"""Offline card metrics; no browser/profile/network access."""
import threading
import unittest
import google_maps_reader as g

URL='https://www.google.com/maps/place/x/data=!1s0x1:0x1'
def card(metrics, url=URL):
    return '<div role="feed"><div role="article"><a href="'+url+'">Place</a>'+metrics+'</div></div>'

class FeedMetricsTests(unittest.TestCase):
    def test_exact_card_rating_proves_rejection_without_detail(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            if '/search/' in url:
                return card('<span role="img" aria-label="4,8-звездочные"></span>')
            self.fail('provably rejected candidate opened detail')
        out=g.Reader(fetch=fetch).run(dict(city='Казань',queries=['компании'],limit=1,rating_enabled=True,rating_max=4,reviews_enabled=False),lambda e:None,threading.Event())
        self.assertEqual(len(calls),1)
        self.assertEqual(out['progress']['reviewed'],1)
        self.assertEqual(out['progress']['discovered'],1)
        self.assertEqual(out['progress']['candidates'],0)
        self.assertEqual(out['progress']['feed_rejected'],1)
        self.assertEqual(out['summary']['rejection_counts'],{'rating_filter':1})
        self.assertEqual(out['checkpoint']['seen'],['google:1'])

    def test_reviews_localized_counts_and_partial_any_all_proof(self):
        for label,count in [('1 234 отзыва',1234),('1\u00a0234 отзывов',1234),('1\u202f234 reviews',1234),('1,234 reviews',1234),('0 reviews',0)]:
            with self.subTest(label=label):
                seed=g.parse_search(card('<span aria-label="'+label+'"></span>'))[0]
                self.assertEqual(seed.get('feed_metrics',{}).get('reviews'),count)
                settings=g.m.validate_settings(dict(city='Казань',rating_enabled=False,reviews_enabled=True,reviews_min=2000))
                self.assertEqual(g.feed_rejection(seed,settings),'reviews_filter')
        seed=g.parse_search(card('<span role="img" aria-label="4.8 stars"></span>'))[0]
        base=dict(city='Казань',rating_enabled=True,rating_max=4,reviews_enabled=True,reviews_min=20)
        self.assertIsNone(g.feed_rejection(seed,g.m.validate_settings(base|{'weak_match':'any'})))
        self.assertEqual(g.feed_rejection(seed,g.m.validate_settings(base|{'weak_match':'all'})),'rating_filter')
        both=g.parse_search(card('<span role="img" aria-label="4.8 stars"></span><span aria-label="10 reviews"></span>'))[0]
        self.assertEqual(g.feed_rejection(both,g.m.validate_settings(base|{'weak_match':'any'})),'rating_filter')
        both['feed_metrics']['reviews']=30
        self.assertIsNone(g.feed_rejection(both,g.m.validate_settings(base|{'weak_match':'any'})))

    def test_hidden_feed_ancestor_cannot_supply_visible_metrics(self):
        text='<div style="display: none">'+card('<span role="img" aria-label="4.8 stars"></span>')+'</div>'
        self.assertNotIn('feed_metrics',g.parse_search(text)[0])

    def test_scoping_ambiguity_ads_and_missing_fall_back(self):
        metric='<span role="img" aria-label="4.8 stars"></span>'
        cases=[
            '<span role="img" aria-label="4.8 stars"></span><a href="'+URL+'">x</a>',
            card('')+metric,
            card(metric+'<a href="'+URL+'">second same place link</a>'),
            card(metric+'<a href="'+URL.replace('0x1:0x1','0x1:0x2')+'">other</a>'),
            card(metric+metric),
            card('<span aria-label="1 review"></span><span aria-label="2 reviews"></span>'),
            card(metric+'<div role="article">nested</div>'),
            card('<div role="article">'+metric+'</div>'),
            card(metric+'<span>Реклама</span>'),
            card(metric+'<span aria-label="Sponsored"></span>'),
            card('<div hidden>'+metric+'</div>'),
            card('<span aria-label="4.8 stars"></span>'),
            card('<script>'+metric+'</script>'),
            card('<template>'+metric+'</template>'),
            card('<noscript>'+metric+'</noscript>'),
            card('<div data-ad-slot="123">'+metric+'</div>'),
            card('<div data-sponsored="true">'+metric+'</div>'),
        ]
        for text in cases:
            with self.subTest(text=text):self.assertNotIn('feed_metrics',g.parse_search(text)[0])
        for label in ('1,2 reviews','1.234 reviews','1k reviews','1,234 отзыва','12 34 отзыва','No information','(123)'):
            with self.subTest(label=label):self.assertNotIn('feed_metrics',g.parse_search(card('<span aria-label="'+label+'"></span>'))[0])

    def test_missing_is_not_unrated_and_switches_bounds_are_exact(self):
        base=dict(city='Казань',rating_enabled=True,reviews_enabled=False,rating_max=4)
        missing=g.parse_search(card(''))[0]
        self.assertIsNone(g.feed_rejection(missing,g.m.validate_settings(base|{'include_unrated':True})))
        unrated=g.parse_search(card('<span aria-label="Нет отзывов"></span>'))[0]
        self.assertIsNone(unrated['feed_metrics']['reviews'])
        for include in (False,True):
            self.assertEqual(g.feed_rejection(unrated,g.m.validate_settings(base|{'include_unrated':include})),None if include else 'rating_filter')
        high=g.parse_search(card('<span role="img" aria-label="4.8 stars"></span><span aria-label="101 reviews"></span>'))[0]
        for changes,expected in [({'rating_enabled':False},None),({'rating_max':4.8},None),({'rating_enabled':False,'reviews_enabled':True,'reviews_max_enabled':True,'reviews_max':100},'reviews_filter'),({'rating_enabled':False,'reviews_enabled':True,'reviews_max_enabled':False,'reviews_max':100},None)]:
            self.assertEqual(g.feed_rejection(high,g.m.validate_settings(base|changes)),expected)

    def test_fifo_overflow_cancel_json_resume_and_known_do_not_inflate_savings(self):
        import json
        from unittest.mock import patch
        stop=threading.Event();details=[];batches=[]
        class Transport:
            def __init__(self,*a):self.search_diagnostics=[]
            def iter_search_batches(self,url):
                batches.append(url)
                yield ''.join(card('<span role="img" aria-label="4.8 stars"></span>',URL.replace('0x1:0x1','0x1:0x%x'%cid)) for cid in range(1,181))
                yield card('<span role="img" aria-label="4.8 stars"></span>',URL.replace('0x1:0x1','0x1:0xb5'))
            def get(self,url):details.append(url);raise AssertionError('detail for failed feed')
            def close(self):pass
        settings=dict(city='Казань',queries=['компании'],limit=2,rating_enabled=True,rating_max=4,reviews_enabled=False,until_target=True)
        def publish(event):
            if event['progress']['reviewed']==2:stop.set()
        with patch.object(g,'PublicBrowserTransport',Transport):
            first=g.Reader(local_known=lambda:{'google:1'}).run(settings,publish,stop)
            self.assertEqual(first['status'],'cancelled')
            self.assertEqual(len(first['checkpoint']['pending']),178)
            self.assertEqual(first['progress']['feed_rejected'],1)
            cp=json.loads(json.dumps(first['checkpoint']));stop.clear()
            out=g.Reader(local_known=lambda:{'google:1'}).run(settings,lambda e:None,stop,resume=cp)
        self.assertEqual(out['progress']['reviewed'],181)
        self.assertEqual(out['progress']['discovered'],181)
        self.assertEqual(out['progress']['feed_rejected'],180)
        self.assertEqual(out['progress']['candidates'],0)
        self.assertEqual(len(set(out['checkpoint']['seen'])),181)
        self.assertEqual(out['summary']['rejection_counts'],{'already_known':1,'rating_filter':180})
        self.assertFalse(details)
        self.assertEqual(len(batches),2)

    def test_potential_pass_unknown_legacy_and_invalid_metadata_fetch_detail_and_site(self):
        import json
        for markup in ('','<span role="img" aria-label="3.5 stars"></span>','<span role="img" aria-label="4.8 stars"></span>'):
            for metadata in ('current','legacy','invalid'):
                with self.subTest(markup=markup,metadata=metadata):
                    stop=threading.Event();stop.set();calls=[]
                    settings=dict(city='Казань',queries=['компании'],limit=1,rating_enabled=True,rating_max=4,reviews_enabled=True,reviews_min=20,weak_match='any',branches_enabled=False,site_enabled=False,email_required=True,contact_filters_version=1)
                    cp=g.Reader(fetch=lambda u:'').run(settings,lambda e:None,stop)['checkpoint']
                    cp['seeds']=[];cp['pending']=g.parse_search(card(markup));cp['progress']['discovered']=1
                    if metadata=='legacy':
                        cp['pending'][0].pop('feed_metrics',None);cp['progress'].pop('feed_rejected',None)
                    if metadata=='invalid':cp['pending'][0]['feed_metrics']={'version':1,'key':'google:2'}
                    cp=json.loads(json.dumps(cp));stop.clear()
                    def fetch(url):
                        calls.append(url)
                        if url==URL:return '<h1>Place</h1><span data-item-id="address" aria-label="Адрес: Казань"></span><span aria-label="3.5 stars"></span><span aria-label="30 reviews"></span><a data-item-id="authority" href="https://example.org/">site</a>'
                        if url=='https://example.org/':return '<a href="mailto:sales@example.org">mail</a>'
                        raise AssertionError(url)
                    out=g.Reader(fetch=fetch).run(settings,lambda e:None,stop,resume=cp)
                    self.assertEqual(out['status'],'completed')
                    self.assertEqual(calls,[URL,'https://example.org/'])
                    self.assertEqual(out['results'][0]['emails'],['sales@example.org'])
                    self.assertEqual(out['progress']['candidates'],1)
                    self.assertEqual(out['progress']['feed_rejected'],0)

if __name__=='__main__':unittest.main()
