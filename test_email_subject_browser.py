"""Isolated real browser + real template HTTP contract, temporary DB, no providers."""
import os
import tempfile
import unittest
from pathlib import Path
from playwright.sync_api import expect
import test_mailings_cleanup_browser as fixture
ROOT=fixture.ROOT
from mailing_campaigns import MailingCampaigns
from mailing_campaign_http import MailingCampaignAPI

class SubjectBrowser(unittest.TestCase):
    stop_server=fixture.MailingsCleanup.stop_server
    open=fixture.MailingsCleanup.open
    def setUp(self):
        fixture.MailingsCleanup.setUp(self)
        self.tmp=tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR'));self.addCleanup(self.tmp.cleanup)
        self.repo=MailingCampaigns(Path(self.tmp.name)/'mail.sqlite')
        api=MailingCampaignAPI(self.repo,lambda _:None)
        self.p.route('**/leads-workspace.js',lambda r:r.fulfill(path=str(ROOT/'web/leads-workspace.js'),content_type='application/javascript'))
        def templates(route):
            request=route.request;payload=request.post_data_json if request.method!='GET' else None
            if request.method!='GET':self.writes.append((request.url,payload))
            code,data=api.handle(request.method,request.url,payload);route.fulfill(status=code,json=data)
        self.p.route('**/api/mailings/templates**',templates)
        self.p.route('**/api/mailings/templates/**',templates)
    def test_subject_save_select_reload_delete_and_legacy_draft(self):
        p=self.open();box=p.locator('.mw-compose[data-channel="email"]');subject=box.get_by_label('Тема письма',exact=True)
        expect(subject).to_have_count(1)
        self.assertEqual(p.get_by_label('Тема письма',exact=True).count(),1)
        self.assertEqual(subject.get_attribute('maxlength'),'200')
        self.assertLess(subject.bounding_box()['y'],box.locator('textarea').bounding_box()['y'])
        self.assertEqual(subject.get_attribute('placeholder'),'Укажите тему письма')
        self.assertEqual(subject.input_value(),'')
        box.locator('textarea').fill('Body');box.locator('[name=template_name]').fill('No subject')
        box.locator('[data-action=save-template]').click()
        expect(box).to_contain_text('Укажите тему письма')
        self.assertEqual(self.writes,[])
        subject.fill('Точная тема');box.locator('textarea').fill('Сохранённый текст');box.locator('[name=template_name]').fill('Offer')
        box.locator('[data-action=save-template]').click();box.locator('[data-template-id]').wait_for()
        self.assertEqual(self.writes[-1][1]['subject'],'Точная тема')
        self.assertEqual(self.repo.list_templates('email')[0]['subject'],'Точная тема')
        subject.fill('Other');box.locator('textarea').fill('Other');box.locator('[data-template-id]').click()
        expect(subject).to_have_value('Точная тема');expect(box.locator('textarea')).to_have_value('Сохранённый текст')
        p.reload();expect(subject).to_have_value('Точная тема');expect(box.locator('textarea')).to_have_value('Сохранённый текст')
        self.assertEqual(p.locator('.mw-compose[data-channel=telegram] textarea').input_value(),'')
        p.once('dialog',lambda d:d.accept());box.get_by_role('button',name='Удалить шаблон Offer',exact=True).click()
        expect(box.locator('[data-template-id]')).to_have_count(0);expect(subject).to_have_value('Точная тема');expect(box.locator('textarea')).to_have_value('Сохранённый текст')
        self.repo.save_template('email','Legacy','Legacy body')
        p.reload();box.locator('[data-template-id]').click();expect(subject).to_have_value('');expect(box.locator('textarea')).to_have_value('Legacy body')
        p.evaluate("localStorage.setItem('repustar.mailings.compose.v2',JSON.stringify({drafts:{email:'Old draft',telegram:'Keep TG'},accounts:{}}))")
        p.reload();expect(subject).to_have_value('');expect(box.locator('textarea')).to_have_value('Old draft')
        self.assertEqual(p.locator('.mw-compose[data-channel=telegram] textarea').input_value(),'Keep TG')
        self.assertEqual(self.errors,[]);self.assertEqual(self.external,[])
    def test_subject_edit_and_frozen_preview_mismatch_reset_start(self):
        p=self.open();box=p.locator('.mw-compose[data-channel=email]');subject=box.get_by_label('Тема письма',exact=True)
        subject.fill('Before');box.locator('textarea').fill('Body');p.locator('.mw-select').first.check();box.locator('[data-account-id]').first.check()
        held=[];p.route('**/api/mailings/preview',lambda r:held.append(r))
        preview=box.locator('[data-action=preview]');start=box.locator('[data-action=start]')
        response=dict(eligible=[],skipped=[],counts=dict(selected=1,eligible=1,skipped=0),outbound_allowed=True)
        preview.click();p.wait_for_timeout(80);self.assertEqual(held[-1].request.post_data_json['subject'],'Before')
        subject.fill('After');held.pop().fulfill(json=response);p.wait_for_timeout(80);expect(start).to_be_disabled()
        preview.click();p.wait_for_timeout(80);held.pop().fulfill(json=response);expect(start).to_be_enabled()
        subject.fill('User edit');expect(start).to_be_disabled()
        preview.click();p.wait_for_timeout(80);held.pop().fulfill(json=response);expect(start).to_be_enabled()
        subject.evaluate("e=>e.value='Silent mismatch'");start.click();expect(start).to_be_disabled()
        self.assertFalse(any('/campaigns' in path for path,_ in self.writes))
        self.assertEqual(self.errors,[]);self.assertEqual(self.external,[])

if __name__=='__main__':unittest.main()
