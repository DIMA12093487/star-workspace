"""Explicit synthetic own-company fixture, live assets, isolated loopback only."""
import unittest
from pathlib import Path
from playwright.sync_api import expect
from test_mailings_cleanup_browser import MailingsCleanup, ROOT

class ManualTestCompany(unittest.TestCase):
    stop_server = MailingsCleanup.stop_server
    def setUp(self):
        MailingsCleanup.setUp(self)
        self.lead.update(provider='manual',point_key='manual:test-company',facts={
            'name':'TESTONLY РепуСтар — тест','is_test':True,'contact_name':'repustar',
            'emails':['fixture@example.test'],'telegram':['https://t.me/testonly_fixture'],
            'whatsapp':['https://wa.me/79990000001']})
        self.lead['channels']={c:self.lead['facts'][k] for c,k in [('email','emails'),('telegram','telegram'),('whatsapp','whatsapp')]}
        self.p.route('**/leads-workspace.js',lambda r:r.fulfill(path=str(ROOT/'web/leads-workspace.js'),content_type='application/javascript'))
    def test_own_test_card_opens_without_send_or_import(self):
        self.p.goto(self.url+'#/mailings')
        card=self.p.locator('[data-test-company="lead1"]')
        expect(card).to_be_visible()
        self.assertIn('lw-row',card.get_attribute('class'))
        for value in ['TESTONLY РепуСтар — тест','fixture@example.test']:
            expect(card).to_contain_text(value)
        for href in ['https://t.me/testonly_fixture','https://wa.me/79990000001']:
            self.assertEqual(card.locator('a[href="'+href+'"]').count(),1)
        checkbox=card.get_by_role('checkbox')
        checkbox.check()
        expect(checkbox).to_be_checked()
        self.assertFalse(self.p.locator('.lw-focused').count())
        saved=self.p.evaluate('JSON.parse(localStorage.getItem("repustar.mailings.compose.v2"))')
        self.assertTrue(any(item['key']=='manual:test-company' for item in saved['selection']))
        self.p.route('**/mailings',lambda r:r.fulfill(path=str(ROOT/'web/simple-parser.html'),content_type='text/html'))
        self.p.reload()
        expect(card.get_by_role('checkbox')).to_be_checked()
        for width in (1440,390,320):
            self.p.set_viewport_size({'width':width,'height':1100})
            self.assertTrue(self.p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
        card.get_by_role('button',name='Открыть компанию').click()
        expect(self.p.locator('.lw-conversation h2')).to_contain_text('TESTONLY РепуСтар')
        self.assertEqual(self.writes,[])
        self.assertEqual(self.external,[])
        self.assertEqual(self.errors,[])

    def test_test_only_capability_enables_owned_account_without_global_send(self):
        import json
        self.p.route('**/api/mailings/accounts',lambda r:r.fulfill(json={'items':[{'id':'whatsapp1','provider':'whatsapp','label':'TESTONLY sender','connected':False,'outbound_allowed':False,'test_outbound_ready':True}],'outbound_allowed':False}))
        previews=[]
        def preview(route):
            payload=route.request.post_data_json;previews.append(payload)
            route.fulfill(json={'counts':{'selected':1,'eligible':1,'skipped':0},'eligible':[],'skipped':[],'outbound_allowed':True,'test_only':True,'reason':'Только РепуСтар — тест'})
        self.p.route('**/api/mailings/preview',preview)
        self.p.goto(self.url+'#/mailings')
        panel=self.p.locator('.mw-compose[data-channel="whatsapp"]')
        expect(panel).to_contain_text('только РепуСтар — тест')
        account=panel.locator('input[data-account-id="whatsapp1"]')
        expect(account).to_be_enabled();account.check()
        self.p.locator('[data-test-company="lead1"]').get_by_role('checkbox').check()
        panel.locator('textarea').fill('TESTONLY synthetic message')
        panel.locator('[data-action=preview]').click()
        expect(panel.locator('[data-action=start]')).to_be_enabled()
        self.assertEqual(len(previews),1)
        self.assertEqual(previews[0]['selection'],[{'job_id':'a'*32,'key':'manual:test-company'}])
        self.p.locator('[data-action=select-all-companies]').click()
        expect(panel.locator('[data-action=start]')).to_be_disabled()
        self.assertEqual(self.writes,[])
        self.assertEqual(self.errors,[])

if __name__=='__main__':unittest.main()
