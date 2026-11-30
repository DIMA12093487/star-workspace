"""Bounded selected-address IMAPS reads. No SMTP or flag changes.

INBOX plus one metadata-identified Sent folder; other folders remain excluded.
Search is a server-side candidate filter, NOT an exact address match; headers
are verified locally before any body fetch. Message-ID graph selection belongs
to ThreadStore. Text is untrusted plain text, never executable HTML.
"""
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from email.utils import getaddresses, parsedate_to_datetime
import re
import ssl
import socket
import threading
import time
from account_email import validate_config
from account_email_transport import PinnedIMAP


def email_address(value):
    if not isinstance(value,str) or len(value)>254 or not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,63}",value):
        raise ValueError('Invalid selected email address')
    return value.lower()


def _addresses(message,field):
    return {a.lower() for _,a in getaddresses(message.get_all(field,[]))}


def _direction(message,own,peer):
    senders=_addresses(message,'From'); recipients=_addresses(message,'To')|_addresses(message,'Cc')
    if senders=={peer} and own in recipients: return 'incoming'
    if senders=={own} and peer in recipients: return 'outgoing'
    return None


def _literal(data,uid,limit):
    for row in data:
        if isinstance(row,tuple) and len(row)==2 and isinstance(row[1],bytes):
            if not re.search(rb'\bUID '+uid.encode()+rb'\b',row[0]) or len(row[1])>limit: raise ValueError('Invalid mail response')
            return row[0],row[1]
    raise ValueError('Missing mail literal')


def read_email(config,endpoint,*,imap_factory=None,limit=30,max_bytes=131072,verify_only=False,attempt_timeout=40):
    config=validate_config(config); own=email_address(config['email']); peer=email_address(endpoint)
    if own==peer: raise ValueError('Selected address is own account')
    if type(limit) is not int or not 1<=limit<=30 or type(max_bytes) is not int or not 1024<=max_bytes<=131072: raise ValueError('Invalid read bounds')
    if not isinstance(attempt_timeout,(int,float)) or not 0<attempt_timeout<=40: raise ValueError("Invalid deadline")
    client=None; timer=None; deadline=time.monotonic()+attempt_timeout
    interrupted=threading.Event()
    def check(result):
        if interrupted.is_set() or time.monotonic()>=deadline: raise TimeoutError()
        if result[0]!='OK': raise ValueError('Mail operation failed')
        return result[1]
    try:
        client=(imap_factory or PinnedIMAP)(config['imap_host'],993,ssl_context=ssl.create_default_context(),timeout=8)
        def interrupt():
            interrupted.set()
            sock=getattr(client,'sock',None)
            if sock is not None:
                try: sock.shutdown(socket.SHUT_RDWR)
                except Exception: pass
                try: sock.close()
                except Exception: pass
        timer=threading.Timer(max(0,deadline-time.monotonic()),interrupt)
        timer.daemon=True; timer.start()
        check(client.login(config['email'],config['password']))
        if verify_only: return dict(self_id=own,endpoint=peer,peer_id=f'email:{own}:{peer}')
        folders=['INBOX']
        listing=check(client.list('""','"*"'))
        if len(listing)>256 or sum(len(x) for x in listing if isinstance(x,bytes))>65536: raise ValueError('Mailbox metadata too large')
        sent=[]
        for row in listing:
            if not isinstance(row,bytes): continue
            match=re.fullmatch(rb'\(([^)]*)\) (?:NIL|"(?:[^"\\]|\\.)*") ("(?:[^"\\\r\n]|\\.)*"|[^\s"{}]+)',row)
            if match and b'\\sent' in match[1].lower().split() and b'\\noselect' not in match[1].lower().split():
                name=match[2].decode('ascii')
                if name.upper().strip('"')!='INBOX': sent.append(name)
        # Ambiguous special-use metadata cannot authorize a guessed mailbox.
        if len(set(sent))==1: folders.append(sent[0])
        messages=[]; skipped=0; mailboxes={}
        for folder in folders:
            namespace='INBOX' if folder=='INBOX' else 'sent-'+__import__('hashlib').sha256(folder.encode('ascii')).hexdigest()[:24]
            check(client.select(folder,readonly=True))
            validity=client.response('UIDVALIDITY')[1][0].decode('ascii')
            if not re.fullmatch(r'[1-9][0-9]{0,19}',validity): raise ValueError('Missing UIDVALIDITY')
            criteria=f'(OR (FROM "{peer}" TO "{own}") (FROM "{own}" TO "{peer}"))'
            data=check(client.uid('SEARCH',None,criteria))
            raw=b' '.join(x for x in data if isinstance(x,bytes))
            if len(raw)>1000000: raise ValueError('Search response too large')
            uids=raw.decode('ascii').split()
            if any(not re.fullmatch(r'[1-9][0-9]{0,19}',u) for u in uids): raise ValueError('Invalid UID')
            selected=sorted(set(uids),key=int)[-limit:]
            for uid in selected:
                meta,header=_literal(check(client.uid('FETCH',uid,'(UID RFC822.SIZE BODY.PEEK[HEADER.FIELDS (FROM TO CC DATE MESSAGE-ID IN-REPLY-TO REFERENCES SUBJECT)]<0.16384>)')),uid,16384)
                parsed=BytesParser(policy=policy.default).parsebytes(header)
                direction=_direction(parsed,own,peer)
                size=re.search(rb'RFC822.SIZE ([0-9]+)',meta)
                if not direction or size is None or int(size[1])>max_bytes: skipped+=1; continue
                _,body=_literal(check(client.uid('FETCH',uid,f'(UID BODY.PEEK[]<0.{max_bytes}>)')),uid,max_bytes)
                parsed=BytesParser(policy=policy.default).parsebytes(body)
                if _direction(parsed,own,peer)!=direction: raise ValueError('Mail scope changed')
                try:
                    date=parsedate_to_datetime(str(parsed.get('Date','')))
                    if date.tzinfo is None: raise ValueError()
                except (ValueError,TypeError,OverflowError): skipped+=1; continue
                text=[]
                for part in parsed.walk():
                    if part.get_content_type()=='text/plain' and part.get_content_disposition()!='attachment':
                        text.append(part.get_content())
                event=dict(id=f'{namespace}:{validity}:{uid}',mailbox=namespace,direction=direction,timestamp=date.astimezone(timezone.utc).isoformat(),text='\n'.join(text)[:max_bytes],message_id=str(parsed.get('Message-ID','')).strip(),references=re.findall(r'<[^<>\s]+>',str(parsed.get('References',''))),uidvalidity=validity,addresses=sorted(_addresses(parsed,'From')|_addresses(parsed,'To')|_addresses(parsed,'Cc')))
                reply=str(parsed.get('In-Reply-To','')).strip()
                if reply: event['in_reply_to']=reply
                from message_threads import validate_email_metadata
                try: validate_email_metadata(event)
                except ValueError: skipped+=1; continue
                messages.append(event)
            mailboxes[namespace]=dict(uidvalidity=validity,limited=len(uids)>limit)
        checked=datetime.now(timezone.utc).isoformat()
        return dict(messages=messages,coverage=dict(complete=False,history_complete=False,checked_at=checked,through=checked,mailbox='INBOX',uidvalidity=mailboxes['INBOX']['uidvalidity'],mailboxes=mailboxes,sent_available=len(folders)==2,limited=any(m['limited'] for m in mailboxes.values()),skipped=skipped,scope='selected_address'))
    except Exception:
        raise ValueError('Selected mailbox read unavailable') from None
    finally:
        config.clear()
        if timer is not None: timer.cancel()
        if client is not None:
            try: client.logout()
            except Exception:
                try: client.shutdown()
                except Exception: pass
