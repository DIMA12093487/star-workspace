"""Offline subject contract; temporary repositories, no accounts/providers."""
import json
import os
from contextlib import closing
import sqlite3
import tempfile
import unittest
from pathlib import Path
from mailing_campaigns import MailingCampaigns, Conflict

class SubjectRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'mail.sqlite'
        self.repo=MailingCampaigns(self.path)
    def recipient(self):
        return dict(job_id='j',key='p',source='manual',company_id='c',recipient='fixture@example.test',account_id='owned')
    def test_subject_template_lifecycle_and_frozen_campaign(self):
        t=self.repo.save_template('email','Offer','Body',subject='Точная тема')
        self.assertEqual(self.repo.use_template(t['id'])['subject'],'Точная тема')
        c=self.repo.reserve('email',[self.recipient()],'Body','once',template=t,subject=t['subject'])
        self.repo.save_template('email','Offer','Changed',template_id=t['id'],revision=2,subject='Новая тема')
        self.assertEqual(self.repo.campaign(c['id'])['subject'],'Точная тема')
        self.assertEqual(self.repo.claim_next(c['id'],authorize=lambda _:True)['subject'],'Точная тема')
        with self.assertRaises(Conflict):self.repo.reserve('email',[self.recipient()],'Body','once',template=t,subject='Other')
        self.repo.delete_template(t['id'])
        self.assertEqual(self.repo.campaign(c['id'])['items'][0]['subject'],'Точная тема')

    def test_subject_http_validation_and_template_patch(self):
        from mailing_campaign_http import MailingCampaignAPI
        api=MailingCampaignAPI(self.repo,lambda _:None)
        base=dict(channel='email',name='Offer',text='Body',subject='Тема')
        code,t=api.handle('POST','/api/mailings/templates',base)
        self.assertEqual(code,200)
        self.assertEqual(t['subject'],'Тема')
        code,t=api.handle('PATCH','/api/mailings/templates/'+t['id'],dict(base,revision=t['revision'],subject='Updated'))
        self.assertEqual((code,t['subject']),(200,'Updated'))
        for value in (None,1,[],{},'x'*201,'bad\rBcc: victim@example.test','bad\n','bad\x00'):
            with self.subTest(value=value):
                self.assertEqual(api.handle('POST','/api/mailings/templates',dict(base,subject=value))[0],400)
                with self.assertRaises(ValueError):self.repo.reserve('email',[self.recipient()],'Body','invalid',subject=value)
        self.assertEqual(api.handle('POST','/api/mailings/templates',dict(base,subject='x'*200))[0],200)
        for provider in ('telegram','whatsapp'):
            for subject in ('','Nonempty'):
                self.assertEqual(api.handle('POST','/api/mailings/templates',dict(base,channel=provider,subject=subject))[0],400)
        self.assertEqual(api.handle('POST','/api/mailings/templates',dict(base,extra=True))[0],400)

    def test_legacy_sqlite_migration_retains_rows_and_snapshots(self):
        old=Path(self.tmp.name)/'legacy.sqlite'
        with closing(sqlite3.connect(old)) as db, db:
            db.execute('CREATE TABLE mailing_templates(id TEXT PRIMARY KEY, channel TEXT NOT NULL, name TEXT NOT NULL,text TEXT NOT NULL,last_used_at TEXT,revision INTEGER NOT NULL,created_at TEXT NOT NULL)')
            db.execute("INSERT INTO mailing_templates VALUES('legacy','email','Offer','Body',NULL,1,'date')")
        repo=MailingCampaigns(old)
        c=repo.reserve('email',[self.recipient()],'Body','legacy')
        with repo.connection(True) as db:
            snapshot=json.loads(db.execute('SELECT snapshot FROM mailing_campaigns').fetchone()[0]);snapshot.pop('subject');snapshot['items'][0].pop('subject')
            db.execute('UPDATE mailing_campaigns SET snapshot=?',(json.dumps(snapshot),))
            data=json.loads(db.execute('SELECT data FROM mailing_claims').fetchone()[0]);data.pop('subject')
            db.execute('UPDATE mailing_claims SET data=?',(json.dumps(data),))
        repo=MailingCampaigns(old)
        self.assertEqual(repo.get_template('legacy')['subject'],'')
        self.assertEqual(repo.campaign(c['id'])['subject'],'')
        self.assertEqual(repo.claim_next(c['id'],authorize=lambda _:True)['subject'],'')
        with repo.connection() as db:
            col=next(dict(r) for r in db.execute('PRAGMA table_info(mailing_templates)') if r['name']=='subject')
            self.assertEqual((col['type'],col['notnull'],col['dflt_value']),('TEXT',1,"''"))
            self.assertEqual(json.loads(db.execute('SELECT snapshot FROM mailing_campaigns').fetchone()[0]),snapshot)

    def test_legacy_body_only_template_update_preserves_existing_subject(self):
        from mailing_campaign_http import MailingCampaignAPI
        t=self.repo.save_template('email','Offer','Body',subject='Keep')
        t=self.repo.save_template('email','Offer','Changed',template_id=t['id'],revision=t['revision'])
        self.assertEqual(t['subject'],'Keep')
        api=MailingCampaignAPI(self.repo,lambda _:None)
        code,t=api.handle('PATCH','/api/mailings/templates/'+t['id'],dict(channel='email',name='Offer',text='HTTP changed',revision=t['revision']))
        self.assertEqual((code,t['subject']),(200,'Keep'))
        ident=t['id']
        code,error=api.handle('PATCH','/api/mailings/templates/'+ident,dict(channel='email',name='Offer',text='HTTP changed',revision=t['revision'],subject=''))
        self.assertEqual(code,400)
        self.assertEqual(self.repo.get_template(ident)['subject'],'Keep')

class SubjectScopeTests(unittest.TestCase):
    from test_test_outbound import TestOwnOutbound as Fixture
    setUp=Fixture.setUp
    def test_email_subject_frozen_and_dispatched_and_template_mismatch_denied(self):
        from types import SimpleNamespace
        seen=[]
        def send(channel,account,endpoint,text,*,subject):
            seen.append((channel,text,subject));return dict(status='accepted',provider_message_id='mock-id')
        self.service.adapters=SimpleNamespace(available=lambda *a:dict(ready=True),send=send)
        t=self.repo.save_template('email','Offer',self.body['text'],subject='Frozen')
        body=dict(self.body,channel='email',subject='Frozen',template_id=t['id'])
        self.assertEqual(self.service.preview(body)['subject'],'Frozen')
        with self.assertRaises(ValueError):self.service.preview(dict(body,subject='Mismatch'))
        result=self.service.start(dict(body,idempotency_key='subject'))
        self.assertEqual(result['status'],'accepted');self.assertEqual(result['subject'],'Frozen')
        self.assertEqual(seen,[('email',self.body['text'],'Frozen')])
        with self.repo.connection() as db:
            data=json.loads(db.execute('SELECT data FROM mailing_test_claims WHERE campaign_id=?',(result['id'],)).fetchone()[0])
        self.assertEqual((data['subject'],data['provider_message_id']),('Frozen','mock-id'))
        self.assertNotIn('claim_token',data)
        for provider in ('telegram','whatsapp'):
            with self.assertRaises(ValueError):self.service.preview(dict(self.body,channel=provider,subject=''))
        for value in (None,1,'bad\nBcc: x','bad\r','bad\x00','x'*201):
            with self.assertRaises(ValueError):self.service.preview(dict(body,subject=value))
        with self.assertRaises(ValueError):self.service.preview(dict(body,arbitrary='x'))

    def test_dispatcher_subject_and_nonemail_old_four_positional_contract(self):
        from own_test_sender import OwnTestAdapters
        from unittest.mock import patch
        policy=dict(self.policy,account_ids={c:['owned'] for c in self.policy['channels']})
        adapter=OwnTestAdapters(lambda:object(),lambda:policy)
        seen=[]
        class Email:
            def send(self,channel,account,endpoint,text,*,subject):seen.append(subject);return dict(status='accepted')
        class OldShape:
            def send(self,channel,account,endpoint,text):seen.append(channel);return dict(status='accepted')
        with patch.object(adapter,'_adapter',return_value=Email()):
            adapter.send('email','owned',policy['channels']['email'],'Body',subject='Exact')
        for c in ('telegram','whatsapp'):
            with patch.object(adapter,'_adapter',return_value=OldShape()):adapter.send(c,'owned',policy['channels'][c],'Body')
        self.assertEqual(seen,['Exact','telegram','whatsapp'])

class GeneralSubjectPreviewTests(unittest.TestCase):
    from test_mailing_campaign_http import HTTP as Fixture
    setUp=Fixture.setUp
    payload=Fixture.payload
    request=Fixture.request
    def test_general_email_preview_freezes_subject_without_granting_sending(self):
        code,data=self.request('preview',self.payload(subject='Exact'))
        self.assertEqual(code,200);self.assertEqual(data['subject'],'Exact');self.assertFalse(data['outbound_allowed'])
        for value in (None,123,'bad\r','bad\n','bad\x00','x'*201):
            self.assertEqual(self.request('preview',self.payload(subject=value))[0],400)
        self.assertEqual(self.request('preview',self.payload(channel='telegram',subject=''))[0],400)

class SubjectSMTPTests(unittest.TestCase):
    from test_own_test_tg_email import AdapterTests as Fixture
    setUp=Fixture.setUp
    adapter=Fixture.adapter
    file=Fixture.file
    def test_mock_smtp_uses_explicit_subject_and_refuses_blank(self):
        from test_own_test_tg_email import IDENT,APPROVED
        from unittest.mock import patch

        self.file('email','credentials.dpapi');adapter=self.adapter();messages=[]
        class SMTP:
            def __init__(self,*a,**k):pass
            def ehlo(self):pass
            def login(self,*a):pass
            def send_message(self,message,**k):messages.append(message);return {}
            def close(self):pass
        for value in ('Точная тема',):
            config=dict(email=APPROVED['email'],password='OFFLINE',imap_host='imap.example.org',imap_port=993,smtp_host='smtp.example.org',smtp_port=465)
            with patch('account_credentials.CredentialStore.load',return_value=config),patch('account_email_transport.PinnedSMTPSSL',SMTP),patch('socket.create_connection',side_effect=AssertionError('network')):
                self.assertEqual(adapter.send('email',IDENT,APPROVED['email'],'Body',subject=value)['status'],'accepted')
            self.assertEqual(str(messages[-1]['Subject']),value)
        with patch('account_credentials.CredentialStore.load',side_effect=AssertionError('decrypt')):
            for value in ('','   ',None,1,'bad\nBcc: x','bad\r','bad\x00','x'*201):
                with self.assertRaises(ValueError):adapter.send('email',IDENT,APPROVED['email'],'Body',subject=value)
            with self.assertRaises(ValueError):adapter.send('telegram',IDENT,APPROVED['telegram'],'Body',subject='x')

if __name__=='__main__':unittest.main()
