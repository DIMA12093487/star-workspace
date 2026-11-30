"""TESTONLY: durable checkpoints must not bloat every job/API progress update."""
import json,sqlite3,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import server

class CheckpointStore(unittest.TestCase):
    def test_private_checkpoint_persists_separately_and_survives_progress_reopen(self):
        with tempfile.TemporaryDirectory(prefix='TESTONLY-private-checkpoint-') as tmp:
            store=server.Store(Path(tmp))
            job=store.create({'kind':'maps','settings':{'query':'TESTONLY','city':'Москва'}})
            cp={'version':1,'frontier':['TESTONLY-private-large-frontier'],'nested':{'cursor':6}}
            try:
                result=store.update(job['id'],{'checkpoint':cp,'status':'partial'})
                self.assertNotIn('checkpoint',result)
                self.assertNotIn('checkpoint',store.get(job['id']))
                self.assertNotIn('checkpoint',store.jobs()[0])
                self.assertNotIn('TESTONLY-private-large-frontier',store.db.execute('SELECT data FROM jobs WHERE id=?',(job['id'],)).fetchone()[0])
                self.assertEqual(store.get_checkpoint(job['id']),cp)
                store.update(job['id'],{'progress':{'reviewed':100}})
                self.assertEqual(store.get_checkpoint(job['id']),cp)
            finally:store.close()
            reopened=server.Store(Path(tmp))
            try:self.assertEqual(reopened.get_checkpoint(job['id']),cp)
            finally:reopened.close()

    def test_checkpoint_and_accepted_snapshot_roll_back_together(self):
        with tempfile.TemporaryDirectory(prefix='TESTONLY-checkpoint-atomic-') as tmp:
            store=server.Store(Path(tmp));job=store.create({'kind':'maps','settings':{'query':'TESTONLY','city':'Москва'}})
            try:
                store.update(job['id'],{'checkpoint':{'cursor':6}})
                before=store.get(job['id'])
                with patch.object(store.identity_index,'replace',side_effect=sqlite3.IntegrityError('TESTONLY rollback')):
                    with self.assertRaises(sqlite3.IntegrityError):store.update(job['id'],{'checkpoint':{'cursor':7},'results':[{'key':'org:123'}]})
                self.assertEqual(store.get(job['id']),before)
                self.assertEqual(store.get_checkpoint(job['id']),{'cursor':6})
            finally:store.close()

if __name__=='__main__':unittest.main()
