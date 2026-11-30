"""TESTONLY: progress copy; intercepted HTTP, no production writes."""
from test_history_workspace_browser import HistoryWorkspace


class ProgressInformation(HistoryWorkspace):
    def test_information_percent_tracks_processed_rows_including_partial(self):
        p = self.page
        self.page.route('**/api/jobs', lambda r: r.fulfill(json=[self.job]))
        for ready, partial, expected in [(0, 0, 0), (3, 2, 50), (10, 0, 100)]:
            rows = [dict(key='org:'+str(i), org_id=str(i), name='TESTONLY '+str(i),
                         address='Москва, Тестовая, '+str(i),
                         preparation_status='ready' if i<ready else 'partial' if i<ready+partial else 'pending')
                    for i in range(10)]
            self.job.update(status='running', results=rows,
                            settings=dict(query='TESTONLY', city='Москва', limit=10),
                            progress=dict(stage='preparing', shortlisted=10, prepared=ready))
            p.goto('http://testonly.invalid/')
            text = '100% · Собираем информацию — '+str(expected)+'%'
            p.wait_for_function('(text)=>document.querySelector("#progress-percent").textContent===text', arg=text)
            for width in (320, 390, 1440):
                p.set_viewport_size({'width':width, 'height':1000})
                self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
        self.assertEqual(self.errors, [])
        self.assertEqual(self.writes, [])

    def test_information_copy_only_at_full_active_progress(self):
        p = self.page
        self.page.route('**/api/jobs', lambda r: r.fulfill(json=[self.job]))
        row = dict(key='org:1', org_id='1', name='TESTONLY', address='Москва, Тестовая, 1')
        for status, count, expected in [('running', 1, '100% · Собираем информацию — 0%'),
                                         ('running', 0, '0%'),
                                         ('completed', 1, '100%'),
                                         ('failed', 1, '100%'),
                                         ('cancelled', 1, '100%')]:
            self.job.update(status=status, results=[row] if count else [], settings=dict(query='TESTONLY', city='Москва', limit=1))
            p.goto('http://testonly.invalid/')
            p.wait_for_function('(text)=>document.querySelector("#progress-percent").textContent===text', arg=expected)
            self.assertEqual(p.locator('#progress').get_attribute('max'), '100')
            for width in (390, 1440):
                p.set_viewport_size({'width':width, 'height':1000})
                self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
        self.assertEqual(self.errors, [])
        self.assertEqual(self.writes, [])
