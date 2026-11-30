"""Explicit post-sync qualification; no transport, inbox scan, timers or sends.

Construct with an existing LeadWorkspace and ThreadStore, then call
``after_verified_sync(lead_id, thread_id)`` ONLY after verified ingest succeeds.
``get(lead_id)`` is passive and returns cached metadata, never message bodies.
Client must implement the core's raw typed Jev contract (InstalledJevAdapter).
"""
import json
from datetime import datetime, timezone
import lead_qualification as core
from lead_workspace import Conflict, encode


def _snapshot(thread):
    return encode({k:thread[k] for k in ('id','lead_id','provider','account_id','peer_id','endpoint','approved_at','coverage','messages')})


class QualificationStore:
    def __init__(self, repository, threads, *, client):
        self.repository, self.threads, self.client = repository, threads, client
        if threads.repository.path != repository.path:
            raise ValueError('Thread repository mismatch')
        with repository.connection() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS workspace_qualification_safety(
                    lead_id TEXT PRIMARY KEY REFERENCES workspace_leads(id),
                    opt_out INTEGER NOT NULL, refused INTEGER NOT NULL, evidence TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS workspace_qualification(
                    thread_id TEXT PRIMARY KEY REFERENCES workspace_threads(id),
                    lead_id TEXT NOT NULL REFERENCES workspace_leads(id),
                    result TEXT NOT NULL, snapshot TEXT NOT NULL, at TEXT NOT NULL);
            ''')

    def _cached(self, lead_id, thread_id=None):
        with self.repository.connection() as db:
            if thread_id is None:
                row = db.execute('SELECT * FROM workspace_qualification WHERE lead_id=? ORDER BY at DESC,rowid DESC LIMIT 1',(lead_id,)).fetchone()
            else:
                row = db.execute('SELECT * FROM workspace_qualification WHERE lead_id=? AND thread_id=?',(lead_id,thread_id)).fetchone()
        return dict(row) if row else None

    def get(self, lead_id, *, clock=None):
        """No classifier/provider call or writes. None means never qualified."""
        lead = self.repository.get(lead_id)
        cached = self._cached(lead_id)
        if not cached: return None
        result = json.loads(cached['result'])
        thread = self.threads.read(cached['thread_id'])
        try:
            # Use the core's exact evidence bounds; no client can be invoked here.
            core._evidence(lead,thread,clock or datetime.now(timezone.utc))
            if _snapshot(thread) != cached['snapshot']: raise ValueError('changed')
        except (ValueError,KeyError,TypeError,AttributeError):
            last = result.get('last_known') or {k:v for k,v in result.items() if k != 'last_known'}
            result.update(unknown=True,status=None,workspace_status=None,priority=None,
                          ai_status=None,ai_workspace_status=None,ai_priority=None,
                          confidence=0.0,reason_code='insufficient_history',
                          reason='Недостаточно свежей полной истории',last_known=last)
        manual = {field for audit in self.repository.audit(lead_id) if audit['action']=='update'
                  for field in audit['data'] if field in {'status','priority'}}
        with self.repository.connection() as db:
            safety = db.execute('SELECT * FROM workspace_qualification_safety WHERE lead_id=?',(lead_id,)).fetchone()
        result['opt_out'] = bool(result['opt_out'] or lead['status']=='blocked' or (safety and safety['opt_out']))
        result = core._finish(result,lead,result,manual)
        result['contact_blocked'] = bool(result['opt_out'] or (safety and safety['refused']))
        if safety and (safety['refused'] or safety['opt_out']):
            result['safety_evidence'] = json.loads(safety['evidence'])
            result.update(contact_blocked=True,recommendation_code='do_not_contact',recommendation='Не связываться с компанией')
            if 'status' not in manual:
                result.update(workspace_status='declined',status='refused')
        return result

    def after_verified_sync(self, lead_id, thread_id, *, clock=None):
        clock = clock or datetime.now(timezone.utc)
        lead = self.repository.get(lead_id)
        thread = self.threads.read(thread_id)
        if thread['lead_id'] != lead_id: raise ValueError('Selected thread mismatch')
        snapshot = _snapshot(thread)
        cached = self._cached(lead_id,thread_id)
        previous = json.loads(cached['result']) if cached else None
        manual = {field for audit in self.repository.audit(lead_id) if audit['action']=='update'
                  for field in audit['data'] if field in {'status','priority'}}
        result = core.qualify_thread(lead,thread,client=self.client,clock=clock,previous=previous,manual_fields=manual)
        if result['unknown'] and previous:
            last = previous.get('last_known') if previous['unknown'] else {k:v for k,v in previous.items() if k!='last_known'}
            if last: result['last_known'] = last
        with self.repository.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            current = db.execute('SELECT revision,status,priority FROM workspace_leads WHERE id=?',(lead_id,)).fetchone()
            if current['revision'] != lead['revision'] or _snapshot(self.threads.read(thread_id)) != snapshot:
                raise Conflict('Lead or thread changed during qualification')
            safety = db.execute('SELECT * FROM workspace_qualification_safety WHERE lead_id=?',(lead_id,)).fetchone()
            opt_out = bool(result['opt_out'] or current['status']=='blocked' or (safety and safety['opt_out']))
            refused = bool(result.get('ai_workspace_status')=='declined' or (safety and safety['refused']))
            if opt_out or refused:
                result['opt_out'] = opt_out
                result['contact_blocked'] = True
                result['recommendation_code'] = 'do_not_contact'
                result['recommendation'] = 'Не связываться с компанией'
                if 'status' not in manual:
                    result['workspace_status'] = 'declined'
                    result['status'] = 'refused'
            else: result['contact_blocked'] = False
            evidence = json.loads(safety['evidence']) if safety else {}
            if result.get('reason_code') in {'explicit_refusal','stop_requested'} and (not evidence or (opt_out and not evidence.get('opt_out'))):
                evidence = {k:result[k] for k in ('reason_code','reason','evidence_message_ids','evidence_hash','model_version','checked_at','opt_out')}
                evidence['thread_id'] = thread_id
            if evidence: result['safety_evidence'] = evidence
            db.execute('INSERT INTO workspace_qualification_safety VALUES(?,?,?,?) ON CONFLICT(lead_id) DO UPDATE SET opt_out=MAX(opt_out,excluded.opt_out),refused=MAX(refused,excluded.refused),evidence=excluded.evidence',(lead_id,int(opt_out),int(refused),encode(evidence)))
            changes = {}
            if not result['unknown']:
                if result['workspace_status'] != current['status']: changes['status'] = result['workspace_status']
                if result['priority'] != current['priority']: changes['priority'] = result['priority']
            if changes:
                db.execute('UPDATE workspace_leads SET '+','.join(k+'=?' for k in changes)+',revision=revision+1,updated_at=? WHERE id=? AND revision=?',(*changes.values(),clock.isoformat(),lead_id,lead['revision']))
                db.execute('INSERT INTO workspace_audit(lead_id,action,at,data) VALUES(?,?,?,?)',(lead_id,'qualification',clock.isoformat(),encode(changes)))
            if not cached or cached['result'] != encode(result) or cached['snapshot'] != snapshot:
                db.execute('INSERT INTO workspace_qualification VALUES(?,?,?,?,?) ON CONFLICT(thread_id) DO UPDATE SET result=excluded.result,snapshot=excluded.snapshot,at=excluded.at',(thread_id,lead_id,encode(result),snapshot,clock.isoformat()))
        return result
