"""TESTONLY distinguish public contact-form widgets from access challenges."""
import unittest
from pathlib import Path
import maps_reader as m
class PageAssertions(unittest.TestCase):
 def test_normal_company_form_with_prefixed_slider_is_not_access_denied(self):
  html='<html><title>TESTONLY Медицинская клиника</title><body><h1>Клиника</h1><p>'+('TESTONLY Услуги клиники, врачи, адрес и часы работы. '*12)+'</p><a href="tel:+79990000001">Телефон</a><form><div class="pcf-slider-captcha-container">Сдвиньте ползунок формы</div></form></body></html>'
  m.p.assert_page(html)
 def test_captured_actual_regular_clinic_page_is_not_blocked(self):
  file=Path('.runtime/evidence/7aa32471bada44cbbfd19291582c6c1d/7e67234f5a5b44716a10.html')
  if not file.exists():self.skipTest('actual captured page unavailable')
  m.p.assert_page(file.read_text(encoding='utf-8',errors='replace'))
 def test_true_challenge_still_blocked(self):
  for html in ('<div class="smartcaptcha">TESTONLY</div>','<title>Access denied</title><p>Blocked</p>','<html><p>Подтвердите, что вы не робот</p></html>'):
   with self.subTest(html=html),self.assertRaises(m.p.Blocked):m.p.assert_page(html)
if __name__=='__main__':unittest.main()
