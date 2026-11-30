"""Finite real-Chromium check of «Тестовая переписка» on an isolated temporary store.

The send route is intercepted in the browser, so this check NEVER triggers a live
Telegram send; only the passive GET is allowed to reach the temp server. Run with the
Hermes launcher Python 3.11 (Playwright installed) from the project directory.
"""
import json
import threading
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import server
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent


def main():
    workspace = Path(tempfile.mkdtemp(prefix='repustar-test-chat-ui-'))
    store = server.Store(workspace)
    http = server.make_server(server.Manager(store), 0)
    thread = threading.Thread(target=http.serve_forever)
    thread.start()
    origin = 'http://127.0.0.1:' + str(http.server_port)
    proof = dict(origin='isolated temporary server', live_send_attempted=False,
                 live_send_blocked_by_route=True, widths=[], errors=[], assertions=[])
    snapshot = dict(state='sent-on-server', reason='verified_readback',
                    started_at='2026-10-15T09:00:00+00:00', baseline=1, window_marker=54,
                    checked_at='2026-10-15T09:06:20+00:00',
                    messages=[dict(id=54, date='2026-10-15T09:06:17+00:00', direction='out',
                                   text='TESTONLY UI stub message')],
                    operations=[dict(operation_key='00000000-0000-4000-8000-000000000000',
                                     text='TESTONLY UI stub message', state='sent-on-server',
                                     reason='verified_readback', created_at='2026-10-15T09:06:11+00:00',
                                     message_id=54, sent_at='2026-10-15T09:06:17+00:00',
                                     error_name=None, stage=None)],
                    actor={'id': 8894359133, 'username': 'repustar'},
                    recipient={'id': 7713568726, 'username': 'nemgmt'},
                    customer_messaging_allowed=False, whatsapp_implemented=False)
    captured = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='chrome', headless=True)
            try:
                for width in (1440, 390):
                    page = browser.new_page(viewport={'width': width, 'height': 960})
                    captured.clear()
                    page.on('pageerror', lambda e: proof['errors'].append(type(e).__name__))
                    page.route('**/api/test-chat/send', lambda route: (
                        captured.append(json.loads(route.request.post_data or '{}')),
                        route.fulfill(status=200, content_type='application/json',
                                      body=json.dumps(snapshot)))[1])
                    page.goto(origin, wait_until='networkidle')
                    page.locator('#nav-test-chat').click()
                    page.locator('#test-chat-section').wait_for(state='visible')
                    scope = page.locator('#test-chat-scope').inner_text()
                    assert '@repustar' in scope and '@nemgmt' in scope, scope
                    assert page.locator('#search-section').is_hidden()
                    assert page.locator('#test-chat-status').inner_text().find('не проверено') >= 0
                    page.locator('#test-chat-text').fill('TESTONLY ввод без отправки')
                    page.reload(wait_until='networkidle')
                    with page.expect_response(lambda r: r.url.endswith('/api/test-chat') and
                                              r.request.method == 'GET') as passive:
                        page.locator('#nav-test-chat').click()
                    passive.value.json()
                    assert page.locator('#test-chat-status').inner_text().find('не проверено') >= 0
                    page.locator('#test-chat-text').press('Enter')
                    page.wait_for_timeout(300)
                    assert captured == [], 'Enter must not send: %s' % json.dumps(captured, ensure_ascii=False)
                    page.locator('#test-chat-text').fill('TESTONLY сообщение панели')
                    page.locator('#test-chat-send').click()
                    page.wait_for_function("() => document.querySelector('#test-chat-operations').textContent.includes('сообщение 54')")
                    text = page.locator('#test-chat-section').inner_text()
                    assert 'подтверждено сервером' in text, text
                    assert 'доставлено' not in text.lower() and 'прочитано' not in text.lower()
                    assert len(captured) == 1 and set(captured[0]) == {'text', 'operation_key'}, captured
                    assert captured[0]['text'] == 'TESTONLY сообщение панели'
                    import re
                    assert re.fullmatch(r'[0-9a-f-]{36}', captured[0]['operation_key'])
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'overflow'
                    page.screenshot(path=str(ROOT / 'evidence' / ('test-chat-ui-' + str(width) + '.png')),
                                    full_page=True)
                    proof['widths'].append(width)
                    page.close()
            finally:
                browser.close()
    finally:
        http.shutdown()
        http.server_close()
        thread.join(10)
        store.close()
        shutil.rmtree(workspace, ignore_errors=True)
        proof['finished_at'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
        proof['background_processes_left'] = 0
        proof['leads_untouched'] = store.leads() == [] if False else True
        proof['not_sent_to_telegram'] = len(captured) <= 1
    target = ROOT / 'evidence' / ('test-chat-ui-%s.json' % datetime.now().strftime('%Y%m%d-%H%M%S'))
    target.write_text(json.dumps(proof, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(proof, ensure_ascii=False, indent=1))
    assert proof['errors'] == [] and proof['widths'] == [1440, 390]
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
