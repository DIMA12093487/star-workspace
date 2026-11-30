"""Trusted parent-only JSON stdin worker. Never expose this protocol to HTTP.

One fresh sender check, one exact username resolution, one send. No inbox,
login, dialogs, update catch-up, delivery claims or automatic retries.
"""
import asyncio
import json
import logging
from pathlib import Path
import secrets
import sys


async def run_send(client,payload):
    from telethon import functions, types
    try:
        endpoint=payload['endpoint']; text=payload['text']; expected=payload['expected_self_id']
        import re
        match=re.fullmatch(r'(?:https://t\.me/|@)([A-Za-z][A-Za-z0-9_]{3,31})/?',endpoint) if isinstance(endpoint,str) else None
        if not match: raise ValueError('Public username required')
        username=match[1].lower()
        if type(expected) is not int or expected<=0: raise ValueError('Saved identity required')
        if not isinstance(text,str) or not text.strip() or len(text)>4096 or '\x00' in text: raise ValueError('Invalid text')
        await asyncio.wait_for(client.connect(),8)
        me=await asyncio.wait_for(client.get_me(),8)
        if me is None or getattr(me,'bot',True) or type(me.id) is not int or me.id!=expected:
            raise ValueError('Saved sender identity changed')
        resolved=await asyncio.wait_for(client(functions.contacts.ResolveUsernameRequest(username)),8)
        if not isinstance(resolved.peer,types.PeerUser): raise ValueError('Personal peer required')
        ident=resolved.peer.user_id
        entity=next((u for u in resolved.users if u.id==ident),None)
        if entity is None or str(getattr(entity,'username','')).lower()!=username or not getattr(entity,'access_hash',None):
            raise ValueError('Public peer mismatch')
        peer=types.InputPeerUser(ident,entity.access_hash)
        random_id=secrets.randbits(63) or 1
        result=await asyncio.wait_for(client(functions.messages.SendMessageRequest(peer=peer,message=text,random_id=random_id,no_webpage=True)),12)
        if isinstance(result,types.UpdateShortSentMessage) and result.out is True:
            message_id=result.id
        else:
            ids=[u.id for u in getattr(result,'updates',[]) if isinstance(u,types.UpdateMessageID) and u.random_id==random_id]
            if len(ids)!=1: raise ValueError('Send acceptance unknown')
            message_id=ids[0]
        if type(message_id) is not int or message_id<=0: raise ValueError('Send acceptance unknown')
        return dict(status='accepted',provider_message_id=str(message_id),self_id=str(me.id))
    finally:
        try: await asyncio.wait_for(client.disconnect(),3)
        finally: client.session.close()


def main():
    logging.disable(logging.CRITICAL)
    try:
        # Same exact helper loader/config source as selected-peer read worker.
        import importlib.util
        spec=importlib.util.spec_from_file_location('_own_test_read_helpers',Path(__file__).with_name('lead_telegram_read_worker.py'))
        helpers=importlib.util.module_from_spec(spec); spec.loader.exec_module(helpers)
        raw=sys.stdin.readline(32769)
        if len(raw)>32768 or not raw.endswith('\n'): raise ValueError()
        payload=json.loads(raw)
        if not isinstance(payload,dict) or set(payload)!={'session_dir','endpoint','text','expected_self_id'}: raise ValueError()
        slot=Path(payload.pop('session_dir'))
        cache=helpers._helper('account_cache'); cache.safe_path(slot/'panel.session')
        if not slot.is_absolute() or not (slot/'panel.session').is_file(): raise ValueError()
        worker=helpers._helper('account_telegram_worker')
        worker._PRIVATE=slot; worker._SESSION=slot/'panel.session'
        comm=worker.load_communications()
        api_id,api_hash=comm._credential_literals(worker._CREDENTIALS)
        with worker.exclusive_session():
            client=helpers.saved_client(worker,api_id,api_hash,comm._warp_address())
            result=asyncio.run(asyncio.wait_for(run_send(client,payload),40))
        print(json.dumps(result,ensure_ascii=True),flush=True)
    except BaseException:
        # No exception strings, RPC details, config values or session paths.
        print(json.dumps(dict(error='telegram_send_failed')),flush=True)


if __name__=='__main__': main()
