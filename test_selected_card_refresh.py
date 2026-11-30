import json
from contextlib import closing
from test_selected_contact_refresh import SelectedRefreshTests

class SelectedCardRefreshTests(SelectedRefreshTests):
    def test_unchanged_and_all_fetches_unavailable_are_not_updated(self):
        row={k:v for k,v in self.row.items() if v != []}
        self.store.update(self.job['id'],dict(results=[row]))
        for unavailable in (False, True):
            with self.subTest(unavailable=unavailable):
                def fetch(url):
                    if unavailable:raise OSError('offline fixture')
                    return '<html>ok</html>'
                self.manager.contact_refresh.fetch=fetch
                self.manager.contact_refresh.start(dict(kind='maps',keys=['org:1']))
                self.manager.contact_refresh.thread.join()
                op=self.manager.contact_refresh.latest()
                self.assertEqual(op['status'],'completed')
                self.assertEqual(op['processed'],1)
                self.assertEqual(op['updated'],0)
                if unavailable:self.assertEqual(op['unavailable'],1)

    def test_legacy_source_prefix_projection_and_tagged_wrong_source_denied(self):
        import sqlite3
        from social_contact_overlay import apply_saved_social_contacts
        path=self.manager.contact_refresh.path
        with closing(sqlite3.connect(path)) as db,db:
            db.execute('CREATE TABLE company_patches(key TEXT PRIMARY KEY,data TEXT NOT NULL)')
            for key in ('google:123','2gis:123','org:123'):
                db.execute('INSERT INTO company_patches VALUES(?,?)',(key,json.dumps({'rating':2.2})))
        for key,sources in (('google:123',('google','google_maps')),('2gis:123',('2gis','dgis')),('org:123',('yandex','maps'))):
            for source in sources:
                with self.subTest(key=key,source=source):
                    row=dict(self.row,key=key,source=source,rating=4.8)
                    self.assertEqual(apply_saved_social_contacts(row,self.tmp.name)['rating'],2.2)
        for key,source in (('org:123','google'),('org:123','2gis'),('google:123','2gis'),('2gis:123','google'),('google:invalid','google')):
            with self.subTest(isolation=(key,source)):
                with closing(sqlite3.connect(path)) as db,db:
                    db.execute('INSERT OR REPLACE INTO company_patches VALUES(?,?)',(key,json.dumps({'rating':2.2})))
                self.assertEqual(apply_saved_social_contacts(dict(self.row,key=key,source=source,rating=4.8),self.tmp.name)['rating'],4.8)
        with closing(sqlite3.connect(path)) as db,db:
            for key in ('google:123','2gis:123'):
                db.execute('UPDATE company_patches SET data=? WHERE key=?',(json.dumps({'rating':2.2,'_source_kind':'maps'}),key))
        for key,source in (('google:123','google'),('2gis:123','2gis')):
            self.assertEqual(apply_saved_social_contacts(dict(self.row,key=key,source=source,rating=4.8),self.tmp.name)['rating'],4.8)

    def test_chain_detail_counts_only_saved_chain_city_and_replaces_stale_exact(self):
        from selected_card_refresh import refresh
        card='https://yandex.ru/maps/org/1/'
        chain='https://yandex.ru/maps/chain/fixture/99/'
        row=dict(self.row,maps_url=card,chain_id='99',city='Москва',branch_evidence=[],network_count_evidence={'exact_city_count':77})
        def business(i,city,chain_id='99'):
            return dict(id=str(i),title='Fixture',fullAddress=city+', улица '+str(i),ratingData=dict(ratingValue=3.4,reviewCount=4),chain={'id':chain_id,'url':chain},status='open')
        selected=business(1,'Москва');selected['ratingData']={'ratingValue':2.1,'reviewCount':55}
        pages={card:'<script>'+json.dumps(selected)+'</script>',chain:'<script>'+json.dumps([business(1,'Москва'),business(2,'Москва'),business(3,'Казань'),business(4,'Москва','88')])+'</script>'}
        calls=[]
        refresh(row,'maps',lambda url:(calls.append(url) or pages[url]))
        self.assertEqual(calls,[card,chain])
        self.assertEqual(row['branches_min'],2)
        self.assertFalse(row['branches_exact'])
        self.assertIsNone(row['network_count_evidence']['exact_city_count'])
        self.assertEqual({b['org_id'] for b in row['branch_evidence']},{'1','2'})
        self.assertEqual(next(b for b in row['branch_evidence'] if b['org_id']=='1')['rating'],2.1)

    def test_partial_count_clears_top_level_in_projected_card(self):
        card='https://yandex.ru/maps/org/1/'
        chain='https://yandex.ru/maps/chain/fixture/99/'
        row=dict(self.row,maps_url=card,chain_id='99',city='Москва',exact_city_count=77)
        def business(i):
            return dict(id=str(i),title='Fixture',fullAddress='Москва, улица '+str(i),ratingData=dict(ratingValue=3.4,reviewCount=4),chain={'id':'99','url':chain},status='open')
        self.store.update(self.job['id'],dict(results=[row]))
        self.manager.contact_refresh.fetch=lambda u: '<script>'+json.dumps(business(1) if u==card else [business(1),business(2)])+'</script>' if u in (card,chain) else '<html>ok</html>'
        self.manager.contact_refresh.start(dict(kind='maps',keys=['org:1']))
        self.manager.contact_refresh.thread.join()
        result=self.request('/api/jobs')[1][0]['results'][0]
        self.assertEqual(result['branches_min'],2)
        self.assertIsNone(result['exact_city_count'])

    def test_maps_phone_survives_unavailable_website(self):
        card='https://yandex.ru/maps/org/1/'
        row=dict(self.row,maps_url=card)
        self.store.update(self.job['id'],dict(results=[row]))
        raw=dict(id='1',title='Fixture',fullAddress='Москва, улица 1',ratingData={'ratingValue':3.2,'reviewCount':8},phones=[{'number':'+7 (999) 123-45-67'}],urls=['https://t.me/freshfixture'],status='open')
        def fetch(u):
            if u==card:return '<script>'+json.dumps(raw)+'</script>'
            raise OSError('offline fixture')
        self.manager.contact_refresh.fetch=fetch
        self.manager.contact_refresh.start(dict(kind='maps',keys=['org:1']))
        self.manager.contact_refresh.thread.join()
        result=self.request('/api/jobs')[1][0]['results'][0]
        import maps_reader as m
        self.assertIn(m.p.phone('+7 (999) 123-45-67'),result['phones'])
        self.assertIn('https://t.me/freshfixture',result['telegram'])
        self.assertEqual(result['whatsapp'],[])

    def test_fresh_metrics_persist_when_contact_drain_raises(self):
        from unittest.mock import patch
        card='https://yandex.ru/maps/org/1/'
        row=dict(self.row,maps_url=card,rating=4.9)
        self.store.update(self.job['id'],dict(results=[row]))
        self.manager.contact_refresh.fetch=lambda u:'<script>'+json.dumps(dict(id='1',title='Fixture',fullAddress='Москва, улица 1',ratingData={'ratingValue':2.3,'reviewCount':8}))+'</script>'
        def broken_drain(row,**kwargs):
            row['emails']=['partial@example.org']
            raise OSError('offline fixture')
        with patch('contact_preparation.drain_contacts',side_effect=broken_drain):
            self.manager.contact_refresh.start(dict(kind='maps',keys=['org:1']))
            self.manager.contact_refresh.thread.join()
        result=self.request('/api/jobs')[1][0]['results'][0]
        self.assertEqual(result['rating'],2.3)
        self.assertEqual(result['emails'],row['emails'])
        self.assertEqual(self.manager.contact_refresh.latest()['unavailable'],1)

    def test_projection_preserves_dependent_manual_locks(self):
        from selected_card_refresh import project,refresh
        target=dict(rating=4.4,reviews=12,manual_fields=['rating','reviews'],branch_evidence=[dict(org_id='1',rating=4.4,reviews=12)])
        project(target,dict(rating=2.1,reviews=55,branch_evidence=[dict(org_id='1',rating=2.1,reviews=55)]))
        self.assertEqual(target['branch_evidence'][0]['rating'],4.4)
        self.assertEqual(target['branch_evidence'][0]['reviews'],12)
        card='https://yandex.ru/maps/org/1/';chain='https://yandex.ru/maps/chain/fixture/99/'
        raw=dict(id='1',title='Fixture',fullAddress='Москва, улица 1',ratingData={'ratingValue':2.1,'reviewCount':55},chain={'id':'99','url':chain})
        for lock in ('exact_city_count','branch_scope'):
            row=dict(self.row,maps_url=card,city='Москва',chain_id='99',exact_city_count=77,branches_min=77,branch_scope='city',manual_fields=[lock])
            calls=[]
            refresh(row,'maps',lambda u:(calls.append(u) or '<script>'+json.dumps(raw)+'</script>'))
            self.assertEqual(calls,[card])
            self.assertEqual(row['exact_city_count'],77)
            self.assertEqual(row['branches_min'],77)

    def test_yandex_alias_reads_saved_maps_patch(self):
        import sqlite3
        from social_contact_overlay import apply_saved_social_contacts
        path=self.manager.contact_refresh.path
        with closing(sqlite3.connect(path)) as db,db:
            db.execute('CREATE TABLE company_patches(key TEXT PRIMARY KEY,data TEXT NOT NULL)')
            db.execute('INSERT INTO company_patches VALUES(?,?)',('maps:org:1',json.dumps({'rating':2.2,'_source_kind':'maps'})))
        self.assertEqual(apply_saved_social_contacts(dict(self.row,source='yandex',rating=4.8),self.tmp.name)['rating'],2.2)

    def test_failure_copy_names_card(self):
        def fetch(u):raise RuntimeError('fixture failure')
        self.manager.contact_refresh.fetch=fetch
        with self.assertLogs(level='ERROR'):
            self.manager.contact_refresh.start(dict(kind='maps',keys=['org:1']))
            self.manager.contact_refresh.thread.join()
        self.assertEqual(self.manager.contact_refresh.latest()['error'],'Не удалось обновить карточки')

    def test_company_patch_source_collision_is_isolated(self):
        import sqlite3
        from social_contact_overlay import apply_saved_social_contacts
        path=self.manager.contact_refresh.path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('CREATE TABLE company_patches(key TEXT PRIMARY KEY,data TEXT NOT NULL)')
            db.execute('INSERT INTO company_patches VALUES(?,?)',('org:1',json.dumps({'rating':2.2,'_source_kind':'maps'})))
        google=dict(self.row,source='google',rating=4.8)
        self.assertEqual(apply_saved_social_contacts(google,self.tmp.name)['rating'],4.8)

    def test_missing_metrics_mismatched_identity_and_manual_locks_preserved(self):
        from selected_card_refresh import refresh
        card='https://yandex.ru/maps/org/1/'
        row=dict(self.row,maps_url=card,rating=4.4,reviews=12,source='google')
        calls=[]
        refresh(row,'maps',lambda u:(calls.append(u) or ''))
        self.assertEqual(calls,[])
        row.pop('source')
        row.update(manual_fields=['rating','site','branches_min','branch_evidence'],chain_id='99',city='Москва',branches_min=8,branch_evidence=[{'org_id':'1','rating':4.4}])
        chain='https://yandex.ru/maps/chain/fixture/99/'
        raw=dict(id='1',fullAddress='Москва, улица 1',title='Fixture',status='open',chain={'id':'99','url':chain},ratingData={'ratingValue':3.3,'reviewCount':18},url='https://new.example/')
        refresh(row,'maps',lambda u:'<script>'+json.dumps(raw)+'</script>')
        self.assertEqual(row['rating'],4.4)
        self.assertEqual(row['branches_min'],8)
        self.assertEqual(row['branch_evidence'],[{'org_id':'1','rating':4.4}])
        self.assertEqual(row['site'],self.row['site'])

    def test_provider_detail_readers_and_manual_website_lock(self):
        from selected_card_refresh import refresh
        import dgis_reader as d
        from test_dgis_reader import synthetic_detail
        url='https://2gis.ru/moscow/firm/123'
        seed=d.firm(url)
        row=dict(seed,site='https://manual.example/',manual_fields=['site'],rating=1.1,reviews=2)
        html=synthetic_detail('123',rating='4.6',reviews='28').replace('</div></div>','<a href="https://new.example/">Сайт</a></div></div>')
        refresh(row,'dgis',lambda u:html)
        self.assertEqual(row['rating'],4.6)
        self.assertEqual(row['reviews'],28)
        self.assertEqual(row['site'],'https://manual.example/')
        google='https://www.google.com/maps?cid=123'
        row=dict(key='google:123',source='google',maps_url=google,rating=4.5,reviews=10)
        html='<link rel="canonical" href="'+google+'"><h1>Fixture</h1><span aria-label="3.2 stars"></span><span aria-label="0 reviews"></span>'
        refresh(row,'google_maps',lambda u:html)
        self.assertEqual(row['rating'],3.2)
        self.assertEqual(row['reviews'],0)

    def test_current_card_site_before_contacts_and_persistent_metrics(self):
        card='https://yandex.ru/maps/org/1/'
        row=dict(self.row,maps_url=card,rating=4.9,reviews=10,site_present=False)
        self.store.update(self.job['id'],dict(results=[row]))
        calls=[]
        def fetch(url):
            calls.append(url)
            if url==card:return '<script>'+json.dumps(dict(id='1',title='Changed name ignored',fullAddress='Москва, Ленина 1',ratingData=dict(ratingValue=3.7,reviewCount=42),url='https://new.example/',status='open'))+'</script>'
            return '<a href="mailto:fresh@new.example">Email</a>'
        self.manager.contact_refresh.fetch=fetch
        self.assertEqual(self.request('/api/contact-refresh',dict(kind='maps',keys=['org:1']))[0],202)
        self.assertEqual(self.wait()['status'],'completed');self.manager.contact_refresh.thread.join()
        result=self.request('/api/jobs')[1][0]['results'][0]
        self.assertEqual(result['rating'],3.7)
        self.assertEqual(result['reviews'],42)
        self.assertEqual(result['site'],'https://new.example/')
        self.assertTrue(result['site_present'])
        self.assertEqual(calls,[card,'https://new.example/'])
        self.assertEqual(result['name'],row['name'])
        self.assertIn('old@example.org',result['emails'])
        def unavailable(url):
            import maps_reader as m
            raise m.p.Unavailable('offline')
        self.manager.contact_refresh.fetch=unavailable
        self.request('/api/contact-refresh',dict(kind='maps',keys=['org:1']))
        self.wait();self.manager.contact_refresh.thread.join()
        repeated=self.request('/api/jobs')[1][0]['results'][0]
        self.assertEqual(repeated['rating'],3.7)
        self.assertEqual(repeated['site'],'https://new.example/')
