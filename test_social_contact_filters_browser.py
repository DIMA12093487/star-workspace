"""Bounded, offline Chromium fixtures: staged JS/HTML, production CSS, no sockets/server."""
import json
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
STAGE = ROOT / '.staging/social-contact-types/web'
FLAGS = ('telegram', 'telegram-channel', 'vk', 'vk-community')
JOB = dict(id='a'*32, kind='maps', status='completed', created_at='2026-01-02T10:00:00Z', settings=dict(query='TESTONLY', city='Москва', contact_filters_version=2, telegram_channel_required=True, vk_community_required=True, message_match='all'), results=[dict(key='org:900000001', org_id='900000001', name='TESTONLY Channel', address='Москва, Тестовая улица, 1', city='Москва', maps_url='https://yandex.ru/maps/org/900000001/', telegram=['https://t.me/news_test'], vk=['https://vk.com/club123'], facts=dict(social_contact_types={'https://t.me/news_test':'telegram_channel'})), dict(key='org:900000002', org_id='900000002', name='TESTONLY Personal', city='Москва', address='Москва, Тестовая улица, 2', maps_url='https://yandex.ru/maps/org/900000002/', telegram=['https://t.me/person_test'], vk=['https://vk.com/id123'], phones=['+79990000000'], facts=dict(social_contact_types={'https://t.me/person_test':'telegram'})), dict(key='org:900000003', name='TESTONLY Unknown', telegram=['https://t.me/unknown_test'], vk=['https://vk.com/unknown_test'])])

class SocialContactFiltersBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(channel='chrome', headless=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.page = self.browser.new_page(viewport=dict(width=1440,height=1100))
        self.posts, self.errors = [], []
        self.page.on('pageerror', lambda e:self.errors.append(str(e)))
        def route(r):
            path = urlsplit(r.request.url).path
            if r.request.method != 'GET':
                self.posts.append((path,r.request.post_data_json))
                return r.fulfill(status=409,json=dict(error='TESTONLY intercepted write'))
            if path in ('/','/mailings','/yandex','/yandex-maps-parser','/yandex-maps-parser/history'):
                return r.fulfill(body=(STAGE/'simple-parser.html').read_bytes(),content_type='text/html')
            if path.startswith('/api/'):
                data = [JOB] if path == '/api/jobs' else dict(connected=False) if path == '/api/google/auth/status' else dict(items=[],accounts=[],templates=[])
                return r.fulfill(json=data)
            f = STAGE / path.lstrip('/')
            if not f.is_file(): f = ROOT/'web'/path.lstrip('/')
            if f.is_file(): return r.fulfill(body=f.read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css' if path.endswith('.css') else 'font/woff2')
            return r.fulfill(status=404,json={})
        self.page.route('**/*',route)

    def tearDown(self):
        self.page.close()
        self.assertEqual(self.errors,[])

    def mobile(self):
        self.page.set_viewport_size(dict(width=320,height=1100))
        self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth+1'))

    def test_standard_crm_also_offers_four_social_filters(self):
        p=self.page;p.goto('http://social-fixture.test/')
        p.evaluate("""() => {const root=document.createElement('section');root.id='social-crm';document.body.append(root);window.__socialCrm=window.RepustarLeads.mount(document,{root});}""")
        for key in ('telegram','telegram_channel','vk','vk_community'):
            self.assertEqual(p.locator('#social-crm input[name="channels"][value="'+key+'"]').count(),1)
        self.assertEqual(self.posts,[])
        p.evaluate('window.__socialCrm.destroy()')

    def test_search_draft_payload_reset_and_history_controls(self):
        p=self.page;p.goto('http://social-fixture.test/')
        for key in FLAGS:self.assertFalse(p.locator('#'+key+'-required').is_checked())
        self.assertTrue(p.locator('#message-match').is_disabled())
        p.locator('#phone-required').check();self.assertTrue(p.locator('#message-match').is_disabled())
        for key in ('telegram-channel','vk-community'):p.locator('#'+key+'-required').check()
        self.assertFalse(p.locator('#message-match').is_disabled())
        p.locator('#message-match').select_option('all');p.locator('#query').fill('TESTONLY');p.reload()
        for key in ('telegram-channel','vk-community'):self.assertTrue(p.locator('#'+key+'-required').is_checked())
        self.assertEqual(p.locator('#message-match').input_value(),'all')
        p.locator('#start').click();p.wait_for_timeout(150)
        self.assertEqual(len(self.posts),1);settings=self.posts[0][1]['settings']
        self.assertEqual(settings['contact_filters_version'],2)
        for key in ('telegram_channel_required','vk_community_required','phone_required'):self.assertTrue(settings[key])
        p.locator('#reset-filters').click()
        for key in FLAGS:self.assertFalse(p.locator('#'+key+'-required').is_checked())
        self.assertTrue(p.locator('#message-match').is_disabled());self.mobile()
        p.set_viewport_size(dict(width=1440,height=1100))
        p.locator('#view-history').click()
        for key in FLAGS:self.assertFalse(p.locator('#history-'+key+'-required').is_checked())
        p.locator('#history-telegram-channel-required').check()
        self.assertFalse(p.locator('#history-message-match').is_disabled())
        self.assertEqual(p.locator('#all-history-rows .company-name').all_text_contents(),['TESTONLY Channel'])
        p.reload();p.locator('#view-history').click()
        self.assertTrue(p.locator('#history-telegram-channel-required').is_checked())
        p.locator('#history-reset-filters').click()
        for key in FLAGS:self.assertFalse(p.locator('#history-'+key+'-required').is_checked())
        self.assertTrue(p.locator('#history-message-match').is_disabled());self.mobile()

    def test_typed_any_all_and_phone_gate_history_and_mailings(self):
        p=self.page
        for mailing in (False,True):
            p.goto('http://social-fixture.test/mailings' if mailing else 'http://social-fixture.test/')
            if not mailing:p.locator('#view-history').click()
            control=lambda key:p.locator('[name="'+key+'_required"]' if mailing else '#history-'+key.replace('_','-')+'-required')
            match=p.locator('[name="message_match"]' if mailing else '#history-message-match')
            names=lambda:p.locator('.lw-list .lw-company > strong' if mailing else '#all-history-rows .company-name').all_text_contents()
            p.locator('.lw-row' if mailing else '#all-history-rows .company-name').first.wait_for()
            for key in ('telegram','telegram_channel','vk','vk_community','phone'):control(key).uncheck()
            match.select_option('any',force=True) if not match.is_disabled() else None
            control('telegram').check();p.wait_for_timeout(230)
            self.assertEqual(names(),['TESTONLY Personal'])
            control('vk_community').check();match.select_option('any');p.wait_for_timeout(230)
            self.assertEqual(set(names()),{'TESTONLY Personal','TESTONLY Channel'})
            match.select_option('all');p.wait_for_timeout(230);self.assertEqual(names(),[])
            control('telegram').uncheck();control('telegram_channel').check();p.wait_for_timeout(230)
            self.assertEqual(names(),['TESTONLY Channel'])
            control('phone').check();p.wait_for_timeout(230);self.assertEqual(names(),[])
            control('phone').uncheck();p.wait_for_timeout(230);self.assertEqual(names(),['TESTONLY Channel'])
        self.assertEqual(self.posts,[])

    def test_legacy_drafts_do_not_reactivate_social_flags_in_any_surface(self):
        p=self.page;p.goto('http://social-fixture.test/')
        p.evaluate("""() => {
          const flags={telegram_required:true,telegram_channel_required:true,vk_required:true,vk_community_required:true,message_match:'all'};
          localStorage.setItem('repustar.simple.draft.v1',JSON.stringify({...flags,contact_filters_version:1}));
          localStorage.setItem('repustar.simple.history-filters.v1',JSON.stringify(flags));
          localStorage.setItem('repustar.mailings.history-view.v1',JSON.stringify({filters:flags}));
        }""")
        p.reload()
        for key in FLAGS:self.assertFalse(p.locator('#'+key+'-required').is_checked())
        p.locator('#view-history').click()
        for key in FLAGS:self.assertFalse(p.locator('#history-'+key+'-required').is_checked())
        p.goto('http://social-fixture.test/mailings')
        for key in FLAGS:self.assertFalse(p.locator('[name="'+key.replace('-','_')+'_required"]').is_checked())
        self.assertEqual(self.posts,[])

    def test_contacts_explain_unknown_type_and_annotate_known_types(self):
        p=self.page;p.goto('http://social-fixture.test/')
        p.locator('#view-history').click()
        self.assertIn('Telegram-канал',p.locator('#all-history-rows').inner_text())
        self.assertIn('тип не подтверждён',p.locator('#all-history-rows').inner_text())
        p.goto('http://social-fixture.test/mailings')
        p.locator('.lw-list .lw-row').first.wait_for()
        self.assertIn('Telegram-канал',p.locator('.lw-list').inner_text())
        self.assertIn('VK-сообщество',p.locator('.lw-list').inner_text())
        self.assertIn('тип не подтверждён',p.locator('.lw-list').inner_text())
        p.locator('.lw-row[data-point-key="org:900000001"] .mw-open').click()
        self.assertIn('Telegram-канал',p.locator('.lw-inspector').inner_text())
        self.assertIn('VK-сообщество',p.locator('.lw-inspector').inner_text())
        p.get_by_role('button',name='К списку',exact=True).click()
        p.locator('.lw-row[data-point-key="org:900000003"] .mw-open').click()
        self.assertIn('тип не подтверждён',p.locator('.lw-inspector').inner_text())
        self.assertEqual(self.posts,[])

    def test_restore_saved_search_has_typed_flags_without_writes(self):
        p=self.page;p.goto('http://social-fixture.test/')
        p.locator('#view-history').click();p.locator('#all-history-rows .company-name').first.click()
        p.locator('#restore-search-settings').click()
        for key in ('telegram-channel','vk-community'):self.assertTrue(p.locator('#'+key+'-required').is_checked())
        self.assertEqual(p.locator('#message-match').input_value(),'all');self.assertEqual(self.posts,[])

    def test_mailings_typed_filters_reload_reset_and_only_three_composers(self):
        p=self.page;p.goto('http://social-fixture.test/mailings')
        for key in FLAGS:self.assertFalse(p.locator('[name="'+key.replace('-','_')+'_required"]').is_checked())
        match=p.locator('[name="message_match"]');self.assertTrue(match.is_disabled())
        p.locator('[name="phone_required"]').check();self.assertTrue(match.is_disabled())
        p.locator('[name="phone_required"]').uncheck()
        p.locator('[name="telegram_channel_required"]').check();self.assertFalse(match.is_disabled())
        p.locator('[name="vk_community_required"]').check();match.select_option('all')
        p.wait_for_timeout(250)
        self.assertEqual(p.locator('.lw-list .lw-company > strong').all_text_contents(),['TESTONLY Channel'])
        p.reload();self.assertTrue(p.locator('[name="telegram_channel_required"]').is_checked());self.assertEqual(p.locator('[name="message_match"]').input_value(),'all')
        p.get_by_role('button',name='Сбросить фильтры',exact=True).click()
        for key in FLAGS:self.assertFalse(p.locator('[name="'+key.replace('-','_')+'_required"]').is_checked())
        self.assertTrue(p.locator('[name="message_match"]').is_disabled())
        self.assertEqual(p.locator('.mw-compose-grid > section').count(),3)
        self.assertTrue(p.locator('[name="compose_email_subject"]').get_attribute('required') is not None)
        self.mobile();self.assertEqual(self.posts,[])

if __name__ == '__main__':unittest.main()
