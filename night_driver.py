"""Authorized finite autonomous run; OS lock prevents duplicate project workers."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import time
from datetime import datetime, timedelta, timezone

ROOT = Path('C:/Users/coolf/repustar-parser-panel')
PY = 'C:/Users/coolf/AppData/Local/hermes/hermes-agent/venv/Scripts/python.exe'
LOCAL = timezone(timedelta(hours=3))
CONTROL = ROOT / '.night-work'


def budget(phase, now=None):
    now = now or datetime.now(LOCAL)
    if phase == 'morning':
        return 21600
    reset = now.replace(hour=8, minute=26, second=0, microsecond=0)
    if reset <= now:
        reset += timedelta(days=1)
    return max(60, int((reset-now).total_seconds())-180)


def run(phase, dry_run=False):
    CONTROL.mkdir(parents=True, exist_ok=True)
    seconds = budget(phase)
    command = [PY, '-m', 'hermes_cli.main', 'chat', '--query-file', str(ROOT/'NIGHT_BRIEF.md'),
               '--oneshot', '-Q', '--max-turns', '500', '--run-budget', str(seconds),
               '--source', 'repustar-autonomous-'+phase]
    if dry_run:
        print(json.dumps({'phase':phase,'budget_seconds':seconds,'cwd':str(ROOT),'command':command}, ensure_ascii=False))
        return 0
    import msvcrt
    lease = (CONTROL/'worker.lock').open('a+b')
    try:
        if not lease.read(1):
            lease.write(b'0'); lease.flush()
        lease.seek(0)
        try:
            msvcrt.locking(lease.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            print('Existing acquisition-tool worker is active; duplicate launch skipped.', flush=True)
            return 0
        started = datetime.now(LOCAL).isoformat()
        name = datetime.now(LOCAL).strftime('%Y%m%d-%H%M%S')+'-'+phase
        path = CONTROL/(name+'.log')
        state = {'phase':phase,'status':'starting','started_at':started,'supervisor_pid':os.getpid(),'log_path':str(path),'budget_seconds':seconds}
        state_path = CONTROL/'state.json'
        def save():
            temp = state_path.with_suffix('.tmp')
            temp.write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding='utf-8')
            os.replace(temp,state_path)
        save()
        env = os.environ.copy(); env.pop('PYTHONPATH',None)
        env['HERMES_HOME'] = 'C:/Users/coolf/AppData/Local/hermes'
        env['PYTHONIOENCODING'] = 'utf-8'
        with path.open('w',encoding='utf-8') as log:
            child = subprocess.Popen(command,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
            state.update(status='running',worker_pid=child.pid); save()
            print('Acquisition-tool '+phase+' worker started; PID '+str(child.pid)+'.',flush=True)
            try:
                code = child.wait(timeout=seconds+60)
            except subprocess.TimeoutExpired:
                subprocess.run(['taskkill','/PID',str(child.pid),'/T','/F'],capture_output=True,timeout=20)
                code = child.wait(timeout=15)
                state['reason'] = 'finite_run_budget_reached'
        state.update(status='ended',exit_code=code,finished_at=datetime.now(LOCAL).isoformat()); save()
        print('Worker finished. Exit '+str(code)+'. Handoff: '+str(ROOT/'NIGHT_HANDOFF.md'),flush=True)
        return code
    finally:
        lease.close()


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('phase',choices=['night','morning'])
    parser.add_argument('--dry-run',action='store_true')
    args=parser.parse_args()
    raise SystemExit(run(args.phase,args.dry_run))
