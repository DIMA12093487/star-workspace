import tempfile
import unittest
from pathlib import Path

from mailing_campaigns import MailingCampaigns, Conflict


class Templates(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'mailings.sqlite'
        self.store = MailingCampaigns(self.path)

    def test_literal_channel_scoped_durable_explicit_mru_revision(self):
        a = self.store.save_template('email', 'First', '  literal\r\n{{name}}  ')
        b = self.store.save_template('email', 'Second', 'second')
        self.store.save_template('telegram', 'First', 'tg')
        self.assertEqual(a['text'], '  literal\r\n{{name}}  ')
        self.assertIsNone(self.store.list_templates('email')[0]['last_used_at'])
        used = self.store.use_template(a['id'])
        self.assertEqual(used['revision'], 2)
        reopened = MailingCampaigns(self.path)
        self.assertEqual([x['id'] for x in reopened.list_templates('email')], [a['id'], b['id']])
        edited = reopened.save_template('email', 'Changed', 'changed', template_id=a['id'], revision=2)
        self.assertEqual(edited['revision'], 3)
        with self.assertRaises(Conflict):
            reopened.save_template('email', 'Old', 'old', template_id=a['id'], revision=2)
        with self.assertRaises(ValueError):
            reopened.save_template('whatsapp', 'Wrong', 'x', template_id=a['id'], revision=3)


class Queue(Templates):
    def recipient(self, key='p1', company='company1', recipient='one@example.com', account='a'):
        return dict(job_id='job', key=key, source='yandex', company_id=company,
                    recipient=recipient, account_id=account)

    def test_atomic_cross_account_cross_channel_claim_and_unknown_quarantine(self):
        from concurrent.futures import ThreadPoolExecutor
        def reserve(i):
            return MailingCampaigns(self.path).reserve('email', [self.recipient(account=str(i))], 'hello', str(i))
        with ThreadPoolExecutor(max_workers=6) as pool:
            campaigns = list(pool.map(reserve, range(6)))
        self.assertEqual(sum(c['counts']['eligible'] for c in campaigns), 1)
        winner = next(c for c in campaigns if c['counts']['eligible'])
        self.assertIsNone(self.store.claim_next(winner['id']))  # default dispatch gate closed
        claim = self.store.claim_next(winner['id'], authorize=lambda item: True)
        self.assertEqual(claim['status'], 'claimed')
        self.store.record_unknown(claim['id'], claim['claim_token'])
        self.assertIsNone(self.store.claim_next(winner['id'], authorize=lambda item: True))
        self.assertEqual(self.store.campaign(winner['id'])['items'][0]['status'], 'quarantined')
        again = self.store.reserve('email', [self.recipient(account='new')], 'hello', 'later')
        self.assertEqual(again['counts']['eligible'], 0)
        tg = self.store.reserve('telegram', [self.recipient(recipient='peer:123')], 'hello', 'tg')
        self.assertEqual(tg['counts']['eligible'], 1)

    def test_idempotency_frozen_snapshot_shared_contact_preserves_points(self):
        rows = [self.recipient(), self.recipient('p2', 'company2')]
        first = self.store.reserve('email', rows, 'hello', 'same')
        self.assertEqual(first['counts'], dict(selected=2, eligible=1, skipped=1))
        second = MailingCampaigns(self.path).reserve('email', rows, 'hello', 'same')
        self.assertEqual(first, second)
        self.assertEqual([r['key'] for r in first['items']], ['p1', 'p2'])
        with self.assertRaises(Conflict): self.store.reserve('email', rows, 'changed', 'same')
        # Same company, different recipient is also blocked within this channel.
        other = self.store.reserve('email', [self.recipient(recipient='two@example.com')], 'hello', 'other')
        self.assertEqual(other['counts']['eligible'], 0)

    def test_template_snapshot_survives_later_edit(self):
        t=self.store.save_template('email','Offer','original')
        c=self.store.reserve('email',[self.recipient()],'original','frozen',template=t)
        self.store.save_template('email','Edited','new',template_id=t['id'],revision=1)
        self.assertEqual(self.store.campaign(c['id'])['template']['text'],'original')
        self.assertEqual(self.store.campaign(c['id'])['template']['revision'],1)
        self.assertEqual(self.store.campaign(c['id'])['text'],'original')

    def test_single_dispatch_claim_concurrency_no_automatic_reclaim(self):
        from concurrent.futures import ThreadPoolExecutor
        c=self.store.reserve('email',[self.recipient()],'hello','race-claim')
        def claim(_):
            return MailingCampaigns(self.path).claim_next(c['id'],authorize=lambda item: True)
        with ThreadPoolExecutor(max_workers=8) as pool:
            results=list(pool.map(claim,range(8)))
        self.assertEqual(sum(r is not None for r in results),1)
        claimed=next(r for r in results if r)
        with self.assertRaises(Conflict): self.store.record_unknown(claimed['id'],'wrong-token')
        self.assertIsNone(MailingCampaigns(self.path).claim_next(c['id'],authorize=lambda item: True))
        self.store.record_unknown(claimed['id'],claimed['claim_token'])

    def test_validation_and_template_reads_do_not_write(self):
        for provider, name, body in [('sms', 'x', 'y'), ('email', '', 'y'), ('email', 'x', 'x'*20001)]:
            with self.assertRaises(ValueError): self.store.save_template(provider, name, body)
        self.store.save_template('email', 'x', 'body')
        before = self.path.read_bytes()
        self.store.list_templates('email')
        self.assertEqual(before, self.path.read_bytes())


if __name__ == '__main__': unittest.main()
