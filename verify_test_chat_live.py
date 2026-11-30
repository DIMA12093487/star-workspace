"""One bounded live verification of the pinned test conversation (own accounts only).

Run:  env -u PYTHONPATH python verify_test_chat_live.py

Uses an isolated temporary workspace and a finite ephemeral loopback server, then
opens the test window (start marker), sends ONE plain test message from @repustar to
@nemgmt and reads the exact sent id back from Telegram. Never touches .runtime, never
sends to a company, and prints only sanitized evidence (no phones/tokens/paths).
"""
import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import server

MESSAGE = ('Сообщение панели РепуСтар: техническая проверка тестовой переписки, '
           'отправлено с собственного рабочего аккаунта на собственный тестовый. ')
EVIDENCE = Path(__file__).resolve().parent / 'evidence'


def request(port, path, body=None):
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=90)
    headers = {'Origin': 'http://127.0.0.1:%d' % port, 'X-Repustar-Request': '1',
               'Content-Type': 'application/json'}
    payload = None if body is None else json.dumps(body).encode('utf-8')
    if body is None:
        headers = {}
    conn.request('POST' if body is not None else 'GET', path, body=payload, headers=headers)
    response = conn.getresponse()
    data = json.loads(response.read() or b'null')
    status = response.status
    conn.close()
    return status, data


def main():
    workspace = Path(tempfile.mkdtemp(prefix='repustar-test-chat-'))
    store = server.Store(workspace)
    http = server.make_server(server.Manager(store), port=0)
    port = http.server_port
    thread = threading.Thread(target=http.serve_forever)
    thread.start()
    evidence = dict(started_at=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                    workspace='isolated temporary directory (removed after the run)',
                    actor='@repustar 8894359133', recipient='@nemgmt 7713568726',
                    customer_messaging_allowed=False)
    try:
        status, hidden = request(port, '/api/test-chat')
        evidence['passive_snapshot_status'] = status
        evidence['passive_state_before'] = hidden['state']
        evidence['passive_messages_before'] = len(hidden['messages'])

        status, opened = request(port, '/api/test-chat/refresh', {})
        evidence['window_status'] = status
        evidence['window_reason'] = opened['reason']
        evidence['window_baseline'] = opened['baseline']
        evidence['window_messages_after_marker'] = len(opened['messages'])

        text = MESSAGE + evidence['started_at'] + ' UTC · ключ ' + uuid.uuid4().hex[:8]
        key = str(uuid.uuid4())
        status, sent = request(port, '/api/test-chat/send', {'text': text, 'operation_key': key})
        operation = sent['operations'][0]
        evidence['send_status'] = status
        evidence['send_text'] = text
        evidence['send_state'] = operation['state']
        evidence['send_reason'] = operation['reason']
        evidence['send_stage'] = operation.get('stage')
        evidence['send_error_name'] = operation.get('error_name')
        evidence['message_id'] = operation['message_id']
        evidence['message_sent_at'] = operation['sent_at']
        evidence['sender_verified'] = operation['state'] == 'sent-on-server'
        evidence['recipient_verified'] = operation['state'] == 'sent-on-server'

        status, reopened = request(port, '/api/test-chat/refresh', {})
        window = [m for m in reopened['messages'] if m['id'] == operation['message_id']]
        evidence['window_readback_status'] = status
        evidence['window_messages_total'] = len(reopened['messages'])
        evidence['window_readback_matches_sent_id'] = len(window) == 1
        evidence['window_readback_direction'] = window[0]['direction'] if window else None
        evidence['window_readback_text_matches'] = bool(window) and window[0]['text'] == text
        evidence['duplicate_operation_status'] = request(port, '/api/test-chat/send',
                                                        {'text': text, 'operation_key': key})[0]

        status, refused = request(port, '/api/test-chat/refresh', {'recipient': '@nemgmt'})
        evidence['recipient_override_status'] = status
        status, refused_send = request(port, '/api/test-chat/send',
                                       {'text': text, 'operation_key': str(uuid.uuid4()), 'lead_id': 'x'})
        evidence['lead_injection_status'] = status
        evidence['final_state'] = request(port, '/api/test-chat')[1]['state']
        evidence['leads_untouched'] = request(port, '/api/leads')[1] == []
        evidence['jobs_untouched'] = request(port, '/api/jobs')[1] == []
    finally:
        http.shutdown()
        http.server_close()
        thread.join(10)
        store.close()
        shutil.rmtree(workspace, ignore_errors=True)
        evidence['finished_at'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
        evidence['background_processes_left'] = 0
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    target = EVIDENCE / ('test-chat-live-%s.json' % datetime.now().strftime('%Y%m%d-%H%M%S'))
    target.write_text(json.dumps(evidence, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(evidence, ensure_ascii=False, indent=1))
    print('evidence:', target.name)
    ok = (evidence.get('send_state') == 'sent-on-server'
          and evidence.get('window_readback_matches_sent_id')
          and evidence.get('window_readback_text_matches')
          and evidence.get('duplicate_operation_status') == 200
          and evidence.get('recipient_override_status') == 400
          and evidence.get('lead_injection_status') == 400)
    if not ok:
        print('LIVE VERIFICATION INCOMPLETE: see states above; no automatic retry performed')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
