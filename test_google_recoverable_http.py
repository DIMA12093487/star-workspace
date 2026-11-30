"""Transient Google failures resume the same source-bound queue (offline)."""
import copy
import tempfile
import unittest
import server


class GoogleRecoverableBoundary(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = server.Store(self.tmp.name)
        self.addCleanup(self.store.close)
        self.calls = []
        owner = self
        class Reader:
            def run(self, settings, callback, event, resume=None):
                owner.calls.append(copy.deepcopy(resume))
                return dict(status='partial', results=resume['results'],
                            progress=resume['progress'], checkpoint=resume,
                            errors=[], summary={'reason': 'coverage_limit'})
        self.manager = server.Manager(self.store, google_reader_factory=lambda path: Reader())
        self.addCleanup(self.manager.close)
        self.manager.google_maps_auth._set('connected', 'TESTONLY verified self')
        self.manager.google_maps_auth._profile_busy = lambda _: False

    def job(self, status='failed', retryable=True, reason='source_unavailable'):
        job = self.store.create({'kind': 'google_maps', 'settings': {
            'city': 'Москва', 'query': '', 'limit': 10,
            'ranges_mode': True, 'until_target': True, 'finish_target': True}})
        checkpoint = dict(source='google', version=1, settings=job['settings'],
                          reason=reason, source_retryable=retryable, results=[], seen=[], pending=[],
                          seeds=['https://www.google.com/maps/search/TESTONLY/'],
                          progress=dict(fetched=1, candidates=0, accepted=0, rejected=0,
                                        reviewed=0, target=10, elapsed_seconds=1),
                          rejection_counts={})
        self.store.update(job['id'], dict(status=status, checkpoint=checkpoint,
            summary=job['summary'] | {'reason': reason, 'source_retryable': retryable},
            progress=checkpoint['progress'], errors=[{'error':'TESTONLY transient timeout'}]))
        return self.store.get(job['id']), checkpoint

    def test_failed_transient_job_resumes_same_id_and_queue(self):
        job, checkpoint = self.job()
        resumed = self.manager.resume(job['id'])
        self.manager.join()
        self.assertEqual(resumed['id'], job['id'])
        self.assertEqual(self.calls, [checkpoint])
        self.assertEqual(len(self.store.jobs()), 1)
        self.assertEqual(self.store.get(job['id'])['settings'], job['settings'])

    def test_partial_transient_job_is_resumable(self):
        job, checkpoint = self.job(status='partial')
        self.manager.resume(job['id']); self.manager.join()
        self.assertEqual(self.calls, [checkpoint])

    def test_unclassified_failure_remains_blocked(self):
        job, _ = self.job(retryable=False)
        with self.assertRaises(server.Conflict): self.manager.resume(job['id'])
        self.assertEqual(self.calls, [])

    def test_public_retryable_claim_alone_cannot_override_checkpoint(self):
        job, checkpoint = self.job()
        checkpoint['source_retryable'] = False
        self.store.update(job['id'], {'checkpoint': checkpoint})
        with self.assertRaises(server.Conflict): self.manager.resume(job['id'])
        self.assertEqual(self.calls, [])

    def test_challenge_cannot_be_resumed_by_retryable_flag(self):
        job, _ = self.job(reason='source_blocked')
        with self.assertRaises(server.Conflict): self.manager.resume(job['id'])
        self.assertEqual(self.calls, [])

    def test_exhausted_queue_cannot_claim_transient_resume(self):
        job, checkpoint = self.job()
        checkpoint['seeds'] = []
        self.store.update(job['id'], {'checkpoint': checkpoint})
        with self.assertRaises(server.Conflict): self.manager.resume(job['id'])
        self.assertEqual(self.calls, [])

    def test_wrong_source_cannot_use_transient_exception(self):
        job, checkpoint = self.job()
        checkpoint['source'] = 'yandex'
        self.store.update(job['id'], {'checkpoint': checkpoint})
        with self.assertRaises(server.Conflict): self.manager.resume(job['id'])
        self.assertEqual(self.calls, [])


if __name__ == '__main__': unittest.main()
