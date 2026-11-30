"""TESTONLY compact branch/email UI, every HTTP request intercepted."""
import json,unittest
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright
from test_history_console_browser import row,job
ROOT=Path(__file__).resolve().parent

class BranchMailBrowser(unittest.TestCase):
 def test_current_and_history_show_sourced_branches_maps_emails_and_problem_points(self):
  record=row('org:101','TESTONLY Network')|{'city':'Москва','maps_url':'https://yandex.ru/maps/org/testonly/101/','site':'https://fixture.testonly.example/','emails':['business@fixture.testonly.example'],'chain_id':'TESTONLY-chain','branch_scope':'city','branches_min':3,'branches_exact':False}
  def branch(i,rating):return {'org_id':str(i),'chain_id':record['chain_id'],'address':f'Москва, TESTONLY улица, {i}','maps_url':f'https://yandex.ru/maps/org/testonly/{i}/','rating':rating,'reviews':4,'status':'open','source_url':'https://yandex.ru/maps/213/moscow/search/TESTONLY/','checked_at':'2026-10-22T00:00:00Z'}
  record['branch_evidence']=[branch(101,3.5),branch(102,3.9000000953674316),branch(103,5)]
  saved=job('a'*32,'TESTONLY','completed',[record],'2026-10-22T00:00:00Z');errors=[];unexpected=[]
  with sync_playwright() as p:
   browser=p.chromium.launch(channel='chrome',headless=True)
   try:
    page=browser.new_page(viewport={'width':1680,'height':1100});page.set_default_timeout(7000)
    def route(route):
     req=route.request;path=urlparse(req.url).path
     if req.method!='GET' or not req.url.startswith('http://127.0.0.1:8873/'):unexpected.append(req.url);route.abort();return
     if path=='/api/jobs':route.fulfill(json=[saved]);return
     if path in ('/','/simple-parser.js','/simple-parser.css'):
      name='simple-parser.html' if path=='/' else path[1:];route.fulfill(body=(ROOT/'web'/name).read_text(encoding='utf-8'),content_type={'html':'text/html','js':'text/javascript','css':'text/css'}[name.rsplit('.',1)[1]]);return
     unexpected.append(path);route.abort()
    page.route('**/*',route);page.on('pageerror',lambda e:errors.append(str(e)));page.goto('http://127.0.0.1:8873/',wait_until='networkidle')
    page.wait_for_function('() => document.getElementById("rows").children.length===1')
    self.assertEqual(page.locator('#rows tr .branch-count').inner_text(),'≥3')
    for tbody in ('#rows','#all-history-rows'):
     self.assertEqual(page.locator(tbody+' a.maps-link').get_attribute('href'),record['maps_url'])
     self.assertEqual(page.locator(tbody+' a.email-link').inner_text(),'business@fixture.testonly.example')
     self.assertTrue(page.locator(tbody+' a.email-link').get_attribute('href').startswith('mailto:business@'))
     self.assertEqual(page.locator(tbody+' a.problem-link').first.get_attribute('href'),record['branch_evidence'][0]['maps_url'])
    page.locator('#rows .problem-more').click()
    self.assertEqual(page.locator('#details-body .problem-list li').count(),2)
    self.assertIn('3,9',page.locator('#details-body .problem-list').inner_text())
    page.locator('#details-close').click();page.locator('#view-history').click()
    self.assertTrue(page.locator('#all-history-rows .branch-count').is_visible())
    for w in (1680,1440,1024,768,390,320):
     page.set_viewport_size({'width':w,'height':1100});self.assertTrue(page.evaluate('document.documentElement.scrollWidth<=document.documentElement.clientWidth+1'),w)
    self.assertNotIn('Низкий рейтинг и мало отзывов',page.locator('body').inner_text())
    self.assertNotIn('До 6 проходов: основной запрос',page.locator('body').inner_text())
    self.assertNotIn('Результаты будут появляться по мере поиска',page.locator('body').inner_text())
    self.assertEqual(errors,[]);self.assertEqual(unexpected,[])
   finally:browser.close()

if __name__=='__main__':unittest.main()
