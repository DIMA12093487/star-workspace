import unittest,tempfile
from pathlib import Path
from unittest.mock import patch
from mailing_campaigns import MailingCampaigns
from mailing_campaign_http import MailingCampaignAPI
import test_test_outbound as scoped
import test_own_test_tg_email as smtp

class RequiredTemplateSubject(unittest.TestCase):
 def test_new_email_template_requires_explicit_nonblank_subject(self):
  with tempfile.TemporaryDirectory() as folder:
   repo=MailingCampaigns(Path(folder)/'db.sqlite');api=MailingCampaignAPI(repo,lambda _:None)
   base=dict(channel='email',name='TESTONLY',text='Body')
   for value in (None,'','   '):
    body=dict(base) if value is None else dict(base,subject=value)
    self.assertEqual(api.handle('POST','/api/mailings/templates',body)[0],400)
   self.assertEqual(repo.list_templates('email'),[])
   code,result=api.handle('POST','/api/mailings/templates',dict(base,subject='Указанная тема'))
   self.assertEqual((code,result['subject']),(200,'Указанная тема'))

class RequiredScopedSubject(unittest.TestCase):
 setUp=scoped.TestOwnOutbound.setUp
 def test_missing_subject_refused_before_claim_or_provider(self):
  for value in (None,'','   '):
   body=dict(self.body,channel='email',idempotency_key='no-subject')
   if value is not None:body['subject']=value
   with self.assertRaises(ValueError):self.service.preview(body)
   with self.assertRaises(ValueError):self.service.start(body)
  self.assertEqual(self.sent,[])
  with self.repo.connection() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM mailing_test_claims').fetchone()[0],0)

class RequiredSMTPSubject(unittest.TestCase):
 setUp=smtp.AdapterTests.setUp
 adapter=smtp.AdapterTests.adapter
 def test_missing_subject_refused_before_decrypt_or_network(self):
  adapter=self.adapter()
  with patch('account_credentials.CredentialStore.load',side_effect=AssertionError('decrypt')):
   for value in ('','   '):
    with self.assertRaisesRegex(ValueError,'Укажите тему письма'):adapter.send('email',smtp.IDENT,smtp.APPROVED['email'],'Body',subject=value)
if __name__=='__main__':unittest.main()
