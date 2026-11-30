"""One selected public peer; stdin protocol, saved panel account sessions only.

No start/sign_in, update catch-up, dialog listing, joins or read acknowledgments.
Re-resolve the exact public endpoint each time and fail if peer or self changed.
"""
import asyncio
from datetime import datetime, timezone
import importlib.util
import json
import logging
from pathlib import Path
import re
import sys


def public_username(endpoint):
    if not isinstance(endpoint,str): raise ValueError('Invalid Telegram endpoint')
    match=re.fullmatch(r'(?:https://t\.me/|@)([A-Za-z][A-Za-z0-9_]{3,31})/?',endpoint)
    if not match: raise ValueError('Public Telegram username required')
    return match[1].lower()


async def run_read(client,payload):
    from telethon import functions, types
    username=public_username(payload['endpoint'])
    action=payload.get('action')
    if action not in ('resolve','read'): raise ValueError('Invalid read action')
    try:
        await asyncio.wait_for(client.connect(),8)
        me=await asyncio.wait_for(client.get_me(),8)
        if me is None or getattr(me,'bot',True) or type(me.id) is not int or me.id<=0: raise ValueError('Authorization unavailable')
        response=await asyncio.wait_for(client(functions.contacts.ResolveUsernameRequest(username)),8)
        if isinstance(response.peer,types.PeerUser):
            kind='user'; ident=response.peer.user_id; entities=response.users; constructor=types.InputPeerUser
        else: raise ValueError('Selected peer must be a personal conversation')
        entity=next((e for e in entities if e.id==ident),None)
        if entity is None or str(getattr(entity,'username','')).lower()!=username or not getattr(entity,'access_hash',None): raise ValueError('Public peer mismatch')
        if kind=='user' and ident==me.id: raise ValueError('Selected peer is own account')
        peer_id=f'telegram:{me.id}:{kind}:{ident}'
        result=dict(peer_id=peer_id,self_id=str(me.id),endpoint='https://t.me/'+username)
        if action=='resolve': return result
        if payload.get('peer_id')!=peer_id: raise ValueError('Binding identity changed')
        peer=constructor(ident,entity.access_hash)
        history=await asyncio.wait_for(client(functions.messages.GetHistoryRequest(peer=peer,offset_id=0,offset_date=None,add_offset=0,limit=50,max_id=0,min_id=0,hash=0)),12)
        messages=[]
        for message in history.messages:
            if isinstance(message,(types.MessageEmpty,types.MessageService)): continue
            if getattr(message,'peer_id',None)!=response.peer: raise ValueError('History peer mismatch')
            if not isinstance(getattr(message,'date',None),datetime) or message.date.tzinfo is None: raise ValueError('Invalid history date')
            messages.append(dict(id=str(message.id),direction='outgoing' if message.out else 'incoming',timestamp=message.date.astimezone(timezone.utc).isoformat(),text=str(getattr(message,'message','') or '')[:65536],edited=bool(getattr(message,'edit_date',None))))
        checked=datetime.now(timezone.utc).isoformat()
        coverage=dict(complete=False,history_complete=False,checked_at=checked,through=checked,limit=50,scope='selected_peer_latest_window',deletions_verified=False)
        if messages: coverage['since']=min(m['timestamp'] for m in messages)
        raw=history.messages
        known=isinstance(history,(types.messages.Messages,types.messages.MessagesSlice)) and not getattr(history,'inexact',False)
        ids=[m.id for m in raw]
        if any(type(i) is not int or i<=0 for i in ids) or len(ids)!=len(set(ids)) or len(ids)>50:
            raise ValueError('Invalid history IDs')
        for m in raw:
            if getattr(m,'peer_id',None) not in (None,response.peer): raise ValueError('History peer mismatch')
        total=len(raw) if isinstance(history,types.messages.Messages) else getattr(history,'count',None)
        full=known and type(total) is int and total==len(raw)
        dated=[m.date for m in raw if getattr(m,'date',None) is not None]
        # A typed, exact offset-zero response covers the latest ID window.
        # Empty unknown windows never establish absence of historical contact.
        if known and (full or (raw and len(dated)==len(raw))):
            coverage.update(complete=True,history_complete=full,deletions_verified=True,
                since='1970-01-01T00:00:00+00:00' if full else min(dated).astimezone(timezone.utc).isoformat(),
                reconcile=dict(kind='telegram_latest_ids',min_id=1 if full else min(ids),observed_ids=[str(i) for i in ids]))
        result.update(messages=messages,coverage=coverage)
        return result
    finally:
        try: await asyncio.wait_for(client.disconnect(),3)
        finally: client.session.close()


def _helper(name):
    spec=importlib.util.spec_from_file_location(name,Path(__file__).with_name(name+'.py'))
    module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


def saved_client(worker,api_id,api_hash,local):
    client=worker.client_factory(api_id,api_hash,local)()
    if not client.session.auth_key:
        client.session.close()
        raise ValueError('Saved authorization unavailable')
    client.session.save_entities=False
    return client


def main():
    logging.disable(logging.CRITICAL)
    try:
        raw=sys.stdin.readline(8193)
        if len(raw)>8192 or not raw.endswith('\n'): raise ValueError()
        payload=json.loads(raw)
        # Parent supplies a fixed registry slot, never a browser-supplied path.
        slot=Path(payload.pop('session_dir'))
        cache=_helper('account_cache'); cache.safe_path(slot/'panel.session')
        if not (slot/'panel.session').is_file(): raise ValueError()
        worker=_helper('account_telegram_worker')
        worker._PRIVATE=slot; worker._SESSION=slot/'panel.session'
        comm=worker.load_communications()
        api_id,api_hash=comm._credential_literals(worker._CREDENTIALS)
        with worker.exclusive_session():
            client=saved_client(worker,api_id,api_hash,comm._warp_address())
            result=asyncio.run(asyncio.wait_for(run_read(client,payload),40))
        print(json.dumps(result,ensure_ascii=True),flush=True)
    except BaseException as error:
        # Never leak RPC messages/phone/session paths. Do not retry FloodWait.
        seconds=getattr(error,'seconds',None)
        if type(seconds) is int and type(error).__name__=='FloodWaitError':
            result=dict(error='flood_wait',retry_after=max(1,seconds))
        else: result=dict(error='telegram_read_unavailable')
        print(json.dumps(result),flush=True)

if __name__=='__main__': main()
