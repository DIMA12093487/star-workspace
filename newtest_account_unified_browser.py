"""Staged UI only; all requests intercepted, strict CSP, no provider network."""
import base64
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
STAGE=ROOT/'.staging/workspace-unification/web'
PNG=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aU1sAAAAASUVORK5CYII=')
class UnifiedAccounts(unittest.TestCase):
 def setUp(self):
  self.pw=sync_playwright().start();self.browser=self.pw.chromium.launch(channel='chrome',headless=True)
  self.page=self.browser.new_page(viewport={'width':1440,'height':960});self.page.set_default_timeout(3500)
  self.accounts=[dict(id='one',label='Рабочий аккаунт',name='Тестовый профиль',phone='+79991234567',phase='connected',revision=0,avatar_kind='provider_photo',avatar_revision='a'*64,avatar_url='/api/account-connections/telegram/accounts/one/avatar'),dict(id='two',label='Резервный аккаунт',phase='disconnected',session_saved=True,stale=True)]
  self.posts=[];self.errors=[];self.hold=None;self.pending=[];self.conflict=False;self.avatar_hits=0
  self.page.on('pageerror',lambda e:self.errors.append(str(e)))
  def route(r):
   path=urlsplit(r.request.url).path
   if path=='/':return r.fulfill(content_type='text/html',headers={'Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' blob:; connect-src 'self'; font-src 'self'"},body='<html lang="ru"><meta charset="utf-8"><link rel="stylesheet" href="/theme.css"><link rel="stylesheet" href="/account-workspace.css"><section id="account-connections"></section><script src="/account-workspace.js"></script></html>')
   if path=='/theme.css':return r.fulfill(content_type='text/css',body='@font-face{font-family:Golos;src:url(/golos.woff2)}:root{--text:#eeeaf0;--muted:#a9a4af;--line:#ffffff1c;--panel:#222027;--amber:#e58baa;--accent-soft:#e58baa15;--danger:#ff9d9d}body{margin:24px;background:#17151b;color:var(--text);font-family:Golos,sans-serif} @media(max-width:480px){body{margin:12px}}')
   if path=='/golos.woff2':
    fonts=list((ROOT/'web').rglob('*golos*.woff2'))
    return r.fulfill(content_type='font/woff2',body=fonts[0].read_bytes()) if fonts else r.fulfill(status=404)
   if path in ('/account-workspace.js','/account-workspace.css'):return r.fulfill(content_type='text/javascript' if path.endswith('js') else 'text/css',body=(STAGE/path[1:]).read_bytes())
   if not path.startswith('/api/account-connections/'):self.errors.append('unexpected network');return r.abort()
   if r.request.method=='POST':self.posts.append((path,r.request.post_data_json))
   if path.endswith('/accounts'):return r.fulfill(json={'accounts':self.accounts})
   a=next(x for x in self.accounts if x['id']==path.split('/')[-2]);action=path.split('/')[-1]
   if action=='avatar':self.avatar_hits+=1
   if action==self.hold:self.pending.append(r);return
   if action in ('avatar','qr.png'):return r.fulfill(content_type='image/png',body=PNG)
   if action=='label':
    if self.conflict:return r.fulfill(status=409,json={'error':'revision conflict'})
    a.update(label=r.request.post_data_json['label'],revision=a.get('revision',0)+1)
   if action=='cancel':a['phase']='disconnected'
   return r.fulfill(json=a)
  self.page.route('**/*',route)
 def tearDown(self):
  for r in self.pending:
   try:r.abort()
   except Exception:pass
  self.browser.close();self.pw.stop()
 def open(self,provider='telegram'):
  self.page.goto('http://isolated.invalid/');self.page.evaluate('(p)=>window.workspace=StarAccountWorkspace.mount(document,{provider:p})',provider);self.page.locator('.aw-card').first.wait_for()
 def test_vertical_identity_edit_and_conflict(self):
  self.open();p=self.page
  self.assertEqual(p.locator('.aw-card h2').first.inner_text(),'Рабочий аккаунт')
  self.assertEqual(p.get_by_text('Тестовый профиль',exact=True).count(),1)
  self.assertNotIn('+79991234567',p.locator('body').inner_text())
  boxes=p.locator('.aw-card').evaluate_all('(es)=>es.map(e=>({top:e.offsetTop,height:e.offsetHeight}))');self.assertGreaterEqual(boxes[1]['top'],boxes[0]['top']+boxes[0]['height'])
  p.get_by_role('button',name='Изменить название').first.click();p.get_by_label('Рабочее название').fill('Отдел поддержки');p.get_by_role('button',name='Сохранить',exact=True).click()
  p.get_by_role('heading',name='Отдел поддержки').wait_for();self.assertEqual(self.posts[-1][1],{'label':'Отдел поддержки','revision':0})
  self.conflict=True;p.get_by_role('button',name='Изменить название').first.click();p.get_by_label('Рабочее название').fill('Конфликт');p.get_by_role('button',name='Сохранить',exact=True).click();p.get_by_text('Название изменено в другой вкладке. Отмените правку и попробуйте снова.').wait_for()
  self.assertEqual(p.get_by_label('Рабочее название').input_value(),'Конфликт');p.get_by_role('button',name='Отмена',exact=True).click();self.assertEqual(self.errors,[])
 def test_avatar_revision_retains_decoded_photo_and_fallback(self):
  self.open();p=self.page;p.wait_for_function("()=>document.querySelector('.aw-avatar')?.naturalWidth>0")
  old=p.locator('.aw-avatar').get_attribute('src');self.hold='avatar';self.accounts[0]['avatar_revision']='b'*64
  p.wait_for_timeout(2200);self.assertGreaterEqual(self.avatar_hits,2);self.assertEqual(p.locator('.aw-avatar').get_attribute('src'),old)
  for r in self.pending:r.fulfill(content_type='image/png',body=PNG)
  self.pending=[];self.hold=None;p.wait_for_function('(old)=>{const i=document.querySelector(".aw-avatar");return i&&i.naturalWidth>0&&i.src!==old}',arg=old)
  self.accounts[0]['avatar_kind']='initials';p.wait_for_timeout(2200);self.assertEqual(p.locator('.aw-avatar').count(),0);self.assertEqual(self.posts,[]);self.assertEqual(self.errors,[])
 def test_email_remember_preset_recheck_identity_and_secret_lifecycle(self):
  self.accounts=[dict(id='one',phase='disconnected',manual_supported=True,manual_presets={'yandex':{'imap_host':'imap.yandex.ru','smtp_host':'smtp.yandex.ru','imap_port':993,'smtp_port':465}})]
  self.open('email');p=self.page;self.assertEqual(p.locator('input[type=password]').count(),0)
  p.locator('.aw-service-select').select_option('yandex');self.assertTrue(p.get_by_role('button',name='Войти через Яндекс Почта').is_disabled());self.assertEqual(self.posts,[])
  p.get_by_role('button',name='Подключить вручную').click();p.get_by_label('Настройки сервиса').select_option('yandex');self.assertEqual(p.get_by_label('Сервер IMAP').input_value(),'imap.yandex.ru')
  p.get_by_label('Почта',exact=True).fill('fixture@yandex.ru');pw=p.get_by_label('Пароль приложения');pw.fill('TESTONLY');self.assertEqual(pw.get_attribute('type'),'password');p.get_by_label('Запомнить подключение на этом компьютере').check()
  p.evaluate('window.oldPassword=document.querySelector("input[type=password]")');p.get_by_role('button',name='Подключить',exact=True).click();p.wait_for_timeout(100)
  self.assertIs(self.posts[-1][1]['remember'],True);self.assertEqual(p.evaluate('oldPassword.value'),'');self.assertEqual(p.evaluate('localStorage.length'),0)
  self.accounts[0].update(phase='connected',configured=True,method='manual',last_verified=1794200000)
  p.get_by_role('button',name='Проверить подключение').wait_for(timeout=4500);p.get_by_role('button',name='Проверить подключение').click();self.assertEqual(self.posts[-1][0].split('/')[-1],'recheck');self.assertEqual(self.posts[-1][1],{})
  self.accounts[0].update(method='oauth',configured=False,oauth_provider='google');p.get_by_text('Вход подтверждён',exact=True).wait_for(timeout=4500);self.assertEqual(p.get_by_role('button',name='Проверить подключение').count(),0)
  self.accounts[0].update(phase='disconnected');p.get_by_role('button',name='Подключить вручную').wait_for(timeout=4500);p.get_by_role('button',name='Подключить вручную').click();p.get_by_label('Пароль приложения').fill('TESTONLY');p.evaluate("window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}))");self.assertEqual(p.get_by_label('Пароль приложения').input_value(),'');p.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}))");self.assertEqual(self.errors,[])
 def test_stale_restore_and_responsive_screenshots(self):
  self.open();p=self.page;p.get_by_text('Требует проверки',exact=True).wait_for();self.assertEqual(self.posts,[])
  p.get_by_role('button',name='Восстановить подключение').click();self.assertEqual(self.posts[-1][0].split('/')[-1],'start')
  import os
  for width in (1440,390,320):
   p.set_viewport_size({'width':width,'height':960});self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth'))
   scratch=Path.home()/'AppData/Local/hermes/cache/scratch';scratch.mkdir(parents=True,exist_ok=True)
   p.screenshot(path=str(scratch/f'accounts-unified-{width}.png'),full_page=True)
  self.assertEqual(self.errors,[])
if __name__=='__main__':unittest.main()
