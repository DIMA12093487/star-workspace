"""Read-only real-browser CRM startup regression; never creates production fixtures."""
import json,sys
from playwright.sync_api import sync_playwright

def verify(url='http://127.0.0.1:8766/crm'):
 errors=[]
 with sync_playwright() as p:
  browser=p.chromium.launch(channel='chrome',headless=True)
  try:
   page=browser.new_page(viewport={'width':1440,'height':1000});page.on('pageerror',lambda e:errors.append(str(e)));page.goto(url)
   page.locator('[data-view=customers]').wait_for(timeout=6000)
   assert 'Открываем рабочее пространство' not in page.locator('body').inner_text()
   for view in ('customers','funnel','tasks','analytics','access','today'):
    page.locator('[data-view='+view+']').click();page.locator('main h1').wait_for()
    assert not errors,errors
   for width in (1440,390):
    page.set_viewport_size({'width':width,'height':1000})
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),('overflow',width)
   response=page.request.get(url.split('/crm')[0]+'/api/crm/workspace');assert response.ok
   workspace=response.json()
   return dict(startup_ready=True,views_checked=6,customers=len(workspace['customers']),javascript_errors=errors,widths=[1440,390],production_writes=False)
  finally:browser.close()
if __name__=='__main__':print(json.dumps(verify(sys.argv[1] if len(sys.argv)>1 else 'http://127.0.0.1:8766/crm'),ensure_ascii=False))
