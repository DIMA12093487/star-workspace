"""Actual browser -> actual temp HTTP server -> real preparation -> persisted cards.
Only source-page fetch is a controlled offline fixture; no business/account actions.
"""
import json,threading,unittest
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright,expect
from test_selected_contact_refresh import SelectedRefreshTests
ROOT=Path(__file__).resolve().parent
STAGE=ROOT/'.staging/selected-contact-refresh/web'
class SelectedRefreshIntegratedBrowser(unittest.TestCase):
 def test_actual_click_preparation_progress_and_persisted_projection(self):
  fixture=SelectedRefreshTests();fixture.setUp();release=threading.Event();calls=[];posts=[]
  try:
   saved=fixture.store.get(fixture.job['id']);rows=saved['results'];rows.append(dict(rows[0],key='org:3',name='Unselected company',site='https://never-fetch.example/'))
   chain='https://yandex.ru/maps/chain/fixture/99/'
   for i,row in enumerate(rows[:2],1):
    row.update(maps_url='https://yandex.ru/maps/org/'+str(i)+'/',address='Москва, улица '+str(i),city='Москва',chain_id='99',rating=4.9,reviews=10,exact_city_count=77,branches_min=77,branches_exact=True,branch_scope='city')
   def business(i):
    return dict(id=str(i),title='Fixture '+str(i),fullAddress='Москва, улица '+str(i),status='open',chain=dict(id='99',url=chain),ratingData=dict(ratingValue=3.7 if i==1 else 4.2,reviewCount=42 if i==1 else 28),url='https://fresh-'+str(i)+'.example/')
   source_pages={row['maps_url']:'<script>'+json.dumps(business(i))+'</script>' for i,row in enumerate(rows[:2],1)}
   source_pages[chain]='<script>'+json.dumps([business(1),business(2)])+'</script>'
   fixture.store.update(saved['id'],dict(results=rows))
   original=fixture.store.get(saved['id'])
   def public_fetch(url):
    calls.append(url)
    if url in source_pages:return source_pages[url]
    if url=='https://fresh-2.example/':
     if not release.wait(15):raise RuntimeError('fixture release deadline')
     return '<html><a href="mailto:second-fresh@example.org">Email</a></html>'
    if url=='https://fresh-1.example/':return '<html><a href="mailto:first-fresh@example.org">Email</a></html>'
    raise AssertionError('Unselected or unexpected source requested: '+url)
   fixture.manager.contact_refresh.fetch=public_fetch
   with sync_playwright() as pw:
    browser=pw.chromium.launch(channel='chrome',headless=True)
    try:
     context=browser.new_context(viewport=dict(width=1440,height=1050));page=context.new_page();errors=[]
     page.on('pageerror',lambda e:errors.append(str(e)))
     def route(r):
      u=urlsplit(r.request.url);path=u.path
      if u.netloc!=urlsplit(fixture.base).netloc:return r.abort()
      if path.startswith('/api/'):
       if path in ('/api/jobs','/api/contact-refresh'):
        if r.request.method=='POST':
         self.assertEqual(path,'/api/contact-refresh');posts.append(r.request.post_data_json)
        return r.continue_()
       if r.request.method!='GET':raise AssertionError('Unexpected external action: '+path)
       return r.fulfill(json=dict(connected=False,items=[],accounts=[],templates=[]))
      if path in ('/','/yandex-maps-parser/history'):
       return r.fulfill(body=(STAGE/'simple-parser.html').read_bytes(),content_type='text/html')
      asset=STAGE/path.lstrip('/')
      if asset.is_file():return r.fulfill(body=asset.read_bytes(),content_type='text/javascript' if path.endswith('.js') else 'text/css')
      return r.continue_()
     context.route('**/*',route)
     page.goto(fixture.base+'/yandex-maps-parser/history')
     expect(page.locator('#all-history-rows tr')).to_have_count(3)
     button=page.get_by_role('button',name='Обновить карточки',exact=True);expect(button).to_be_disabled()
     for key in ('org:1','org:2'):page.locator('#all-history-rows input[data-key="'+key+'"]').check()
     expect(button).to_be_enabled();button.click()
     expect(page.locator('#contact-refresh-percent')).to_have_text('50%')
     expect(button).to_be_disabled();self.assertEqual(posts,[dict(kind='maps',keys=['org:1','org:2'])])
     page.reload();expect(page.locator('#contact-refresh-percent')).to_have_text('50%');expect(button).to_be_disabled()
     release.set()
     expect(page.locator('#contact-refresh-percent')).to_have_text('100%')
     expect(page.locator('#all-history-rows')).to_contain_text('first-fresh@example.org')
     expect(page.locator('#all-history-rows')).to_contain_text('second-fresh@example.org')
     expect(button).to_be_enabled();self.assertEqual(errors,[])
     screenshot=ROOT/'.staging/selected-contact-refresh/screenshots/real-http-integrated.png'
     page.locator('#contact-refresh-toolbar').scroll_into_view_if_needed();page.screenshot(path=str(screenshot),full_page=True)
     self.assertEqual(calls,['https://yandex.ru/maps/org/1/',chain,'https://fresh-1.example/','https://yandex.ru/maps/org/2/',chain,'https://fresh-2.example/'])
     status,done=fixture.request('/api/contact-refresh');self.assertEqual(status,200);self.assertEqual(done['status'],'completed');self.assertEqual(done['processed'],2)
     projected=fixture.request('/api/jobs')[1][0]['results'];self.assertEqual(projected[2],original['results'][2])
     for i,result in enumerate(projected[:2],1):
      self.assertEqual(result['rating'],3.7 if i==1 else 4.2)
      self.assertEqual(result['reviews'],42 if i==1 else 28)
      self.assertEqual(result['site'],'https://fresh-'+str(i)+'.example/')
      self.assertEqual(result['branches_min'],2)
      self.assertFalse(result['branches_exact'])
      self.assertIsNone(result.get('exact_city_count'))
      self.assertIn('old@example.org',result['emails'])
      visible=page.locator('#all-history-rows tr').filter(has=page.locator('input[data-key="org:'+str(i)+'"]'))
      expect(visible).to_contain_text('Найдено 2')
      expect(visible.locator('a[href="https://fresh-'+str(i)+'.example/"]')).to_be_visible()
     self.assertEqual(fixture.store.get(saved['id']),original)
     fixture.manager.contact_refresh.thread.join()
     from contact_refresh import ContactRefresh
     self.assertEqual(ContactRefresh(fixture.manager).latest()['percent'],100)
     print(json.dumps(dict(actual_browser_http_verified=True,processed=done['processed'],percent=done['percent'],source_fixture_requests=len(calls),unselected_unchanged=True,original_job_unchanged=True,screenshot=str(screenshot))))
    finally:release.set();browser.close()
  finally:release.set();fixture.tearDown()
if __name__=='__main__':unittest.main()
