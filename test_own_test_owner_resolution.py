"""An explicit local owner resolution is not an accepted provider receipt."""
import unittest,json
import test_test_outbound as fixture

class OwnerResolution(unittest.TestCase):
 setUp=fixture.TestOwnOutbound.setUp
 def test_explicit_owner_resolution_allows_only_new_action_preserves_unknown_history(self):
  def uncertain(*args):raise TimeoutError('Synthetic unknown')
  original=self.service.adapters.send;self.service.adapters.send=uncertain
  old=dict(self.body,idempotency_key='old-unknown')
  result=self.service.start(old);self.assertEqual(result['status'],'unknown')
  with self.repo.connection(True) as db:
   row=db.execute('SELECT id,data FROM mailing_test_claims').fetchone();data=json.loads(row['data'])
   data['manual_resolution']={'kind':'owner_authorized_new_test','previous_status':'quarantined','scope':'exact_own_test'}
   db.execute('UPDATE mailing_test_claims SET status=?,data=? WHERE id=?',('retry_authorized',json.dumps(data),row['id']))
  self.service.adapters.send=original
  self.assertTrue(self.service.preview(self.body)['outbound_allowed'])
  self.assertEqual(self.service.start(old)['status'],'skipped')
  self.assertEqual(self.service.start(dict(self.body,idempotency_key='explicit-new'))['status'],'accepted')
  with self.repo.connection() as db:
   row=db.execute('SELECT status,data FROM mailing_test_claims WHERE campaign_id=?',(result['id'],)).fetchone()
   self.assertEqual(row['status'],'retry_authorized');self.assertNotIn('provider_message_id',json.loads(row['data']))
  self.assertEqual(len(self.sent),1)
 def test_status_without_exact_manual_resolution_does_not_unlock(self):
  item,_,_=self.service._resolve(self.body)
  action=self.repo.reserve_test('whatsapp',item,self.body['text'],'unproven-resolution')
  with self.repo.connection(True) as db:db.execute("UPDATE mailing_test_claims SET status='retry_authorized'")
  self.assertFalse(self.service.preview(self.body)['outbound_allowed'])
  self.assertEqual(self.service.start(dict(self.body,idempotency_key='no-grant'))['status'],'skipped')
  self.assertEqual(self.sent,[])
 def test_invalid_whatsapp_text_refused_before_reservation(self):
  for invalid in ('x'*2001,'TEST\r\nONLY','TEST\tONLY','TEST\x7fONLY'):
   body=dict(self.body,text=invalid,idempotency_key='invalid-control')
   with self.assertRaises(ValueError):self.service.preview(body)
   with self.assertRaises(ValueError):self.service.start(body)
  with self.repo.connection() as db:
   self.assertEqual(db.execute('SELECT COUNT(*) FROM mailing_campaigns').fetchone()[0],0)
  self.assertEqual(self.sent,[])
if __name__=='__main__':unittest.main()
