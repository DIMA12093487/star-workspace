"""Isolated repository tests: never open runtime databases."""
import copy
import tempfile
import unittest
from pathlib import Path


def job(identifier='job1', date='2026-11-01T10:00:00+00:00'):
    return dict(id=identifier, kind='maps', created_at=date, settings={'city':'Москва'}, results=[
        dict(key='org:1', name='TESTONLY Studio', address='First branch', categories=['Мебель'], emails=['hello@example.test'], telegram=['https://t.me/testonly'], social_contact_types={'https://t.me/testonly':'telegram'}, rating=4.1),
        dict(key='org:2', name='TESTONLY Studio', address='Second branch', emails=['hello@example.test'])])


class RepositoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)/'leads.sqlite3'

    def repository(self):
        from lead_workspace import LeadWorkspace
        return LeadWorkspace(self.path)

    def test_selected_import_is_persistent_idempotent_and_branch_safe(self):
        r = self.repository()
        source = job(); before = copy.deepcopy(source)
        first = r.import_selected(source, ['org:1','org:2'])
        self.assertEqual(len(set(first)), 2)
        self.assertEqual(r.import_selected(source, ['org:1','org:2']), first)
        self.assertEqual(source, before)
        r = self.repository()
        detail = r.get(first[0])
        self.assertEqual(detail['facts']['address'], 'First branch')
        self.assertEqual(detail['occurrences'][0]['settings'], source['settings'])
        self.assertEqual(detail['occurrences'][0]['facts'], source['results'][0])
        self.assertEqual(len(detail['occurrences']), 1)
        self.assertEqual(len(r.list()), 2)
        with self.assertRaises(ValueError): r.import_selected(source, ['missing'])
        self.assertEqual(r.import_selected(source, []), [])

    def test_import_rejects_ambiguous_or_invalid_provenance_atomically(self):
        r=self.repository()
        sources=[]
        for kind in ('unknown','',None,False,[],{}):
            source=job();source['kind']=kind;sources.append(source)
        source=job();source['results'].append(dict(source['results'][0],name='ambiguous'));sources.append(source)
        for accepted in (False,0,None,'true'):
            source=job();source['results'][0]['accepted']=accepted;sources.append(source)
        for source in sources:
            with self.subTest(source=source):
                with self.assertRaises(ValueError): r.import_selected(source,['org:2','org:1'])
                self.assertEqual(r.list(),[])
        source=job();source['results'][0]['accepted']=True
        self.assertEqual(len(r.import_selected(source,['org:1'])),1)

    def test_missing_kind_is_legacy_maps_only_and_import_stays_idempotent(self):
        r=self.repository();source=job();source.pop('kind')
        lead=r.import_selected(source,['org:1'])[0]
        self.assertEqual(r.get(lead)['provider'],'yandex')
        self.assertEqual(r.get(lead)['facts'],source['results'][0])
        self.assertEqual(r.import_selected(source,['org:1']),[lead])
        self.assertEqual(len(r.audit(lead)),1)
        self.assertNotIn('kind',source)

    def test_revisions_audit_and_occurrence_filters(self):
        from lead_workspace import Conflict
        r = self.repository(); ids = r.import_selected(job(), ['org:1','org:2'])
        changed = job('job2','2026-11-08T10:00:00+00:00')
        changed['results'][0]['name'] = 'ZZ New name'
        r.import_selected(changed,['org:1'])
        lead = r.update(ids[0], 1, {'status':'client','priority':2,'notes':'Keep','draft':'Local only'})
        self.assertEqual(lead['revision'],2)
        with self.assertRaises(Conflict): r.update(ids[0],1,{'notes':'lost'})
        with self.assertRaises(ValueError): r.update(ids[0],2,{'facts':{}})
        r.import_selected(changed,['org:1'])
        self.assertEqual(r.get(ids[0])['notes'],'Keep')
        self.assertEqual(len(r.audit(ids[0])),3)
        rows = r.list({'date_to':'2026-11-02','sort':'name','direction':'asc'})
        self.assertEqual(len(rows),2)
        self.assertEqual(next(x for x in rows if x['id']==ids[0])['facts']['name'],'TESTONLY Studio')
        self.assertEqual(len(r.list({'date_from':'2026-11-08'})),1)
        self.assertEqual(r.list({'channels':'telegram,email','channel_mode':'all'})[0]['id'],ids[0])
        self.assertEqual(r.list({'rating_min':'4.0'})[0]['id'],ids[0])
        self.assertEqual(r.list({'rating_min':'4.5'}),[])
        self.assertEqual(r.list({'status':'client'})[0]['id'],ids[0])
        self.assertEqual(r.list({'sort':'priority','direction':'desc'})[0]['id'],ids[0])
        self.assertEqual(r.list({'city':'Казань'}),[])

    def test_legacy_snapshot_preserves_queue_templates_blocked_without_fake_events(self):
        r = self.repository()
        legacy = {'version':1,'template':'Hi {компания}', 'queue':[{'key':'org:1','status':'replied','proposal':'Original'}], 'blocked':['example.test']}
        token = r.import_legacy(legacy)
        self.assertEqual(r.import_legacy(legacy),token)
        self.assertEqual(self.repository().legacy()[0]['payload'],legacy)
        self.assertEqual(r.list(),[])
        self.assertEqual(r.legacy()[0]['claims_kind'],'manual_unverified')

    def test_parser_site_and_exact_branch_filters_keep_unknown_distinct(self):
        r=self.repository();source=job()
        source['results'][0].update(site='https://example.test',branches=4,branches_count=4)
        ids=r.import_selected(source,['org:1','org:2'])
        self.assertEqual([x['id'] for x in r.list({'without_site':'true'})],[ids[1]])
        self.assertEqual([x['id'] for x in r.list({'branches_min':'3'})],[ids[0]])
        self.assertEqual(r.list({'reviews_max':'0'}),[])

    def test_observed_branch_lower_bound_cannot_prove_upper_limit(self):
        r=self.repository();source=job()
        source['results'][0].update(branches_min=4,branches_exact=False)
        source['results'][1].update(branches_min=2,branches_exact=True)
        ids=r.import_selected(source,['org:1','org:2'])
        self.assertEqual([x['id'] for x in r.list({'branches_min':'3'})],[ids[0]])
        self.assertEqual([x['id'] for x in r.list({'branches_max':'5'})],[ids[1]])

if __name__ == '__main__': unittest.main()
