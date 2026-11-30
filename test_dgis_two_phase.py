"""Offline phase-order regressions; all transport is synthetic."""
import threading
import unittest
from unittest.mock import patch

import dgis_reader as d
from test_dgis_reader import settings, synthetic_search, synthetic_detail


class TwoPhaseTests(unittest.TestCase):
    def test_selects_entire_target_before_any_contact_enrichment(self):
        calls = []
        events = []
        def fetch(url):
            if '/search/' in url:
                return synthetic_search([1, 2, 3])
            ident = url.rsplit('/', 1)[-1]
            calls.append('detail:' + ident)
            return synthetic_detail(ident)
        def enrich(row, fetch, cancel):
            calls.append('contact:' + row['firm_id'])
        with patch.object(d, 'enrich_website', enrich):
            result = d.Reader(fetch=fetch).run(settings(), events.append, threading.Event())
        self.assertEqual(calls, ['detail:1', 'detail:2', 'contact:1', 'contact:2'])
        self.assertEqual(result['status'], 'completed')
        preparing = [e['progress'] for e in events if e['progress']['stage'] == 'preparing']
        self.assertTrue(preparing)
        self.assertEqual(preparing[-1]['preparation_processed'], 2)
        self.assertEqual(preparing[-1]['preparation_total'], 2)

    def test_resume_full_target_prepares_remaining_without_rediscovery(self):
        stop = threading.Event()
        prepared = []
        def enrich(row, fetch, cancel):
            prepared.append(row['key'])
        def callback(event):
            if event['progress'].get('preparation_processed') == 1:
                stop.set()
        reader = d.Reader(fetch=lambda u: synthetic_search([1, 2, 3]) if '/search/' in u
                          else synthetic_detail(u.rsplit('/', 1)[-1]))
        with patch.object(d, 'enrich_website', enrich):
            first = reader.run(settings(), callback, stop)
            self.assertEqual(first['status'], 'cancelled')
            self.assertEqual(first['checkpoint']['contact_prepared'], ['2gis:1'])
            stop.clear()
            events = []
            resumed = d.Reader(fetch=lambda u: self.fail('resume must not fetch 2GIS')).run(
                settings(), events.append, stop, first['checkpoint'])
        self.assertEqual(events[0]['progress']['stage'], 'preparing')
        self.assertEqual(resumed['status'], 'completed')
        self.assertEqual(prepared, ['2gis:1', '2gis:2'])

    def test_strict_requirements_enrich_before_qualification_and_refill_target(self):
        calls = []
        def enrich(row, fetch, cancel):
            calls.append(row['key'])
            if row['firm_id'] != '1': row['emails'] = ['public@example.org']
        reader = d.Reader(fetch=lambda u: synthetic_search([1, 2, 3]) if '/search/' in u
                          else synthetic_detail(u.rsplit('/', 1)[-1]))
        with patch.object(d, 'enrich_website', enrich):
            result = reader.run(settings(email_required=True), lambda e: None, threading.Event())
        self.assertEqual(result['status'], 'completed')
        self.assertEqual([r['key'] for r in result['results']], ['2gis:2', '2gis:3'])
        self.assertEqual(calls, ['2gis:1', '2gis:2', '2gis:3'])
        self.assertEqual(result['summary']['rejection_counts'], {'message_contacts_filter': 1})

    def test_exhausted_shortfall_still_prepares_all_selected_companies(self):
        prepared = []
        reader = d.Reader(fetch=lambda u: synthetic_search([1]) if '/search/' in u else synthetic_detail(1))
        with patch.object(d, 'enrich_website', lambda row, fetch, cancel: prepared.append(row['key'])):
            result = reader.run(settings(), lambda e: None, threading.Event())
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['summary']['reason'], 'coverage_limit')
        self.assertEqual(prepared, ['2gis:1'])

    def test_legacy_checkpoint_does_not_repeat_already_enriched_results(self):
        stop = threading.Event()
        def cb(event):
            if event['progress']['accepted'] == 1: stop.set()
        reader = d.Reader(fetch=lambda u: synthetic_search([1, 2]) if '/search/' in u
                          else synthetic_detail(u.rsplit('/', 1)[-1]))
        first = reader.run(settings(), cb, stop)
        # Old v1 accepted rows had already been enriched; no marker existed.
        del first['checkpoint']['contact_prepared']
        stop.clear()
        prepared = []
        with patch.object(d, 'enrich_website', lambda row, fetch, cancel: prepared.append(row['key'])):
            result = reader.run(settings(), lambda e: None, stop, first['checkpoint'])
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(prepared, ['2gis:2'])

    def test_checkpoint_rejects_unknown_or_duplicate_prepared_keys(self):
        stop = threading.Event()
        def cb(event):
            if event['progress']['accepted'] == 1: stop.set()
        reader = d.Reader(fetch=lambda u: synthetic_search([1]) if '/search/' in u else synthetic_detail(1))
        first = reader.run(settings(), cb, stop)
        for value in (['2gis:99'], ['2gis:1', '2gis:1'], [None], '2gis:1'):
            with self.subTest(value=value):
                first['checkpoint']['contact_prepared'] = value
                with self.assertRaises(ValueError):
                    d.Reader._validate_resume(first['checkpoint'], settings(), d.search_urls(settings()))


class ManagerPreparationResumeTests(unittest.TestCase):
    from test_dgis_source_integration import DgisSourceIntegration as _fixture
    setUp = _fixture.setUp
    manager = _fixture.manager

    def test_full_target_with_empty_discovery_frontier_resumes_contacts(self):
        import server
        stop = threading.Event()
        s = settings(until_target=True, finish_target=True, ranges_mode=True)
        def cb(event):
            if event['progress']['accepted'] == 2: stop.set()
        first = d.Reader(fetch=lambda u: synthetic_search([1, 2]) if '/search/' in u
                         else synthetic_detail(u.rsplit('/', 1)[-1])).run(s, cb, stop)
        self.assertEqual(first['status'], 'cancelled')
        self.assertEqual(first['checkpoint']['pending'], [])
        self.assertTrue(first['summary']['preparation_resumable'])
        self.assertEqual(first['summary']['preparation_pending'], 2)
        self.assertEqual(first['checkpoint']['seeds'], [])
        job = self.store.create(dict(kind='dgis', settings=s))
        self.store.update(job['id'], first)
        manager = self.manager(dgis_profile_busy=lambda p: False)
        with patch.object(manager, '_launch') as launch:
            resumed = manager.resume(job['id'])
        self.assertEqual(resumed['id'], job['id'])
        self.assertEqual(resumed['progress']['stage'], 'preparing')
        launch.assert_called_once()
        self.assertEqual(launch.call_args.args[0]['checkpoint'], first['checkpoint'])
        # A completed preparation list is not a reason to resume discovery.
        first['checkpoint']['contact_prepared'] = ['2gis:1', '2gis:2']
        self.store.update(job['id'], dict(first, status='cancelled'))
        with self.assertRaises(server.Conflict): manager.resume(job['id'])

    def test_continue_control_accepts_explicit_preparation_without_relaxing_full_target_guard(self):
        import subprocess
        from pathlib import Path
        code = """
const assert=require('assert'), ui=require('./web/simple-parser.js');
const job={id:'a'.repeat(32),kind:'dgis',status:'cancelled',settings:{limit:1},
 results:[{key:'2gis:1'}],summary:{reason:'cancelled',preparation_pending:1,preparation_resumable:true}};
assert.strictEqual(ui.canResume(job),true);
assert.strictEqual(ui.canResume({...job,summary:{...job.summary,preparation_resumable:false}}),false);
assert.strictEqual(ui.canResume({...job,status:'running'}),false);
assert.strictEqual(ui.canResume({...job,summary:{...job.summary,reason:'source_blocked'}}),false);
"""
        run = subprocess.run(['node', '-e', code], cwd=Path(__file__).resolve().parent,
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)


if __name__ == '__main__':
    unittest.main()
