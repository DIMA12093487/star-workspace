"""Explicit one-shot VK test to CDEK.Shopping; not a campaign sender."""
import json
import os
import re
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlsplit
from account_cache import atomic_write

ROUTE = '/api/mailings/vk-test'
COMMUNITY = 'https://vk.ru/cdek.shopping'
TEXT = 'тест'
_PHASES = {'pending', 'accepted', 'not_sent', 'unknown'}


def handle(method, body, folder, registry, *, dispatch=None):
    path = Path(folder) / 'vk-cdek-panel-test-v1.json'
    def read_status(path):
        try:
            if path.stat().st_size > 512:
                return 'unknown'
            row = json.loads(path.read_text(encoding='utf8'))
            return row['status'] if row['status'] in _PHASES else 'unknown'
        except FileNotFoundError:
            return 'ready'
        except (ValueError, OSError, TypeError, KeyError):
            return 'unknown'
    # Preserve the first record. Permit one separate deliberate attempt only
    # after the first actually stopped before the irreversible boundary.
    if read_status(path)=='not_sent':
        path=path.with_name('vk-cdek-panel-test-v2.json')
    def status():return read_status(path)
    if method == 'GET':
        return 200, {'status':status()}
    if method != 'POST':
        return 405, {'error':'Метод не разрешён'}
    if body != {'confirmed':True} or body.get('confirmed') is not True:
        return 400, {'error':'Нужно подтвердить один тест в CDEK.Shopping'}
    if status() != 'ready':
        return 200, {'status':status()}
    slots = [a for a in registry.accounts('vk') if a.get('session_saved') and a.get('name') and a.get('phase') in ('connected','disconnected') and re.fullmatch(r'[a-f0-9]{32}',a.get('id',''))]
    if len(slots)!=1:
        return 409, {'error':'Нужен один сохранённый аккаунт VK с распознанным именем'}
    slot=slots[0]
    try:
        with path.open('xb') as f:
            f.write(b'{"status":"pending"}');f.flush();os.fsync(f.fileno())
    except FileExistsError:
        return 200, {'status':status()}
    result='not_sent'; invoked=False
    def boundary():
        nonlocal invoked
        invoked=True
    try:
        result=(dispatch or send_once)(registry.root/'vk'/slot['id'],slot['name'],boundary)
        result=('accepted' if result=='accepted' else 'unknown') if invoked else 'not_sent'
    except Exception as exc:
        result='unknown' if invoked else 'not_sent'
        import traceback
        line=next((f.lineno for f in reversed(traceback.extract_tb(exc.__traceback__)) if f.filename==__file__ and f.name=='send_once'),0)
        print(f'VK scoped test: {result}; stage_line={line}; error_type={type(exc).__name__}',flush=True)
    atomic_write(path,json.dumps({'status':result}).encode())
    return 200, {'status':result}


def send_once(profile, expected_name, boundary, *, slug=None, text=TEXT):
    from account_vk import VKConnector, _official, _ROOT_HOSTS
    from account_whatsapp import _profile_guard
    from account_whatsapp_native import native_context
    assert profile.is_dir()
    def navigate(page,url):
        response=page.goto(url,wait_until='domcontentloaded',timeout=12000)
        if not response or response.status>=400 or not _official(page.url,_ROOT_HOSTS):
            raise ValueError('VK view unavailable')
    with _profile_guard(profile),native_context(profile,threading.Event()) as ctx:
        page=ctx.pages[0] if ctx.pages else ctx.new_page()
        page.set_default_timeout(1200)
        navigate(page,'https://vk.ru/')
        found=None
        for _ in range(6):
            found=VKConnector._own_session(page)
            if found is not None:break
            page.wait_for_timeout(650)
        assert found is not None and (found.get('name') or VKConnector._modern_profile_name(page))==expected_name
        if slug is not None and not re.fullmatch(r'[a-z0-9][a-z0-9_.-]{1,99}',slug):raise ValueError('Invalid VK profile')
        target=COMMUNITY if slug is None else 'https://vk.ru/'+slug
        navigate(page,target)
        assert urlsplit(page.url).path.rstrip('/').casefold()==urlsplit(target).path
        label=re.compile(r'^(Написать(?: сообщение)?|Сообщение|Отправить сообщение)$')
        links=page.get_by_role('link',name=label).or_(page.get_by_role('button',name=label))
        links=links.filter(visible=True)
        links.first.wait_for(state='visible',timeout=5000)
        ids=set()
        for node in links.all():
            if not node.is_visible():continue
            url=urljoin(target,node.get_attribute('href') or '')
            if not _official(url,_ROOT_HOSTS):continue
            parsed=urlsplit(url)
            match=re.fullmatch(r'/(?:gim|write-|im/convo/-)([1-9][0-9]{0,18})/?',parsed.path)
            if match:ids.add('-'+match[1])
            if slug is not None:
                personal=re.fullmatch(r'/(?:write|im/convo/)([1-9][0-9]{0,18})/?',parsed.path)
                if personal:ids.add(personal[1])
        if not ids and slug is not None and links.count()==1:
            previous={p:p.url for p in ctx.pages}
            links.first.click(timeout=4500)
            for _ in range(8):
                for candidate in ctx.pages:
                    if previous.get(candidate)==candidate.url or not _official(candidate.url,_ROOT_HOSTS):continue
                    u=urlsplit(candidate.url); m=re.fullmatch(r'/im/convo/(-?[1-9][0-9]{0,18})/?',u.path)
                    v=[m[1]] if m else parse_qs(u.query).get('sel',[]) if u.path=='/im' else []
                    if len(v)==1 and re.fullmatch(r'-?[1-9][0-9]{0,18}',v[0]):ids.add(v[0])
                if ids:break
                page.wait_for_timeout(350)
        assert len(ids)==1
        peer=ids.pop(); dialog='https://vk.ru/im?sel='+peer
        def exact():
            u=urlsplit(page.url)
            return _official(page.url,_ROOT_HOSTS) and (u.path.rstrip('/')=='/im/convo/'+peer or u.path=='/im' and parse_qs(u.query).get('sel')==[peer])
        navigate(page,dialog)
        editor=page.locator('.ConvoComposer__inputPanel .ComposerInput__input[contenteditable=true]:visible')
        editor.first.wait_for(state='visible',timeout=7000)
        assert exact() and editor.count()==1 and not editor.inner_text().strip()
        messages=page.locator('.ConvoHistory__messageBlock .MessageText:visible').filter(has_text=re.compile('^'+re.escape(text)+'$'))
        page.wait_for_timeout(1800)
        assert exact() and editor.count()==1 and not editor.inner_text().strip()
        before=messages.count(); invoked=False
        try:
            editor.fill(text,timeout=2200)
            send=page.locator('.ConvoComposer__inputPanel button.ConvoComposer__sendButton--submit[data-testid=vkme_composer_send][aria-label="Отправить сообщение"]:visible')
            send.first.wait_for(state='visible',timeout=3000)
            assert exact() and editor.inner_text().strip()==text.strip() and send.count()==1 and send.is_enabled()
            if slug is None:boundary()
            else:boundary(peer)
            invoked=True
            if not exact() or send.count()!=1 or not send.is_enabled() or editor.inner_text().strip()!=text.strip():return 'unknown'
            send.click(timeout=5000)
            end=time.monotonic()+8
            while time.monotonic()<end and exact() and messages.count()<=before:
                page.wait_for_timeout(300)
            if not exact() or messages.count()<=before or editor.inner_text().strip():return 'unknown'
            page.wait_for_timeout(2300)
            response=page.reload(wait_until='domcontentloaded',timeout=14000)
            if not response or response.status>=400 or not exact():return 'unknown'
            end=time.monotonic()+8
            while time.monotonic()<end and exact():
                if messages.count()>before:return 'accepted'
                page.wait_for_timeout(350)
            return 'unknown'
        finally:
            if not invoked and exact() and editor.count()==1 and editor.inner_text().strip()==text.strip():
                editor.fill('',timeout=1000)
