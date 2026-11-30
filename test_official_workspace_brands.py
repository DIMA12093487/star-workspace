"""TESTONLY official asset references; all requests intercepted."""
from pathlib import Path
from test_history_workspace_browser import HistoryWorkspace
ROOT=Path(__file__).resolve().parent
class OfficialBrands(HistoryWorkspace):
 def test_official_source_assets_and_navigation_icons(self):
  p=self.page
  p.route('**/brand-*',lambda r:r.fulfill(body=(ROOT/'web'/r.request.url.rsplit('/',1)[-1]).read_bytes()))
  p.goto('http://testonly.invalid/')
  for key,extension in [('yandex','svg'),('google','ico'),('2gis','png'),('avito','ico'),('telegram','svg')]:
   img=p.locator('#provider-'+key+' img.source-logo')
   self.assertEqual(img.count(),1)
   self.assertEqual(img.get_attribute('src'),'/brand-'+key+'.'+extension)
  for selector in ['#telegram-account-service','#whatsapp-account-service','#email-account-service']:
   self.assertEqual(p.locator(selector+' .source-logo').count(),1)
  self.assertGreaterEqual(p.locator('#workspace-sidebar .tool-logo').count(),1)
  self.assertEqual(self.errors,[])
