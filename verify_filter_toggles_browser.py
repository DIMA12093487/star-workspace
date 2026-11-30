"""TESTONLY browser/HTTP verification on port 0 and scratch data, never production.
No account access, Google calls, outbound traffic, imports or messaging.
The injected source is explicitly empty; no fabricated company results.
"""
import json
import os
from pathlib import Path
import tempfile
import threading
import urllib.request

import maps_reader as maps
import server
from playwright.sync_api import sync_playwright, expect


def main():
    scratch = Path('C:/Users/coolf/AppData/Local/hermes/cache/scratch')
    scratch.mkdir(parents=True, exist_ok=True)
    artifact = scratch / 'filter-toggles-browser.png'
    with tempfile.TemporaryDirectory(prefix='filter-toggles-TESTONLY-', dir=scratch) as tmp:
        store = server.Store(Path(tmp))
        calls = []
        def empty_source(url):
            assert url.startswith('https://yandex.ru/maps/'), url
            calls.append(url)
            return '{"total":0}'  # Explicit offline empty SSR, not real search evidence.
        manager = server.Manager(store, reader_factory=lambda path: maps.Reader(fetch=empty_source, sheets=lambda: set()))
        http = server.make_server(manager, port=0)
        thread = threading.Thread(target=http.serve_forever)
        thread.start()
        origin = 'http://127.0.0.1:' + str(http.server_port)
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel='chrome', headless=True)
                try:
                    context = browser.new_context(viewport={'width': 1440, 'height': 1200})
                    requests = []
                    errors = []
                    def guard(route):
                        url = route.request.url
                        if url.startswith(origin + '/'):
                            requests.append((route.request.method, url[len(origin):]))
                            route.continue_()
                        else:
                            errors.append('Unexpected external request: ' + url)
                            route.abort()
                    context.route('**/*', guard)
                    page = context.new_page()
                    page.on('pageerror', lambda error: errors.append(str(error)))
                    page.goto(origin, wait_until='networkidle')
                    expect(page.locator('#start')).to_be_enabled()
                    assert not [r for r in requests if r[0] != 'GET']
                    page.locator('#preset-review-agency').click()
                    expect(page.locator('#branches-enabled')).to_be_checked()
                    expect(page.locator('#rating-enabled')).to_be_checked()
                    expect(page.locator('#branches-min')).to_have_value('4')
                    expect(page.locator('#filter-rating-max')).to_have_value('4.2')
                    page.locator('#filter-reviews').fill('100')
                    page.locator('#filter-site').select_option('with')
                    for toggle, fields in [
                        ('rating-enabled', ['filter-rating', 'filter-rating-max']),
                        ('reviews-enabled', ['filter-reviews']),
                        ('branches-enabled', ['branches-min']),
                        ('site-enabled', ['filter-site', 'without-site']),
                    ]:
                        page.locator('#' + toggle).uncheck()
                        for field in fields:
                            expect(page.locator('#' + field)).to_be_disabled()
                    page.locator('#filter-phone').check()
                    page.locator('#hide-networks').check()
                    expect(page.locator('#filter-networks')).to_be_checked()
                    page.reload(wait_until='networkidle')
                    for toggle in ['rating-enabled', 'reviews-enabled', 'branches-enabled', 'site-enabled']:
                        expect(page.locator('#' + toggle)).not_to_be_checked()
                    expect(page.locator('#filter-rating-max')).to_have_value('4.2')
                    expect(page.locator('#branches-min')).to_have_value('4')
                    expect(page.locator('#filter-reviews')).to_have_value('100')
                    expect(page.locator('#filter-site')).to_have_value('with')
                    expect(page.locator('#filter-phone')).to_be_checked()
                    expect(page.locator('#hide-networks')).to_be_checked()
                    expect(page.locator('#filter-networks')).to_be_checked()
                    # Real HTTP job settings + persisted readback; no fake business rows.
                    with page.expect_response(lambda r: r.url == origin + '/api/jobs' and r.request.method == 'POST') as response:
                        page.locator('#start').click()
                    assert response.value.status == 201, response.value.text()
                    job_id = response.value.json()['id']
                    manager.join()
                    with urllib.request.urlopen(origin + '/api/jobs/' + job_id) as readback:
                        job = json.load(readback)
                    settings = job['settings']
                    assert all(settings[k] is False for k in ['rating_enabled', 'reviews_enabled', 'branches_enabled', 'site_enabled'])
                    assert (settings['rating_max'], settings['branches_min'], settings['reviews_min'], settings['site_mode']) == (4.2, 4, 100, 'with')
                    assert settings['phone_required'] and settings['hide_networks']
                    assert job['results'] == []
                    # Select saved history after deliberately changing the form.
                    page.locator('#refresh').click()
                    expect(page.locator('#history option[value="' + job_id + '"]')).to_have_count(1)
                    page.locator('#preset-review-agency').click()
                    page.select_option('#history', job_id)
                    page.locator('#history').dispatch_event('change')
                    expect(page.locator('#rating-enabled')).not_to_be_checked()
                    expect(page.locator('#branches-enabled')).not_to_be_checked()
                    expect(page.locator('#filter-rating-max')).to_be_disabled()
                    page.locator('#reset-filters').click()
                    for toggle in ['rating-enabled', 'reviews-enabled', 'branches-enabled', 'site-enabled', 'filter-phone', 'hide-networks', 'filter-networks']:
                        expect(page.locator('#' + toggle)).not_to_be_checked()
                    expect(page.locator('#branches-min')).to_have_value('1')
                    page.locator('#preset-review-agency').click()
                    expect(page.locator('#filter-rating-max')).to_be_enabled()
                    expect(page.locator('#branches-min')).to_be_enabled()
                    page.locator('#filter-rating-max').scroll_into_view_if_needed()
                    page.screenshot(path=str(artifact), full_page=True)
                    assert not errors, errors
                    mutations = [path for method, path in requests if method != 'GET']
                    assert mutations == ['/api/jobs'], mutations
                    assert len(calls) == 1, calls
                    print(json.dumps({'browser': 'Chrome headless', 'origin': origin, 'checks': ['six toggle semantics', 'disabled controls', 'retained thresholds across reload', 'mirrored network controls', 'real HTTP persisted settings', 'history restores switches', 'reset neutralizes filters', 'preset explicitly enables rating/branches'], 'results': 0, 'external_requests': 0, 'page_errors': errors, 'mutations': mutations, 'source': 'TESTONLY explicit empty SSR, no live search', 'screenshot': str(artifact)}, ensure_ascii=False, indent=2))
                finally:
                    browser.close()
        finally:
            http.shutdown()
            http.server_close()
            thread.join(3)
            manager.close()
            store.close()
    import socket
    assert not Path(tmp).exists(), 'Scratch workspace still exists'
    try:
        probe = socket.create_connection(('127.0.0.1', http.server_port), timeout=1)
    except OSError:
        pass
    else:
        probe.close()
        raise AssertionError('Ephemeral listener still accepts connections')
    print('Verified: ephemeral listener closed; scratch workspace removed.')


if __name__ == '__main__':
    main()
