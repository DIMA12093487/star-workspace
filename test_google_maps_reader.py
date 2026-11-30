import unittest
from pathlib import Path
import google_maps_reader as g

F=Path(__file__).parent/'fixtures'/'google_maps'
class GoogleTests(unittest.TestCase):
    def test_browser_reviews_before_feed_tail_and_keeps_virtualized_rows(self):
        import threading
        from unittest.mock import patch
        trace=[]
        class Transport:
            def __init__(self,*args):self.search_diagnostics=[]
            def iter_search_batches(self,url):
                for cid in range(1,14):
                    trace.append(('batch',cid))
                    yield '<a href="https://www.google.com/maps/place/x/data=!1s0x1:0x%x">x</a>' % cid
            def get(self,url):
                if '/search/' in url:return ''.join(self.iter_search_batches(url))
                trace.append(('detail',url))
                return '<h1>Example</h1><span data-item-id="address" aria-label="Адрес: Москва"></span>'
            def close(self):pass
        with patch.object(g,'PublicBrowserTransport',Transport):
            out=g.Reader().run(dict(city='Шатура',limit=20),lambda e:None,threading.Event())
        self.assertEqual(trace[1][0],'detail',trace)
        self.assertEqual(out['progress']['discovered'],13)
        self.assertEqual(out['progress']['reviewed'],13)
        self.assertEqual(len(out['checkpoint']['seen']),13)
        self.assertEqual(out['summary']['reason'],'coverage_limit')

    def test_discovery_gets_slot_after_four_consumer_http_steps(self):
        import threading
        from unittest.mock import patch
        trace=[]
        class Transport:
            def __init__(self,*args):self.search_diagnostics=[]
            def iter_search_batches(self,url):
                for batch in range(2):
                    trace.append('batch')
                    yield ''.join('<a href="https://www.google.com/maps/place/x/data=!1s0x1:0x%x">x</a>' % cid for cid in range(1+batch*10,11+batch*10))
            def get(self,url):
                trace.append('http')
                return '<h1>Example</h1><span data-item-id="address" aria-label="Адрес: Шатура"></span><a data-item-id="authority" href="https://example.org">site</a>' if '/maps/' in url else '<p>no contacts</p>'
            def close(self):pass
        with patch.object(g,'PublicBrowserTransport',Transport):
            g.Reader().run(dict(city='Шатура',limit=20,rating_enabled=False,reviews_enabled=False,branches_enabled=False,site_enabled=False),lambda e:None,threading.Event())
        self.assertEqual(trace[:6],['batch','http','http','http','http','batch'])

    def test_incremental_cancel_json_resume_preserves_overflow_and_unread_tail(self):
        import threading,json
        from unittest.mock import patch
        stop=threading.Event();calls=[];closed=[]
        class Transport:
            def __init__(self,*args):self.search_diagnostics=[]
            def iter_search_batches(self,url):
                yield ''.join('<a href="https://www.google.com/maps/place/x/data=!1s0x1:0x%x">x</a>' % cid for cid in range(1,181))
                yield '<a href="https://www.google.com/maps/place/x/data=!1s0x1:0xb5">tail</a>'
            def get(self,url):
                calls.append(url)
                return '<h1>Example</h1><span data-item-id="address" aria-label="Адрес: Москва"></span>'
            def close(self):closed.append(True)
        def emit(event):
            if event['progress']['reviewed']==1:stop.set()
        settings=dict(city='Шатура',limit=20)
        with patch.object(g,'PublicBrowserTransport',Transport):
            first=g.Reader().run(settings,emit,stop)
            self.assertEqual(first['status'],'cancelled')
            self.assertEqual(len(first['checkpoint']['pending']),179)
            self.assertTrue(first['checkpoint']['seeds'])
            cp=json.loads(json.dumps(first['checkpoint']))
            stop.clear()
            out=g.Reader().run(settings,lambda e:None,stop,resume=cp)
        self.assertEqual(out['progress']['reviewed'],181)
        self.assertEqual(out['progress']['discovered'],181)
        self.assertEqual(len(calls),len(set(calls)))
        self.assertEqual(len(calls),181)
        self.assertEqual(len(closed),2)

    def test_incremental_feed_converts_browser_failure_to_partial(self):
        import threading
        from unittest.mock import patch
        t=g.PublicBrowserTransport()
        t._navigate=lambda *a,**kw:None
        class Page:
            def locator(self,selector):return self
            def content(self):raise RuntimeError('browser page gone')
        t.search_page=Page()
        with patch.object(g,'PublicBrowserTransport',lambda *args:t):
            out=g.Reader().run(dict(city='Шатура',limit=2),lambda e:None,threading.Event())
        self.assertEqual(out['summary']['reason'],'source_unavailable')
        self.assertTrue(out['checkpoint']['seeds'])

    def test_real_transport_uses_only_two_pages_and_yields_before_scroll(self):
        import threading
        from unittest.mock import patch
        trace=[];pages=[];clock=[10.0];sleeps=[]
        class Page:
            def __init__(self):self.index=0;self.url=''
            def on(self,*args):pass
            def remove_listener(self,*args):pass
            def goto(self,url,**kw):self.url=url;trace.append(('goto',url))
            def wait_for_selector(self,*a,**kw):pass
            def locator(self,selector):return self
            def count(self):return 1
            @property
            def first(self):return self
            def evaluate(self,script,*args):
                if args:return {'ready':True,'metrics':True}
                self.index+=1;trace.append(('scroll',self.index))
            def wait_for_timeout(self,ms):clock[0]+=ms/1000
            def content(self):
                if '/search/' in self.url:
                    return '<a href="https://www.google.com/maps/place/x/data=!1s0x1:0x%x">x</a>' % min(self.index+1,18)
                trace.append(('detail',self.url))
                return '<h1>Example</h1><span data-item-id="address" aria-label="Адрес: Москва"></span>'
        class Context:
            def new_page(self):
                p=Page();pages.append(p);return p
        class Browser:
            def close(self):pass
        class PW:
            def stop(self):pass
        def factory(*args):
            t=original.__new__(original)
            # Construct normally using the saved class (factory is patched below).
            original.__init__(t)
            t.pw=PW();t.browser=Browser();t.context=Context();t.page=t.context.new_page()
            return t
        original=g.PublicBrowserTransport
        def sleep(delay):sleeps.append(delay);clock[0]+=delay
        with patch.object(g,'PublicBrowserTransport',factory),patch.object(g.time,'monotonic',lambda:clock[0]),patch.object(g.time,'sleep',sleep):
            out=g.Reader().run(dict(city='Шатура',limit=20,budget_seconds=120),lambda e:None,threading.Event())
        self.assertEqual(len(pages),2)
        self.assertEqual(out['progress']['reviewed'],18)
        self.assertLess(next(i for i,e in enumerate(trace) if e[0]=='detail'),next(i for i,e in enumerate(trace) if e[0]=='scroll'))
        self.assertTrue(all(delay>0 for delay in sleeps))
        self.assertTrue(sleeps)
        self.assertTrue('/search/' in pages[1].url)
        self.assertTrue('/place/' in pages[0].url)

    def test_browser_cancel_during_contacts_commits_verdict_before_resume(self):
        import threading,json
        from unittest.mock import patch
        stop=threading.Event();calls=[]
        class Transport:
            def __init__(self,*args):self.search_diagnostics=[]
            def iter_search_batches(self,url):
                yield ''.join('<a href="https://www.google.com/maps/place/x/data=!1s0x1:0x%x">x</a>' % cid for cid in (1,2))
            def get(self,url):
                calls.append(url)
                if '/maps/' in url:
                    cid=url[-1]
                    return '<h1>Example '+cid+'</h1><span data-item-id="address" aria-label="Адрес: Шатура"></span><a data-item-id="authority" href="https://example.org/'+cid+'">site</a>'
                if url.endswith('/1'):stop.set()
                return '<a href="mailto:sales@example.org">Contact</a>'
            def close(self):pass
        settings=dict(city='Шатура',limit=2,rating_enabled=False,reviews_enabled=False,branches_enabled=False,site_enabled=False,email_required=True,contact_filters_version=1)
        with patch.object(g,'PublicBrowserTransport',Transport):
            first=g.Reader().run(settings,lambda e:None,stop)
            self.assertEqual(first['status'],'cancelled')
            self.assertEqual(first['results'][0]['emails'],['sales@example.org'])
            cp=json.loads(json.dumps(first['checkpoint']))
            stop.clear()
            out=g.Reader().run(settings,lambda e:None,stop,resume=cp)
        self.assertEqual(out['status'],'completed')
        self.assertEqual(out['progress']['reviewed'],2)
        self.assertEqual(len(calls),4)
        self.assertEqual(len(set(calls)),4)

    def test_close_releases_dedicated_feed_page(self):
        t=g.PublicBrowserTransport()
        t.search_page=object();t.context=object()
        t.close()
        self.assertIsNone(t.search_page)
        self.assertIsNone(t.context)

    def test_detail_content_browser_error_remains_unavailable(self):
        t=g.PublicBrowserTransport()
        t._navigate=lambda *a,**kw:None
        class Page:
            def content(self):raise RuntimeError('browser closed')
        t.page=Page()
        with self.assertRaises(g.m.p.Unavailable):
            t.get('https://www.google.com/maps/place/x/data=!1s0x1:0x1')

    def test_incremental_feed_continues_past_twelve_scrolls_until_real_stall(self):
        class Page:
            def __init__(self):self.index=0
            def locator(self,selector):return self
            def count(self):return 1
            @property
            def first(self):return self
            def evaluate(self,script):self.index+=1
            def wait_for_timeout(self,ms):pass
            def content(self):return '<a href="https://www.google.com/maps/place/x/data=!1s0x1:0x%x">x</a>' % min(self.index+1,18)
        t=g.PublicBrowserTransport();t.search_page=Page();t._navigate=lambda *a,**kw:None
        batches=list(t.iter_search_batches('https://www.google.com/maps/search/test'))
        self.assertEqual(len(g.parse_search(''.join(batches))),18)
        self.assertEqual(t.search_diagnostics[-1]['reason'],'stalled')
        self.assertGreater(t.search_diagnostics[-1]['scrolls'],12)

    def test_incremental_time_budget_preserves_active_seed_for_resume(self):
        import threading
        from unittest.mock import patch
        class Transport:
            def __init__(self,*args):self.search_diagnostics=[]
            def iter_search_batches(self,url):
                self.search_diagnostics.append(dict(reason='time_budget'))
                yield '<a href="https://www.google.com/maps/place/x/data=!1s0x1:0x1">x</a>'
            def get(self,url):return '<h1>Example</h1><span data-item-id="address" aria-label="Адрес: Москва"></span>'
            def close(self):pass
        with patch.object(g,'PublicBrowserTransport',Transport):
            out=g.Reader().run(dict(city='Шатура',limit=2),lambda e:None,threading.Event())
        self.assertEqual(out['summary']['reason'],'collection_budget')
        self.assertTrue(out['checkpoint']['seeds'])
        self.assertEqual(out['progress']['reviewed'],1)

    def test_incremental_deadline_is_not_reported_as_coverage_limit(self):
        import threading
        from unittest.mock import patch
        now=[0.0]
        class Transport:
            def __init__(self,*args):self.search_diagnostics=[]
            def iter_search_batches(self,url):
                now[0]+=11
                yield '<a href="https://www.google.com/maps/place/x/data=!1s0x1:0x1">x</a>'
            def get(self,url):raise AssertionError('detail after deadline')
            def close(self):pass
        with patch.object(g,'PublicBrowserTransport',Transport),patch.object(g.time,'monotonic',lambda:now[0]):
            out=g.Reader().run(dict(city='Шатура',limit=2,budget_seconds=10),lambda e:None,threading.Event())
        self.assertEqual(out['summary']['reason'],'deadline')
        self.assertTrue(out['checkpoint']['seeds'])
        self.assertEqual(len(out['checkpoint']['pending']),1)
        self.assertEqual(out['progress']['reviewed'],0)

    def test_known_search_rows_are_visible_as_discovered_and_rejected(self):
        import threading
        search=(F/'shatura-search.html').read_text(encoding='utf8')
        keys={r['key'] for r in g.parse_search(search)}
        out=g.Reader(fetch=lambda u:search,local_known=lambda:keys).run(dict(city='Москва',queries=[],limit=2),lambda e:None,threading.Event())
        self.assertEqual(out['progress']['discovered'],len(keys))
        self.assertEqual(out['progress']['reviewed'],len(keys))
        self.assertEqual(out['progress']['candidates'],0)  # historical detail-attempt metric
        self.assertEqual(out['progress']['rejected'],len(keys))
        self.assertEqual(out['summary']['rejection_counts']['already_known'],len(keys))
        self.assertEqual(out['summary']['reason'],'coverage_limit')

    def test_no_niche_uses_category_catalog_and_legacy_checkpoint_resumes(self):
        import threading
        from urllib.parse import unquote,quote
        stop=threading.Event();stop.set();base=dict(city='Москва',queries=[],limit=2)
        reader=g.Reader(fetch=lambda u:'')
        cp=reader.run(base,lambda e:None,stop)['checkpoint']
        self.assertEqual(len(cp['seeds']),4047)
        self.assertFalse(any(unquote(u).split('/search/')[1].startswith(('компании ','организации ','предприятия ','бизнес ')) for u in cp['seeds']))
        cp.pop('discovery_plan')  # This fixture deliberately models a pre-catalog checkpoint.
        for field in ('category_scheduler','seed_order','deferred','exhausted'):cp.pop(field,None)
        cp['seeds']=['https://www.google.com/maps/search/'+quote('организации в городе Москва Россия',safe='')+'/?hl=ru']
        cp['progress'].pop('discovered',None);cp['progress'].pop('reviewed',None)
        resumed=reader.run(base,lambda e:None,stop,resume=cp)
        self.assertEqual(resumed['checkpoint']['seeds'],cp['seeds'])
        self.assertEqual(resumed['status'],'cancelled')

    def test_scroll_collects_later_virtualized_batches_with_bounded_stall(self):
        class Feed:
            def __init__(self,page):self.page=page
            def count(self):return 1
            @property
            def first(self):return self
            def evaluate(self,script):self.page.index+=1
        class Page:
            def __init__(self):self.index=0;self.waits=0
            def locator(self,selector):return Feed(self)
            def content(self):
                cid=min(self.index+1,3)
                return '<a href="https://www.google.com/maps/place/x/data=!1s0x1:0x'+str(cid)+'">x</a>'
            def wait_for_timeout(self,ms):self.waits+=1
        page=Page();t=g.PublicBrowserTransport();t.page=page
        text=t.collect_search(max_scrolls=8)
        self.assertEqual({r['key'] for r in g.parse_search(text)},{'google:1','google:2','google:3'})
        self.assertLessEqual(page.waits,8)
        self.assertEqual(t.search_diagnostics[-1]['reason'],'stalled')
        self.assertEqual(t.search_diagnostics[-1]['unique'],3)
        page.index=0;t.should_stop=lambda:True
        self.assertEqual(len(g.parse_search(t.collect_search())),1)
        self.assertEqual(t.search_diagnostics[-1]['reason'],'interrupted')

    def test_optional_discovery_checkpoint_counters_fail_closed(self):
        import threading
        stop=threading.Event();stop.set();base=dict(city='Москва',limit=2)
        r=g.Reader(fetch=lambda u:'');cp=r.run(base,lambda e:None,stop)['checkpoint']
        for key,value in [('discovered',-1),('reviewed','bad'),('reviewed',True)]:
            with self.subTest(key=key,value=value):
                bad=cp|{'progress':cp['progress']|{key:value}}
                with self.assertRaises(ValueError):r.run(base,lambda e:None,stop,resume=bad)

    def test_parse_public_detail_preserves_unknown_review_count(self):
        seeds=g.parse_search((F/'shatura-search.html').read_text(encoding='utf8'))
        row=g.parse_detail((F/'shatura-detail.html').read_text(encoding='utf8'),seeds[0])
        self.assertEqual(row['name'],'Недорогая-мебель.РФ')
        self.assertIn('Шатура',row['address'])
        self.assertEqual(row['rating'],4.3)
        self.assertIsNone(row['reviews'])
        self.assertTrue(row['key'].startswith('google:'))
        self.assertEqual(row['source'],'google')
        self.assertEqual(row['google_place_id'],row['google_cid'])
        self.assertTrue(row['phones'])
        self.assertFalse(row['whatsapp'])

    def test_furniture_query_does_not_accept_cafe_for_kitchens(self):
        import threading
        search=(F/'shatura-search.html').read_text(encoding='utf8')
        detail=(F/'shatura-detail.html').read_text(encoding='utf8')
        cafe=detail.replace('Недорогая-мебель.РФ','Хинкальная Грузинская кухня')+'<button jsaction="pane.category">Кафе</button>'
        base=dict(city='Шатура',queries=['мебель','кухни','кухни на заказ'],limit=2,rating_enabled=False,reviews_enabled=False,branches_enabled=False,site_enabled=False)
        out=g.Reader(fetch=lambda u:search if '/search/' in u else cafe).run(base,lambda e:None,threading.Event())
        self.assertEqual(out['results'],[])
        self.assertGreater(out['summary']['rejection_counts'].get('category_conflict',0),0)
        out=g.Reader(fetch=lambda u:search if '/search/' in u else detail).run(base,lambda e:None,threading.Event())
        self.assertEqual(len(out['results']),2)
        out=g.Reader(fetch=lambda u:search if '/search/' in u else cafe).run(base|{'queries':['кафе']},lambda e:None,threading.Event())
        self.assertEqual(len(out['results']),2)

    def test_reader_emits_bound_checkpoint_and_resumes_cancelled_queue(self):
        import threading, tempfile
        stop=threading.Event(); events=[]; calls=[]
        search=(F/'shatura-search.html').read_text(encoding='utf8')
        detail=(F/'shatura-detail.html').read_text(encoding='utf8')
        def fetch(url):
            calls.append(url)
            return search if '/search/' in url else detail
        def emit(event):
            events.append(event)
            if len(event.get('results',[]))==1:stop.set()
        settings=dict(city='Шатура',queries=['мебель'],limit=2,rating_enabled=False,reviews_enabled=False,branches_enabled=False,site_enabled=False)
        with tempfile.TemporaryDirectory() as tmp:
            r=g.Reader(fetch=fetch,evidence_dir=Path(tmp))
            out=r.run(settings,emit,stop)
            self.assertEqual(out['status'],'cancelled')
            cp=out['checkpoint']; self.assertEqual(cp['source'],'google')
            self.assertTrue(cp['pending']); self.assertEqual(len(out['results']),1)
            stop.clear()
            out=r.run(settings,lambda e:None,stop,resume=cp)
            self.assertEqual(len(out['results']),2)
            self.assertEqual(out['status'],'completed')
            self.assertEqual(len([u for u in calls if '/search/' in u]),1)
            self.assertTrue(list(Path(tmp).glob('*.json')))
            self.assertTrue(any('checkpoint' in e for e in events))
            with self.assertRaises(ValueError):r.run(settings|{'city':'Москва'},lambda e:None,stop,resume=cp)

    def test_reader_rejects_wrong_city_unknown_metrics_and_unverified_branch_bounds(self):
        import threading
        search=(F/'shatura-search.html').read_text(encoding='utf8'); detail=(F/'shatura-detail.html').read_text(encoding='utf8')
        base=dict(city='Шатура',queries=['мебель'],limit=2,rating_enabled=False,reviews_enabled=False,branches_enabled=False,site_enabled=False)
        cases=[({'city':'Москва'},'outside_city'),({'reviews_enabled':True},'reviews_unknown'),({'rating_enabled':True,'rating_max':4},'rating_filter'),({'branches_enabled':True,'branches_min':2},'branch_count_unverified'),({'branches_enabled':True,'branches_max':1},'branch_count_unverified'),({'hide_networks':True},'branch_count_unverified')]
        for changes,reason in cases:
            with self.subTest(reason=reason,changes=changes):
                out=g.Reader(fetch=lambda u:search if '/search/' in u else detail).run(base|changes,lambda e:None,threading.Event())
                self.assertEqual(out['results'],[])
                self.assertGreater(out['summary']['rejection_counts'].get(reason,0),0)
                self.assertEqual(out['summary']['reason'],'coverage_limit')
        unknown=detail.replace('4,3-звездочные','Нет оценки')
        out=g.Reader(fetch=lambda u:search if '/search/' in u else unknown).run(base|{'rating_enabled':True,'include_unrated':True},lambda e:None,threading.Event())
        self.assertEqual(len(out['results']),2)

    def test_contacts_are_filtered_after_site_enrichment_and_not_inferred(self):
        import threading
        search=(F/'shatura-search.html').read_text(encoding='utf8'); detail=(F/'shatura-detail.html').read_text(encoding='utf8'); calls=[]
        website='<a href="mailto:sales@example.org">Почта</a><a href="https://t.me/furniture_shop">Telegram</a><a href="https://wa.me/79991234567">WA</a><a href="https://vk.com/furniture_shop">VK</a><script><a href="https://t.me/fake_user">Fake</a></script>'
        def fetch(u):
            calls.append(u)
            return search if '/search/' in u else detail if '/maps/place/' in u else website
        base=dict(city='Шатура',queries=[],limit=2,rating_enabled=False,reviews_enabled=False,branches_enabled=False,site_enabled=False,phone_required=True,email_required=True,whatsapp_required=True,telegram_required=True,vk_required=True,message_match='all',contact_filters_version=1)
        out=g.Reader(fetch=fetch).run(base,lambda e:None,threading.Event())
        self.assertEqual(len(out['results']),2)
        self.assertEqual(out['results'][0]['whatsapp'],['https://wa.me/79991234567'])
        self.assertNotIn('https://t.me/fake_user',out['results'][0]['telegram'])
        self.assertTrue(any('/maps/' not in u for u in calls))
        out=g.Reader(fetch=fetch).run(base|{'site_enabled':True,'site_mode':'without'},lambda e:None,threading.Event())
        self.assertFalse(out['results'])
        row=g.parse_detail(detail,g.parse_search(search)[0])
        known={'name:'+g.m.p.norm(row['name'])}
        out=g.Reader(fetch=fetch,local_known=lambda:known).run(base,lambda e:None,threading.Event())
        self.assertEqual(len(out['results']),2)
        known=set(g.m.p.identity(row))-{'name:'+g.m.p.norm(row['name'])}
        out=g.Reader(fetch=fetch,local_known=lambda:known).run(base,lambda e:None,threading.Event())
        self.assertFalse(out['results'])

    def test_block_stops_preserves_queue_and_checkpoint_is_validated(self):
        import threading
        search=(F/'shatura-search.html').read_text(encoding='utf8'); detail=(F/'shatura-detail.html').read_text(encoding='utf8')
        base=dict(city='Шатура',queries=['мебель'],limit=2,rating_enabled=False,reviews_enabled=False,branches_enabled=False,site_enabled=False)
        calls=[]
        def fetch(u):
            calls.append(u)
            return search if '/search/' in u else '<html>Our systems have detected unusual traffic. /sorry/ g-recaptcha</html>'
        out=g.Reader(fetch=fetch).run(base,lambda e:None,threading.Event())
        self.assertEqual(out['status'],'blocked');self.assertEqual(len(calls),2)
        cp=out['checkpoint'];self.assertTrue(cp['pending'])
        for change in ({'source':'yandex'},{'settings':{}},{'pending':[{'key':'google:1','maps_url':'http://127.0.0.1/private'}]},{'results':[{'key':'org:1'}]},{'seeds':['https://evil.example/maps/search/a']},{'reason':'source_exhausted'}):
            with self.subTest(change=change):
                with self.assertRaises(ValueError):g.Reader(fetch=fetch).run(base,lambda e:None,threading.Event(),resume=cp|change)
        stop=threading.Event();stop.set()
        cp=g.Reader(fetch=fetch).run(base,lambda e:None,stop)['checkpoint']
        for q in cp['seeds']:self.assertIn('google.com/maps/search/',q)
        with self.assertRaises(ValueError):g.Reader(fetch=fetch).run(base,lambda e:None,stop,resume=cp|{'pending':'invalid'})

    @unittest.skipUnless(__import__('os').environ.get('GOOGLE_MAPS_LIVE')=='1','explicit public live check only')
    def test_live_reader_two_shatura_addresses_ratings_contacts(self):
        import threading,json
        out=g.Reader(evidence_dir=F/'live-evidence').run(dict(city='Шатура',queries=['мебель'],limit=2,rating_enabled=False,reviews_enabled=False,branches_enabled=False,site_enabled=False),lambda e:None,threading.Event())
        (F/'live-run.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf8')
        self.assertEqual(out['status'],'completed',out['errors'])
        self.assertEqual(len(out['results']),2)
        for row in out['results']:
            self.assertIn('Шатура',row['address']);self.assertIsNotNone(row['rating']);self.assertTrue(row['phones'])
        self.assertEqual(len({r['key'] for r in out['results']}),2)

    def test_public_metrics_phone_and_identity_validation(self):
        seed=g.parse_search((F/'shatura-search.html').read_text(encoding='utf8'))[0]
        text=(F/'shatura-detail.html').read_text(encoding='utf8')
        text=text.replace('</html>','<button jsaction="pane.test.category">Магазин мебели</button><span aria-label="23 отзыва"></span><button data-item-id="phone:tel:+780****0665"></button></html>')
        row=g.parse_detail(text,seed)
        self.assertEqual(row['reviews'],23)
        self.assertEqual(row['phones'],[g.m.p.phone(__import__('re').search(r'phone:tel:(\d+)',text)[1])])
        self.assertEqual(row['categories'],['Магазин мебели'])
        for u in ('http://www.google.com/maps/place/x/data=!1s0x1:0x2','https://user:pass@www.google.com/maps/place/x/data=!1s0x1:0x2','https://www.google.com:8443/maps/place/x/data=!1s0x1:0x2'):
            self.assertEqual(g.parse_search('<a href="'+u+'">x</a>'),[])

    def test_unrated_requires_explicit_public_evidence_not_parser_absence(self):
        import threading
        search=(F/'shatura-search.html').read_text(encoding='utf8'); detail=(F/'shatura-detail.html').read_text(encoding='utf8').replace('4,3-звездочные','unknown')
        base=dict(city='Шатура',limit=2,rating_enabled=True,include_unrated=True,reviews_enabled=False,branches_enabled=False,site_enabled=False)
        out=g.Reader(fetch=lambda u:search if '/search/' in u else detail).run(base,lambda e:None,threading.Event())
        self.assertFalse(out['results'])
        explicit=detail.replace('</html>','<span>Нет отзывов</span></html>')
        out=g.Reader(fetch=lambda u:search if '/search/' in u else explicit).run(base,lambda e:None,threading.Event())
        self.assertEqual(len(out['results']),2);self.assertEqual(out['results'][0]['reviews'],0)

    def test_deadline_preserves_discovered_queue_without_restarting_search(self):
        import threading
        from unittest.mock import patch
        now=[0.0];calls=[]
        def fetch(u):
            calls.append(u);now[0]+=11
            return (F/'shatura-search.html').read_text(encoding='utf8')
        with patch.object(g.time,'monotonic',lambda:now[0]):
            out=g.Reader(fetch=fetch).run(dict(city='Шатура',limit=2,budget_seconds=10),lambda e:None,threading.Event())
        self.assertEqual(out['status'],'partial');self.assertEqual(out['summary']['reason'],'deadline')
        self.assertEqual(len(calls),1);self.assertTrue(out['checkpoint']['pending'])
        expected=g.search_urls(out['checkpoint']['settings'])
        self.assertEqual(calls,[expected[0]])
        self.assertEqual(out['checkpoint']['seeds'],expected[1:])

    def test_enabled_metric_filters_respect_any_and_disabled_thresholds(self):
        import threading
        search=(F/'shatura-search.html').read_text(encoding='utf8')
        detail=(F/'shatura-detail.html').read_text(encoding='utf8').replace('</html>','<span aria-label="23 отзыва"></span></html>')
        base=dict(city='Шатура',limit=2,rating_enabled=True,rating_max=4,reviews_enabled=True,reviews_min=20,branches_enabled=True,branches_min=1,site_enabled=False,weak_match='any')
        out=g.Reader(fetch=lambda u:search if '/search/' in u else detail).run(base,lambda e:None,threading.Event())
        self.assertEqual(len(out['results']),2)
        out=g.Reader(fetch=lambda u:search if '/search/' in u else detail).run(base|{'weak_match':'all'},lambda e:None,threading.Event())
        self.assertFalse(out['results'])

    def test_checkpoint_structure_and_local_dedup_fail_closed(self):
        import threading
        stop=threading.Event();stop.set();base=dict(city='Шатура',limit=2)
        cp=g.Reader(fetch=lambda u:'').run(base,lambda e:None,stop)['checkpoint']
        for change in ({'progress':{}},{'seen':[123]},{'rejection_counts':[]},{'results':'bad'},{'version':2}):
            with self.subTest(change=change):
                with self.assertRaises(ValueError):g.Reader(fetch=lambda u:'').run(base,lambda e:None,stop,resume=cp|change)
        out=g.Reader(fetch=lambda u:self.fail('network before local dedup validation'),local_known=lambda:None).run(base,lambda e:None,threading.Event())
        self.assertEqual(out['status'],'failed');self.assertEqual(out['summary']['reason'],'local_dedup_unavailable')

    def test_detail_uses_selected_card_metrics_not_nearby_recommendations(self):
        seed=g.parse_search((F/'shatura-search.html').read_text(encoding='utf8'))[0]
        text=(F/'shatura-detail.html').read_text(encoding='utf8').replace('</html>','<span aria-label="23 отзыва"></span><section>Nearby <span aria-label="5,0-звездочные"></span><span aria-label="900 отзывов"></span></section></html>')
        row=g.parse_detail(text,seed)
        self.assertEqual(row['rating'],4.3);self.assertEqual(row['reviews'],23)

if __name__=='__main__':unittest.main()
