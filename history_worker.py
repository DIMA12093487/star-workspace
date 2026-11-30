"""STAGED ONLY: opt-in bounded personal dialogs and positive outgoing evidence.
No bodies exported; no live project services or provider IO at import time.
"""
import asyncio
import importlib.util
import ipaddress
import json
import logging
from pathlib import Path
import re
import sqlite3
import sys

# Works in staging and when promoted beside the existing application modules.
PROJECT=next((p for p in Path(__file__).resolve().parents
              if (p/'account_telegram_worker.py').is_file()),None)
MAX_DIALOGS=100
USERNAME=re.compile(r'[A-Za-z][A-Za-z0-9_]{3,31}')


def bounds(expected_self_id,limit):
    if expected_self_id is not None and (type(expected_self_id) is not int or expected_self_id<=0):
        raise ValueError('invalid_expected_self')
    if type(limit) is not int or not 1<=limit<=MAX_DIALOGS:
        raise ValueError('invalid_limit')


async def collect(client,*,expected_self_id=None,limit=50,wall_seconds=26):
    """Self-only verification, bounded dialogs and positive-only exact-peer evidence.
    No dialogs' top messages are inspected. Missing/empty evidence stays unknown.
    """
    from datetime import datetime, timezone
    from telethon.tl.functions.messages import SearchRequest
    from telethon.tl.types import InputPeerUser, InputPeerSelf, InputMessagesFilterEmpty, Message, PeerUser
    bounds(expected_self_id,limit)
    contacts=[]; seen=set(); scanned=0; requests=0; stop='bounded_scan'
    deadline=asyncio.get_running_loop().time()+wall_seconds
    async def bounded(awaitable,seconds=8):
        return await asyncio.wait_for(awaitable,max(.001,min(seconds,deadline-asyncio.get_running_loop().time())))
    try:
        await bounded(client.connect())
        me=await bounded(client.get_me())
        if (me is None or getattr(me,'bot',True) or
            type(getattr(me,'id',None)) is not int or me.id<=0 or
            (expected_self_id is not None and me.id!=expected_self_id)):
            raise ValueError('self_identity_changed')
        try:
            iterator=client.iter_dialogs(limit=limit,ignore_migrated=True).__aiter__()
            while scanned<limit:
                if asyncio.get_running_loop().time()>=deadline:
                    stop='deadline'; break
                try: dialog=await bounded(iterator.__anext__())
                except StopAsyncIteration: break
                scanned+=1
                entity=dialog.entity
                if (not getattr(dialog,'is_user',False) or getattr(dialog,'is_group',False)
                    or getattr(dialog,'is_channel',False) or getattr(entity,'bot',True)
                    or getattr(entity,'deleted',True) or getattr(entity,'is_self',False)):
                    continue
                ident=getattr(entity,'id',None)
                if type(ident) is not int or ident<=0 or ident==me.id or ident in seen: continue
                seen.add(ident)
                username=getattr(entity,'username',None)
                if username is not None and (not isinstance(username,str) or not USERNAME.fullmatch(username)):
                    raise ValueError('invalid_public_username')
                row=dict(peer_id=f'telegram:{me.id}:user:{ident}',self_id=str(me.id),
                    user_id=str(ident),username=username,endpoint='https://t.me/'+username if username else None,
                    readable_by_selected_reader=bool(username),outgoing_evidence='unknown',outgoing=None)
                contacts.append(row)
                # Never resolve usernames or another peer: use this exact dialog's hash.
                access_hash=getattr(entity,'access_hash',None)
                if requests>=25 or type(access_hash) is not int or getattr(entity,'min',False): continue
                requests+=1
                response=await bounded(client(SearchRequest(peer=InputPeerUser(ident,access_hash),
                    q='',from_id=InputPeerSelf(),filter=InputMessagesFilterEmpty(),min_date=None,
                    max_date=None,offset_id=0,add_offset=0,limit=1,max_id=0,min_id=0,hash=0)))
                for message in getattr(response,'messages',[])[:1]:
                    date=getattr(message,'date',None)
                    if (not isinstance(message,Message) or getattr(message,'action',None) is not None
                        or message.out is not True or type(message.id) is not int or message.id<=0
                        or not isinstance(message.peer_id,PeerUser) or message.peer_id.user_id!=ident
                        or not isinstance(message.from_id,PeerUser) or message.from_id.user_id!=me.id
                        or not isinstance(date,datetime) or date.tzinfo is None or date.utcoffset() is None
                        or date>datetime.now(timezone.utc)):
                        continue
                    row.update(outgoing_evidence='observed',outgoing=dict(message_id=message.id,
                        date=date.astimezone(timezone.utc).isoformat(),source='messages.search.from_self'))
        except asyncio.TimeoutError:
            stop='deadline'
        return dict(self_id=str(me.id),contacts=contacts,coverage=dict(
            scope='bounded_personal_dialogs_and_outgoing',dialog_limit=limit,dialogs_scanned=scanned,
            history_request_limit=25,history_requests=requests,stop_reason=stop,
            budget_reached=scanned==limit,history_complete=False,complete=False,
            outgoing_evidence='positive_only',archived_scope='provider_default_all_folders'))
    finally:
        try: await asyncio.wait_for(client.disconnect(),3)
        finally: client.session.close()


def helper(name):
    spec=importlib.util.spec_from_file_location('_history_'+name,PROJECT/(name+'.py'))
    module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


def readonly_saved_client(session_path,api_id,api_hash,local):
    """Read only DC/auth state into MemorySession; never open SQLiteSession.
    Caller must already hold account_telegram_worker.exclusive_session().
    No auth key, access hash, phone, session path or RPC exception goes to output.
    """
    from telethon import TelegramClient
    from telethon.sessions import MemorySession
    from telethon.crypto import AuthKey
    path=Path(session_path)
    if not path.is_file(): raise ValueError('saved_session_unavailable')
    database=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)
    try:
        database.execute('PRAGMA query_only=ON')
        rows=database.execute('SELECT dc_id,server_address,port,auth_key FROM sessions').fetchmany(2)
    finally: database.close()
    if len(rows)!=1: raise ValueError('saved_session_unavailable')
    dc,address,port,key=rows[0]
    if type(dc) is not int or dc<=0 or type(port) is not int or not 1<=port<=65535 or not isinstance(key,bytes) or len(key)!=256:
        raise ValueError('saved_session_unavailable')
    ipv6=ipaddress.ip_address(address).version==6
    session=MemorySession(); session.set_dc(dc,address,port); session.auth_key=AuthKey(key)
    session.save_entities=False
    return TelegramClient(session,api_id,api_hash,use_ipv6=ipv6,local_addr=local if ipv6 else None,
        receive_updates=False,catch_up=False,timeout=5,request_retries=0,connection_retries=0,
        retry_delay=0,auto_reconnect=False,flood_sleep_threshold=0)


def main():
    logging.disable(logging.CRITICAL)
    try:
        raw=sys.stdin.readline(4097)
        if len(raw)>4096 or not raw.endswith('\n'): raise ValueError('protocol')
        payload=json.loads(raw)
        if set(payload)!={'session_dir','expected_self_id','limit'}: raise ValueError('protocol')
        bounds(payload['expected_self_id'],payload['limit'])
        slot=Path(payload['session_dir'])
        cache=helper('account_cache'); cache.safe_path(slot/'panel.session')
        worker=helper('account_telegram_worker')
        worker._PRIVATE=slot; worker._SESSION=slot/'panel.session'
        with worker.exclusive_session():
            comm=worker.load_communications()
            api_id,api_hash=comm._credential_literals(worker._CREDENTIALS)
            client=readonly_saved_client(worker._SESSION,api_id,api_hash,comm._warp_address())
            result=asyncio.run(asyncio.wait_for(collect(client,expected_self_id=payload['expected_self_id'],limit=payload['limit']),30))
        print(json.dumps(result,ensure_ascii=True),flush=True)
    except BaseException as error:
        seconds=getattr(error,'seconds',None)
        result=(dict(error='flood_wait',retry_after=max(1,seconds))
                if type(error).__name__=='FloodWaitError' and type(seconds) is int
                else dict(error='history_import_unavailable'))
        print(json.dumps(result),flush=True)

if __name__=='__main__': main()
