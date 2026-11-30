"""Read-only production evidence replay; no network, deployment or runtime writes.
Run from project root with Hermes venv Python. Output must be outside .runtime.
"""
import argparse,json,sqlite3,time,threading,socket
from pathlib import Path
from unittest.mock import patch
import maps_reader as m
from grid_batch_prototype import CapturedHTTP,CoverageGap,initial_checkpoint,observed_grid_links,plan_grid
from rating_verification import needs_verification
from search_checkpoint import settings_fingerprint

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True)
    parser.add_argument('--max-http',type=int,default=24)
    args=parser.parse_args()
    project=Path(__file__).resolve().parent
    output=Path(args.output).resolve()
    if output.is_relative_to(project/'.runtime'):raise ValueError('runtime output forbidden')
    output.parent.mkdir(parents=True,exist_ok=True)
    jobid='636122f2afa149dfbb532d278ee59735'
    with sqlite3.connect((project/'.runtime/workspace.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
        job=json.loads(db.execute('select data from jobs where id=?',(jobid,)).fetchone()[0])
        # Earlier completed jobs only; this is a reconstructed frozen index,
        # not asserted byte-identical to original in-memory launch state.
        known={r[0] for r in db.execute('select distinct i.identity from local_accepted_identities i join jobs j on j.id=i.job_id where i.job_id!=? and json_extract(j.data,\'$.finished_at\')<?',(jobid,job['created_at']))}
    capture=CapturedHTTP(project/'.runtime/evidence'/jobid,max_calls=args.max_http)
    roots=[item for item in m.discovery_sources('https://yandex.ru/maps/213/moscow/',m.effective_queries(job['settings']),job['settings']['city'],True)]
    report=dict(mode='OFFLINE captured replay; not live throughput or full-job equivalence',job_id=jobid,settings=job['settings'],settings_fingerprint=settings_fingerprint(job['settings']),frozen_known_count=len(known),capture_count=len(capture.entries),grid_cells=plan_grid((37.5156975,55.6467025,37.8065125,55.8661395)),grid_surface=[],arms=[])
    for url,_,_ in roots:
        meta,path=capture.entries[url];text=path.read_text(encoding='utf-8')
        rows=m.parse_businesses(text,include_promoted=True)
        report['grid_surface'].append(dict(url=url,observed_grid_links=observed_grid_links(text,url),rows=len(rows),trusted_metrics=sum(not needs_verification(r) for r in rows),static_map_ll_spn_not_search_support=True))
    # Same original gates, known set and acquisition roots in both arms.
    # Second arm is the new seeded-frontier integration; same scheduler expected.
    for arm in ('existing_cold_reader','isolated_seeded_frontier'):
        transport=CapturedHTTP(project/'.runtime/evidence'/jobid,max_calls=args.max_http)
        latest={};event=threading.Event();start=time.perf_counter();stop=None
        def emit(value):latest.update(value)
        def forbidden(*a,**kw):raise AssertionError('OFFLINE network forbidden')
        with patch.object(socket,'create_connection',forbidden),patch.object(socket.socket,'connect',forbidden),patch.object(socket,'getaddrinfo',forbidden):
            try:
                out=m.Reader(fetch=transport.get,sheets=lambda:set(),local_known=lambda:known).run(job['settings'],emit,event,resume=initial_checkpoint(job['settings'],roots) if arm=='isolated_seeded_frontier' else None)
                latest=out
            except CoverageGap as exc:stop=str(exc)
        elapsed=time.perf_counter()-start
        cp=latest.get('checkpoint',{})
        discovery=latest.get('summary',{}).get('discovery',cp.get('discovery',[]))
        progress=latest.get('progress',{})
        rejected_samples=latest.get('summary',{}).get('rejected_samples',cp.get('rejected_samples',[]))
        detail_ids={m.re.search(r'/([0-9]+)/',u).group(1) for u in transport.calls if '/org/' in u}
        cheap=[r['key'] for r in rejected_samples if r['reason'] in ('rating_above_max','rating_below_min') and r['key'].split(':',1)[1] not in detail_ids]
        cp_path=output.with_name(output.stem+'-'+arm+'-checkpoint.json')
        cp_path.write_text(json.dumps(cp,ensure_ascii=False),encoding='utf-8')
        report['arms'].append(dict(checkpoint_file=str(cp_path),cheap_rating_rejected_without_detail=cheap,arm=arm,replay_elapsed_seconds=elapsed,stop=stop,status=latest.get('status'),calls=transport.calls,http_count=len(transport.calls),detail_count=sum('/org/' in u for u in transport.calls),parsed_batches=sum(r.get('status')=='parsed' for r in discovery),progress=progress,accepted_keys=[r['key'] for r in latest.get('results',[])],completed_verdicts=(len({r['key'] for r in latest.get('summary',{}).get('rejected_samples',cp.get('rejected_samples',[]))}|{r['key'] for r in latest.get('results',[])}) if progress.get('rejected',0)<=50 else None),reviewed_counter_not_completed_verdicts=progress.get('reviewed',0),rejection_counts=latest.get('summary',{}).get('rejection_counts',{}),active_queue=len(cp.get('pendingcandidates',[])),tail=len(cp.get('candidate_tail',[]))))
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=True,indent=2))
