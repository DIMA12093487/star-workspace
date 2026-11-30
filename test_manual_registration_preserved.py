"""TESTONLY: contact display redesign must preserve explicit Telegram checking."""
import unittest
from test_unified_parser_browser import Unified,A

class ManualRegistration(Unified):
 def test_explicit_check_keeps_saved_phone_and_source_job(self):
  self.jobs=[{'id':A,'kind':'maps','status':'completed','settings':{'query':'TESTONLY','city':'Москва'},'results':[{'key':'org:101','name':'TESTONLY Contact','phones':['+7 (999) 000-00-00']}],'progress':{},'summary':{},'errors':[]}]
  sent=[]
  def check(r):sent.append(r.request.post_data_json);r.fulfill(json={'status':'not_found','exists':None})
  self.page.route('**/api/registration/check',check);self.open()
  self.page.locator('#rows .company-name').click()
  self.page.get_by_text('Проверить Telegram по номеру',exact=True).click()
  button=self.page.get_by_role('button',name='Проверить Telegram · +7 (999) 000-00-00',exact=True)
  self.assertEqual(button.count(),1,'redesign removed manual Telegram registration action')
  self.assertEqual(sent,[]);button.click()
  self.page.wait_for_function("() => document.getElementById('details-body').textContent.includes('Не найден')")
  self.assertEqual(sent,[{'source':'job','job_id':A,'key':'org:101','provider':'telegram','phone':'+7 (999) 000-00-00'}]);self.assertEqual(self.errors,[])

if __name__=='__main__':unittest.main()
