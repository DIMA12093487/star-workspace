"""Real JS readiness and safe session-health boundary, entirely offline."""
import json
import math
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote
from bs4 import BeautifulSoup
import google_maps_reader as g
import server

ROOT=Path(__file__).resolve().parent

class HealthBoundary(unittest.TestCase):
    def test_public_health_projection_is_allowlisted(self):
        result=server.google_maps_auth_response(dict(phase='connected',connected=True,checked_at=1234.5,
                    health='stale',cookies='SECRET_TESTONLY',name='PRIVATE_TESTONLY'))
        self.assertEqual(result.get('checked_at'),1234.5)
        self.assertEqual(result.get('health'),'stale')
        self.assertNotIn('SECRET_TESTONLY',str(result));self.assertNotIn('PRIVATE_TESTONLY',str(result))
        for bad in [True,-1,float('nan'),'secret']:
            value=server.google_maps_auth_response(dict(phase='connected',connected=True,checked_at=bad,health='secret'))
            self.assertNotIn('checked_at',value);self.assertNotIn('health',value)

    def test_production_reader_updates_only_its_auth_service(self):
        with tempfile.TemporaryDirectory() as folder:
            store=server.Store(folder);manager=server.Manager(store)
            try:
                reader=manager._production_google_reader(Path(folder)/'evidence'/'TESTONLY')
                reader.session_health_callback(False)
                self.assertEqual(manager.google_maps_auth.status()['health'],'unconfirmed')
            finally:manager.close();store.close()

class RealReadiness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        cls.pw=sync_playwright().start();cls.browser=cls.pw.chromium.launch(channel='chrome',headless=True)
    @classmethod
    def tearDownClass(cls):
        cls.browser.close();cls.pw.stop()

    def check(self,url,html):
        context=self.browser.new_context();page=context.new_page()
        def route(r):
            if r.request.is_navigation_request() and r.request.url==url:r.fulfill(status=200,content_type='text/html; charset=utf-8',body=html)
            else:r.abort()
        context.route('**/*',route)
        try:
            page.goto(url,wait_until='domcontentloaded')
            transport=g.PublicBrowserTransport()
            transport._wait_detail(page,url)
        finally:context.close()

    def test_delayed_owned_metrics_ready_in_actual_javascript(self):
        name='TESTONLY Компания'
        url='https://www.google.com/maps/place/'+quote(name)+'/data=!1s0xabc:0x1'
        html='<main role="main" aria-label="'+name+'"><div class="TIHn2"><h1>'+name+'</h1></div><button data-item-id="address">Москва</button></main><script>setTimeout(()=>{let e=document.createElement("button");e.setAttribute("aria-label","23 отзыва");document.querySelector(".TIHn2").append(e)},50)</script>'
        self.check(url,html)

    def test_authenticated_limited_notice_opens_its_actual_info_button(self):
        from google_maps_auth import LoginBrowser
        context=self.browser.new_context();page=context.new_page()
        html='''<a href="https://accounts.google.com/SignOutOptions">TESTONLY account</a><main role="main"><div role="feed"><a href="https://www.google.com/maps/place/TESTONLY/">TESTONLY</a></div><div class="S3H0Nb">Это ограниченная версия Google Карт. <button aria-label="Узнайте больше об ограниченной версии" onclick="document.querySelector('[role=dialog]').hidden=false">Подробнее…</button></div></main><div role="dialog" hidden>TESTONLY public restriction</div>'''
        context.route('**/*',lambda r:r.fulfill(status=200,content_type='text/html; charset=utf-8',body=html) if r.request.is_navigation_request() else r.abort())
        try:
            verifier=LoginBrowser.__new__(LoginBrowser);verifier.page=page
            result=verifier.source_access('https://www.google.com/maps/search/TESTONLY/')
            self.assertTrue(result['signed_in']);self.assertTrue(result['limited'])
            self.assertEqual(result['notice'],'TESTONLY public restriction')
        finally:context.close()

    def test_limited_info_new_tab_does_not_erase_source_limitation(self):
        from google_maps_auth import LoginBrowser
        context=self.browser.new_context();page=context.new_page()
        html='''<a href="https://accounts.google.com/SignOutOptions">TESTONLY account</a><main role="main"><div role="feed"><a href="https://www.google.com/maps/place/TESTONLY/">TESTONLY</a></div><div class="S3H0Nb">Это ограниченная версия Google Карт. <button aria-label="Узнайте больше об ограниченной версии" onclick="window.open('https://support.google.com/maps/answer/99999999','_blank')">Подробнее…</button></div></main>'''
        context.route('**/*',lambda r:r.fulfill(status=200,content_type='text/html; charset=utf-8',body=html) if r.request.is_navigation_request() else r.abort())
        try:
            verifier=LoginBrowser.__new__(LoginBrowser);verifier.page=page
            result=verifier.source_access('https://www.google.com/maps/search/TESTONLY/')
            self.assertTrue(result['limited'])
            self.assertEqual(result['notice_url'],'https://support.google.com/maps/answer/99999999')
        finally:context.close()

    def test_saved_main_cards_execute_readiness_without_recommendation_metrics(self):
        folder=ROOT/'.runtime/evidence/36c47ebff89e418a924652dcb49ee3fb'
        paths=sorted(p for p in folder.glob('*.json') if p.with_suffix('.html').exists())
        if not paths:self.skipTest('Captured job unavailable')
        count=0
        for p in paths:
            data=json.loads(p.read_text(encoding='utf8'));url=data.get('url','')
            if '/maps/place/' not in url:continue
            soup=BeautifulSoup(p.with_suffix('.html').read_text(encoding='utf8'),'html.parser')
            main=soup.select('[role="main"]')
            body=''.join(str(e) for e in main)
            stripped=BeautifulSoup(body,'html.parser')
            for e in stripped.select('script,style,iframe,link'):e.decompose()
            with self.subTest(capture=p.name):self.check(url,'<html><body>'+str(stripped)+'</body></html>')
            count+=1
        self.assertEqual(count,11)

if __name__=='__main__':unittest.main()
