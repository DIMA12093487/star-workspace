"""Real workspace + scoped HTTP + temporary SQLite. Synthetic senders only."""
import os,tempfile,unittest
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import expect
import test_mailings_cleanup_browser as fixture
from mailing_campaigns import MailingCampaigns
from mailing_campaign_http import MailingCampaignAPI
from test_outbound import OwnTestOutbound

class RepeatTestBrowser(unittest.TestCase):
    stop_server=fixture.MailingsCleanup.stop_server
    open=fixture.MailingsCleanup.open
    def setUp(self):
        fixture.MailingsCleanup.setUp(self)
        self.tmp=tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR'));self.addCleanup(self.tmp.cleanup)
        self.repo=MailingCampaigns(Path(self.tmp.name)/'mailings.sqlite3')
        job='a'*32;key='manual:fixture'
        self.policy=dict(enabled=True,lead_id='lead1',provider='manual',point_key=key,job_id=job,channels={'telegram':'https://t.me/fixture','whatsapp':'https://wa.me/79990000001','email':'fixture@example.test'})
        facts=dict(self.lead['facts'],is_test=True,name='TESTONLY РепуСтар — тест')
        self.lead.update(provider='manual',point_key=key,facts=facts,occurrences=[{'job_id':job}])
        self.sent=[];owner=self
        class Adapters:
            def available(self,channel,account):return dict(ready=account==channel+'1',reason='TESTONLY')
            def send(self,channel,account,endpoint,text,**kwargs):
                assert endpoint==owner.policy['channels'][channel]
                owner.sent.append((channel,account,endpoint,text,kwargs))
                return dict(status='accepted',provider_message_id='fixture-'+str(len(owner.sent)))
        service=OwnTestOutbound(self.repo,lambda:self.policy,lambda _:self.lead,Adapters())
        accounts=lambda:[dict(id=c+'1',provider=c,connected=True,label='TESTONLY '+c) for c in self.policy['channels']]
        self.api=MailingCampaignAPI(self.repo,lambda _:None,account_choices=accounts,test_outbound=service)
        self.p.route('**/leads-workspace.js',lambda r:r.fulfill(path=str(fixture.ROOT/'web/leads-workspace.js'),content_type='application/javascript'))
        def mailings(route):
            req=route.request;data=req.post_data_json if req.method!='GET' else None
            if req.method!='GET':self.writes.append((urlsplit(req.url).path,data))
            code,result=self.api.handle(req.method,req.url,data)
            route.fulfill(status=code,json=result)
        self.p.route('**/api/mailings/**',mailings)

    def test_repeat_same_text_all_channels_reload_replay_and_other_companies_blocked(self):
        p=self.open();own=p.locator('[data-test-company="lead1"]');own.get_by_role('checkbox').check()
        for channel in self.policy['channels']:
            box=p.locator('.mw-compose[data-channel="'+channel+'"]')
            box.locator('[data-account-id="'+channel+'1"]').check()
            box.locator('textarea').fill('TESTONLY same text')
            if channel=='email':box.get_by_label('Тема письма',exact=True).fill('TESTONLY frozen subject')
            for action in range(3):
                box.locator('[data-action=preview]').click()
                expect(box.locator('[data-action=start]')).to_be_enabled()
                # Two DOM clicks in one turn: the disabled button suppresses the second.
                box.locator('[data-action=start]').evaluate('e=>{e.click();e.click()}')
                expect(box.locator('.mw-preview')).to_contain_text('Кампания: accepted')
                expect(box.locator('[data-action=start]')).to_be_disabled()
            p.reload();expect(own.get_by_role('checkbox')).to_be_checked()
        campaigns=[body for path,body in self.writes if path.endswith('/campaigns')]
        self.assertEqual(len(campaigns),9);self.assertEqual(len(self.sent),9)
        self.assertEqual(len({body['idempotency_key'] for body in campaigns}),9)
        self.assertTrue(all(row[4].get('subject')=='TESTONLY frozen subject' for row in self.sent if row[0]=='email'))
        self.assertEqual(self.api.handle('POST','/api/mailings/campaigns',campaigns[-1])[1]['status'],'accepted')
        self.assertEqual(len(self.sent),9)
        p.locator('.lw-row:not([data-test-company]) input[type=checkbox]').first.check()
        box=p.locator('.mw-compose[data-channel=whatsapp]')
        box.locator('[data-action=preview]').click();expect(box.locator('[data-action=start]')).to_be_disabled()
        expect(box.locator('.mw-preview')).to_contain_text('запрещена')
        own.get_by_role('checkbox').uncheck()
        box.locator('[data-action=preview]').click();expect(box.locator('[data-action=start]')).to_be_disabled()
        self.assertEqual(len(self.sent),9)
        self.assertEqual(self.errors,[]);self.assertEqual(self.external,[])

if __name__=='__main__':unittest.main()
