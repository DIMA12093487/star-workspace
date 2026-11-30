import tempfile
import unittest
from pathlib import Path
from mailing_campaigns import MailingCampaigns
from mailing_campaign_http import MailingCampaignAPI


class HTTP(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.store = MailingCampaigns(Path(self.tmp.name)/'mailings.db')
        self.jobs = {'j': dict(id='j', kind='maps', created_at='2026-01-01', results=[
            dict(key='p1', emails=['INFO@Example.com'], telegram=['https://t.me/business'], phones=['+79999999999']),
            dict(key='p2', emails=['info@example.com'])])}
        self.meta = dict(company_id='firm', status='new', blocked=False, refused=False)
        self.accounts = [dict(id='a', provider='email', label='Work', phase='connected', connected=True,
                              self_id='own', identity_verified=True, outbound_allowed=False, password='SECRET'),
                         dict(id='t', provider='telegram', connected=True, self_id='own-t', identity_verified=True)]
        self.binding = None
        self.api = MailingCampaignAPI(self.store, self.jobs.get, account_choices=lambda:self.accounts,
                                      lead_metadata=lambda source,key:dict(self.meta),
                                      resolved_binding=lambda *args:self.binding)

    def payload(self, **changes):
        result = dict(channel='email', selection=[dict(job_id='j',key='p1')], account_ids=['a'], text=' hi ')
        result.update(changes); return result

    def request(self, route, body=None, method='POST'):
        return self.api.handle(method, '/api/mailings/'+route, body)

    def test_templates_and_passive_safe_accounts(self):
        status, saved = self.request('templates',dict(channel='email',name='Offer',text=' literal '))
        self.assertEqual(status, 200)
        before = self.store.path.read_bytes()
        status, data = self.request('templates?channel=email',method='GET')
        self.assertEqual(data['items'][0]['text'], ' literal ')
        self.assertEqual(before, self.store.path.read_bytes())
        self.assertEqual(self.request('templates/'+saved['id']+'/use', {})[1]['revision'], 2)
        status, data = self.request('accounts',method='GET')
        self.assertEqual(status, 200); self.assertNotIn('SECRET', str(data))
        self.assertNotIn('self_id', data['items'][0]); self.assertFalse(data['items'][0]['outbound_allowed'])

    def test_delete_template_persists_without_touching_other_channels_or_campaigns(self):
        saved = {c: self.store.save_template(c, 'Keep literal case', ' original ') for c in ('telegram', 'whatsapp', 'email')}
        target = saved['telegram']
        self.store.use_template(target['id'])
        campaign = self.store.reserve('telegram', [dict(job_id='j', key='p1', source='yandex', company_id='firm', recipient='telegram:123', account_id='t')], ' original ', 'archive-delete-test', template=target)
        route = 'templates/' + target['id'] + '/delete'
        before = self.store.path.read_bytes()
        self.assertEqual(self.request(route, method='GET')[0], 404)
        self.assertEqual(self.request(route, {'channel': 'email'})[0], 400)
        self.assertEqual(before, self.store.path.read_bytes())
        self.assertEqual(self.request(route, {}), (200, dict(id=target['id'], deleted=True)))
        reopened = MailingCampaigns(self.store.path)
        self.assertEqual(reopened.list_templates('telegram'), [])
        for c in ('whatsapp', 'email'):
            self.assertEqual(reopened.list_templates(c), [saved[c]])
        self.assertEqual(reopened.campaign(campaign['id']), campaign)
        self.assertTrue(reopened.is_reserved('telegram', 'telegram:123', 'firm'))
        self.assertEqual(self.request(route, {})[0], 404)
        self.assertEqual(self.request('templates/' + target['id'] + '/use', {})[0], 404)

    def test_preview_exact_occurrence_shared_contact_no_writes_denied_start(self):
        before = self.store.path.read_bytes()
        status, data = self.request('preview', self.payload(selection=[dict(job_id='j',key='p1'),dict(job_id='j',key='p2')]))
        self.assertEqual(status, 200); self.assertEqual(data['counts'],dict(selected=2,eligible=1,skipped=1))
        self.assertEqual(data['eligible'][0]['recipient'],'info@example.com')
        self.assertEqual(data['eligible'][0]['job_id'],'j')
        self.assertFalse(data['outbound_allowed']); self.assertEqual(before,self.store.path.read_bytes())
        status, denial = self.request('campaigns',self.payload(idempotency_key='click1'))
        self.assertEqual(status,409); self.assertIn('reason', denial)
        self.assertEqual(before,self.store.path.read_bytes())

    def test_saved_references_only_unknown_and_ambiguous_fail(self):
        for selection in [[dict(job_id='j',key='missing')], [dict(job_id='j',key='p1',email='injected@example.org')], []]:
            self.assertEqual(self.request('preview',self.payload(selection=selection))[0],400)
        self.jobs['j']['results'][0]['accepted']=False
        self.assertEqual(self.request('preview',self.payload())[0],400)
        self.jobs['j']['results'][0]['accepted']=True
        self.jobs['j']['results'].append(dict(self.jobs['j']['results'][0]))
        self.assertEqual(self.request('preview',self.payload())[0],400)

    def test_refusal_private_restrictions_account_ownership_and_missing_metadata(self):
        for patch in [dict(status='declined'),dict(blocked=True),dict(refused=True),dict(profile_restricted=True),dict(private_identity_restricted=True)]:
            original=dict(self.meta); self.meta.update(patch)
            data=self.request('preview',self.payload())[1]
            self.assertEqual(data['counts']['eligible'],0); self.meta=original
        self.assertEqual(self.request('preview',self.payload(account_ids=['not-owned']))[0],400)
        self.accounts[0]['identity_verified']=False
        self.assertEqual(self.request('preview',self.payload())[1]['counts']['eligible'],0)
        self.accounts[0]['identity_verified']=True
        self.api.lead_metadata=None
        self.assertEqual(self.request('preview',self.payload())[1]['counts']['eligible'],0)

    def test_messenger_requires_exact_verified_private_authorized_binding(self):
        payload=self.payload(channel='telegram',account_ids=['t'])
        self.assertEqual(self.request('preview',payload)[1]['counts']['eligible'],0)
        self.binding=dict(provider='telegram',account_id='t',self_id='own-t',endpoint='https://t.me/business',
                          peer_id='123',verified=True,approved=True,private_identity_allowed=True)
        self.assertEqual(self.request('preview',payload)[1]['counts']['eligible'],1)
        for key,value in [('account_id','wrong'),('self_id','wrong'),('private_identity_allowed',False),('verified',False)]:
            original=dict(self.binding); self.binding[key]=value
            self.assertEqual(self.request('preview',payload)[1]['counts']['eligible'],0); self.binding=original
        self.jobs['j']['results'][0].pop('telegram')
        self.assertEqual(self.request('preview',payload)[1]['counts']['eligible'],0)

    def test_persistent_channel_dedup_accounts_cannot_override_send_gate(self):
        self.store.reserve('email',[dict(job_id='older',key='different-branch',source='google',
                           company_id='other-firm',recipient='info@example.com',account_id='old-account')], 'old', 'old-campaign')
        self.assertEqual(self.request('preview',self.payload())[1]['counts']['eligible'],0)
        self.accounts[0]['outbound_allowed']=True
        self.accounts[0]['capabilities']={'send':True}
        before=self.store.path.read_bytes()
        status,data=self.request('campaigns',self.payload(idempotency_key='still-denied'))
        self.assertEqual(status,409); self.assertFalse(data['outbound_allowed'])
        self.assertEqual(before,self.store.path.read_bytes())

    def test_whatsapp_phone_is_not_binding_and_canonical_email_validation(self):
        from mailing_campaign_http import canonical_email
        for value in ['bad@example.com\r\nBcc: victim@example.com','Name <a@example.com>','mailto:a@example.com','a..b@example.com']:
            self.assertIsNone(canonical_email(value))
        self.accounts.append(dict(id='w',provider='whatsapp',connected=True,identity_verified=True,self_id='own-w'))
        payload=self.payload(channel='whatsapp',account_ids=['w'])
        self.assertEqual(self.request('preview',payload)[1]['counts']['eligible'],0)
        self.jobs['j']['results'][0]['whatsapp']=['https://wa.me/79999999999']
        self.assertEqual(self.request('preview',payload)[1]['counts']['eligible'],0)
        self.binding=dict(provider='whatsapp',account_id='w',self_id='own-w',endpoint='https://wa.me/79999999999',
                          peer_id='79999999999@s.whatsapp.net',verified=True,approved=True,private_identity_allowed=True)
        self.assertEqual(self.request('preview',payload)[1]['counts']['eligible'],1)

    def test_template_channel_and_validation_and_failure_sanitization(self):
        t=self.store.save_template('telegram','tg','x')
        self.assertEqual(self.request('preview',self.payload(template_id=t['id']))[0],400)
        for patch in [dict(text=''),dict(text='x'*20001),dict(account_ids=[]),dict(recipient='injected')]:
            self.assertEqual(self.request('preview',self.payload(**patch))[0],400)
        self.api.account_choices=lambda: (_ for _ in ()).throw(RuntimeError('SECRET PATH'))
        status,data=self.request('accounts',method='GET')
        self.assertEqual(status,503); self.assertNotIn('SECRET',str(data))


if __name__=='__main__': unittest.main()
