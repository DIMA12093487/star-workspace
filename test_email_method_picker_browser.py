"""TESTONLY intercepted requests: never real credentials or provider login."""
import unittest
from test_history_workspace_browser import HistoryWorkspace
class EmailMethodPicker(HistoryWorkspace):
 def test_new_card_services_manual_and_case(self):
  p=self.page;accounts=[];sent=[]
  choices=[dict(id='google',name='Google / Gmail',available=True),dict(id='yandex',name='Яндекс Почта',available=False,reason='Нужно OAuth-приложение.'),dict(id='mailru',name='Mail.ru',available=False,reason='Нужно OAuth-приложение.')]
  def route(r):
   if r.request.method=='POST':
    if r.request.url.endswith('/accounts'):
     accounts.append(dict(id='e'*32,phase='disconnected',provider='email',manual_supported=True,oauth_providers=choices));r.fulfill(json={'account':accounts[-1]})
    elif r.request.url.endswith('/start'):
     sent.append(r.request.post_data_json);r.fulfill(json={'phase':'error','manual_supported':True,'oauth_providers':choices})
    else:r.fulfill(json={})
   else:r.fulfill(json={'accounts':accounts} if r.request.url.endswith('/accounts') else accounts[0])
  p.route('**/api/account-connections/email/accounts**',route)
  p.goto('http://testonly.invalid/#/connections?provider=email');p.get_by_role('button',name='Добавить аккаунт',exact=True).click()
  card=p.locator('.aw-card');self.assertEqual(card.locator('h2').inner_text(),'Новый аккаунт')
  self.assertEqual(card.locator('input').count(),0)
  self.assertEqual(card.locator('select.aw-service-select option').all_text_contents(),['Выберите сервис','Google / Gmail','Яндекс Почта','Mail.ru'])
  card.locator('select.aw-service-select').select_option('yandex');self.assertTrue(card.get_by_text('Нужно OAuth-приложение.',exact=True).is_visible())
  self.assertTrue(card.get_by_role('button',name='Войти через Яндекс Почта').is_disabled());self.assertEqual(sent,[])
  card.get_by_role('button',name='Подключить вручную',exact=True).click()
  self.assertTrue(card.get_by_label('Пароль приложения',exact=True).is_visible())
  self.assertEqual(card.get_by_label('Пароль приложения',exact=True).get_attribute('type'),'password')
  for name,value in {'Почта':'fixture@example.invalid','Пароль приложения':'TESTONLY-NOT-A-CREDENTIAL','Сервер IMAP':'imap.example.invalid','Сервер SMTP':'smtp.example.invalid'}.items():card.get_by_label(name,exact=True).fill(value)
  card.get_by_role('button',name='Подключить',exact=True).click()
  p.wait_for_timeout(100);self.assertEqual(sent,[dict(method='manual',email='fixture@example.invalid',password='TESTONLY-NOT-A-CREDENTIAL',imap_host='imap.example.invalid',imap_port=993,smtp_host='smtp.example.invalid',smtp_port=465)])
  self.assertEqual(card.get_by_label('Пароль приложения',exact=True).input_value(),'')
  for width in (320,390,768,1440):
   p.set_viewport_size({'width':width,'height':1100});self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
  self.assertEqual(self.errors,[])
if __name__=='__main__':unittest.main()
