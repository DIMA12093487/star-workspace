"""TESTONLY regression checks. No provider network, real sessions or server restart."""
import io
import unittest
from PIL import Image
import test_account_multi_http as http_base
import test_account_workspace_browser as browser_base

class RoutesFixes(http_base.MultiRoutes):
    def test_delete_requires_confirmation_and_disappears_from_list(self):
        import json
        base='/api/account-connections/telegram/accounts'
        ident=json.loads(self.request(base,'POST',{})[1])['id']; path=base+'/'+ident+'/delete'
        self.assertEqual(self.request(path,'POST',{})[0],400)
        self.assertEqual(self.request(path,'POST',{'confirmed':True,'path':'escape'})[0],400)
        self.assertEqual(self.services[ident].calls,[])
        self.assertEqual(self.request(path,'POST',{'confirmed':True})[0],200)
        self.assertEqual(self.services[ident].calls,[('cancel',)])
        self.assertEqual(json.loads(self.request(base)[1])['accounts'],[])
        self.assertEqual(self.request(base+'/'+ident+'/status')[0],404)

    def test_csp_explicitly_allows_blob_images_and_brand_files_whitelisted(self):
        import server
        _,_,headers=self.request('/api/account-connections/telegram/accounts')
        self.assertIn(b"img-src 'self' data: blob:;",headers)
        for name in ('brand-yandex.svg','brand-google.ico','brand-2gis.png','brand-avito.ico','brand-telegram.svg','brand-whatsapp.svg'):
            self.assertIn('/'+name,server.STATIC_ROUTES)
            code,body,headers=self.request('/'+name)
            self.assertEqual(code,200,name);self.assertGreater(len(body),50)
            self.assertIn(server.STATIC_ROUTES['/'+name][1].encode(),headers)

class BrowserFixes(browser_base.AccountWorkspace):
    def setUp(self):
        super().setUp()
        output=io.BytesIO();Image.new('RGB',(96,96),'black').save(output,format='PNG'); png=output.getvalue()
        def images(route):
            self.requests.append({'path':__import__('urllib.parse',fromlist=['urlsplit']).urlsplit(route.request.url).path,'method':'GET','headers':route.request.headers,'body':None})
            route.fulfill(content_type='image/png',body=png)
        self.page.route('**/qr.png',images)
        self.page.route('**/avatar',images)
        # Exercise the exact server's CSP in Chromium, not an unrestricted page.
        probe=http_base.MultiRoutes();probe.setUp()
        try: headers=probe.request('/')[2].decode('utf-8'); csp=next(line.split(': ',1)[1] for line in headers.split('\r\n') if line.startswith('Content-Security-Policy:'))
        finally: probe.doCleanups()
        def html(route):
            route.fulfill(content_type='text/html',headers={'Content-Security-Policy':csp},body='<html><head><meta charset="utf-8"><link rel="stylesheet" href="/account-workspace.css"></head><body><aside id="untouched">shared sidebar</aside><section id="account-connections"></section><script src="/account-workspace.js"></script></body></html>')
        self.page.route('http://testonly.invalid/',html)
        self.page.add_init_script("window.revoked=[];const r=URL.revokeObjectURL.bind(URL);URL.revokeObjectURL=u=>{revoked.push(u);r(u)}")

    def test_qr_decodes_and_same_qr_survives_metadata_poll_without_blob_revocation(self):
        self.accounts[0].update(phase='qr_ready',expires_at=9999999999)
        self.open()
        self.page.wait_for_function("()=>document.querySelector('.aw-qr')?.naturalWidth===96")
        old=self.page.locator('.aw-qr').get_attribute('src')
        self.accounts[0]['message']='TESTONLY metadata changed'
        self.page.wait_for_timeout(2300)
        self.assertEqual(self.page.locator('.aw-qr').get_attribute('src'),old)
        self.assertNotIn(old,self.page.evaluate('revoked'))
        self.assertEqual(self.page.locator('.aw-qr').evaluate('e=>e.naturalWidth'),96)
        self.page.evaluate('workspace.destroy()')
        self.assertIn(old,self.page.evaluate('revoked'))

    def test_email_has_no_local_password_or_mail_transport_fields(self):
        self.open('email')
        self.assertEqual(self.page.locator('input').count(),0)
        self.assertEqual(self.posts(),[])

    def test_qr_rotation_replaces_decoded_blob_and_revokes_old_only(self):
        self.accounts[0].update(phase='qr_ready',qr_revision=1)
        self.open('whatsapp')
        self.page.wait_for_function("()=>document.querySelector('.aw-qr')?.naturalWidth===96")
        old=self.page.locator('.aw-qr').get_attribute('src')
        self.accounts[0]['qr_revision']=2
        self.page.wait_for_function('(old)=>{const qr=document.querySelector(".aw-qr");return qr && qr.naturalWidth===96 && qr.src!==old;}',arg=old)
        self.assertIn(old,self.page.evaluate('revoked'))
        current=self.page.locator('.aw-qr').get_attribute('src')
        self.assertNotIn(current,self.page.evaluate('revoked'))

    def test_delete_confirmed_readback_removes_only_exact_slot(self):
        self.accounts.append({'id':'two','phase':'disconnected'})
        def remove(route):
            self.requests.append({'path':'/api/account-connections/telegram/accounts/one/delete','method':'POST','headers':route.request.headers,'body':route.request.post_data_json})
            self.accounts=[a for a in self.accounts if a['id']!='one']
            route.fulfill(json={'id':'one','deleted':True,'outbound_allowed':False})
        self.page.route('**/one/delete',remove)
        self.open();self.page.once('dialog',lambda d:d.accept())
        self.page.locator('[data-account-id=one]').get_by_role('button',name='удалить аккаунт',exact=True).click()
        self.page.locator('[data-account-id=one]').wait_for(state='detached')
        self.assertEqual(self.page.locator('[data-account-id=two]').count(),1)
        self.assertEqual(self.posts()[-1]['body'],{'confirmed':True})
        self.page.wait_for_timeout(2200)
        self.assertEqual(self.page.locator('[data-account-id=one]').count(),0)

    def test_whatsapp_own_identity_avatar_decodes_under_real_csp(self):
        self.accounts[0].update(phase='connected',name='TESTONLY Owner',phone='+123456789',profile_observed=True,avatar_url='/api/account-connections/whatsapp/accounts/one/avatar')
        self.open('whatsapp')
        self.page.wait_for_function("()=>document.querySelector('.aw-avatar')?.naturalWidth===96")
        self.assertEqual(self.page.get_by_text('+123456789',exact=True).count(),1)
        self.assertEqual(self.page.locator('.aw-avatar').evaluate('e=>e.naturalHeight'),96)

    def test_whatsapp_provider_reads_only_explicit_own_profile_drawer(self):
        import base64
        from account_whatsapp import WhatsAppConnector
        output=io.BytesIO();Image.new('RGB',(32,32),'blue').save(output,format='PNG')
        photo=base64.b64encode(output.getvalue()).decode()
        self.page.set_content('<div id="app"><button aria-label="Profile">open</button><div role="region" aria-label="Profile"><h2>Profile</h2><div>Your name</div><div>TESTONLY Own Name</div><div>Phone number</div><div>+123456789</div><img alt="Profile photo" src="data:image/png;base64,'+photo+'"></div><section id="chat-list">TESTONLY UNREAD CONVERSATION</section></div>')
        provider=WhatsAppConnector()
        data,image=provider._read_self_profile(self.page)
        self.assertEqual(data,{'name':'TESTONLY Own Name','phone':'+123456789','profile_observed':True})
        with Image.open(io.BytesIO(image)) as picture:self.assertEqual(picture.format,'PNG')
        self.assertFalse(provider.status()['outbound_allowed'])

    def test_delete_cancel_confirmation_never_posts(self):
        self.open()
        self.page.once('dialog',lambda d:d.dismiss())
        self.page.get_by_role('button',name='удалить аккаунт',exact=True).click()
        self.assertEqual(self.posts(),[])
        self.assertEqual(self.page.locator('.aw-card').count(),1)

if __name__=='__main__':unittest.main()
