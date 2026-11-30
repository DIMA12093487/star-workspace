"""Parsed HTTP router. Handler MUST enforce same-origin/Host/CSRF and body limits.

Mount /api/lead-workspace; use no-store responses. GET never contacts providers.
job_resolver(job_id) returns one saved job with its original accepted results.
No client message ingestion, arbitrary peers, filesystem paths or send routes.
"""
import re
from urllib.parse import parse_qs, urlsplit
from lead_workspace import Conflict, channels
from message_threads import ThreadStore


class LeadWorkspaceAPI:
    def __init__(self, repository, job_resolver, sync_thread=None, *, resolve_thread=None, account_choices=None):
        self.repository = repository
        self.job_resolver = job_resolver
        self.sync_thread = sync_thread
        self.resolve_thread = resolve_thread
        self.account_choices = account_choices
        self.threads = ThreadStore(repository)

    def detail(self, lead_id):
        lead = self.repository.get(lead_id)
        lead['channels'] = channels(lead['facts'])
        lead['threads'] = self.threads.for_lead(lead_id)
        lead['outbound_allowed'] = False
        lead['sync_available'] = self.sync_thread is not None
        lead['bind_available'] = self.resolve_thread is not None
        return lead

    def handle(self, method, path, body=None):
        try:
            parsed = urlsplit(path)
            parts = parsed.path.strip('/').split('/')
            if parts[:2]!=['api','lead-workspace']: return 404,{'error':'not_found'}
            route = parts[2:]
            if method not in {'GET','POST','PATCH'}: return 405,{'error':'method_not_allowed'}
            if method!='GET' and not isinstance(body,dict): return 400,{'error':'invalid_body'}
            if route==['accounts'] and method=='GET':
                try:
                    choices = self.account_choices() if self.account_choices else []
                    items = []
                    for item in choices:
                        if item.get('provider') not in {'telegram','email','whatsapp','vk'}: continue
                        ident = item.get('id')
                        if not isinstance(ident,str) or not re.fullmatch(r'[\w@:+.\-]{1,200}',ident) or '..' in ident: continue
                        label = item.get('label') or item.get('display_name') or {'telegram':'Telegram','email':'Почта','whatsapp':'WhatsApp','vk':'VK'}[item['provider']]
                        items.append(dict(id=ident,provider=item['provider'],label=str(label)[:160],read_available=item.get('read_available') is True and item['provider'] in {'telegram','email'} and self.resolve_thread is not None))
                    return 200,{'items':items,'outbound_allowed':False}
                except Exception:
                    return 503,{'error':'accounts_unavailable'}
            if route==['import'] and method=='POST':
                if set(body)-{'job_id','keys'}: raise ValueError('Unexpected import fields')
                job_id = body.get('job_id')
                if not isinstance(job_id,str) or not re.fullmatch(r'[\w-]{1,128}',job_id): raise ValueError('Invalid job ID')
                job = self.job_resolver(job_id)
                if not isinstance(job,dict) or job.get('id')!=job_id: raise ValueError('Resolved job mismatch')
                return 200,{'lead_ids':self.repository.import_selected(job,body.get('keys'))}
            if route==['legacy']:
                if method=='POST': return 200,{'id':self.repository.import_legacy(body),'claims_kind':'manual_unverified'}
                if method=='GET': return 200,{'items':self.repository.legacy()}
            if route==['leads'] and method=='GET':
                filters = {k:v[-1] for k,v in parse_qs(parsed.query).items()}
                rows = self.repository.list(filters)
                for row in rows:
                    threads = self.threads.for_lead(row['id'])
                    row['accounts'] = sorted({t['account_id'] for t in threads})
                    last = max(threads,key=lambda t:t['reply']['last_contact'] or '',default=None)
                    row['reply'] = last['reply'] if last else {'state':'not_checked','stale':True,'last_contact':None}
                    row['last_contact'] = row['reply']['last_contact']
                if filters.get('account'): rows = [r for r in rows if filters['account'] in r['accounts']]
                if filters.get('reply_state'): rows = [r for r in rows if r['reply']['state']==filters['reply_state']]
                if filters.get('sort')=='last_contact':
                    rows = sorted((r for r in rows if r['last_contact']),key=lambda r:(r['last_contact'],r['id']),reverse=filters.get('direction')=='desc') + [r for r in rows if not r['last_contact']]
                return 200,{'items':rows,'total':len(rows),'outbound_allowed':False}
            if len(route)>=2 and route[0]=='leads' and re.fullmatch(r'[0-9a-f-]{36}',route[1]):
                lead_id = route[1]
                if len(route)==2:
                    if method=='GET': return 200,self.detail(lead_id)
                    if method=='PATCH':
                        self.repository.update(lead_id,body.get('revision'),body.get('changes'))
                        return 200,self.detail(lead_id)
                if route[2:]==['bind'] and method=='POST':
                    lead = self.repository.get(lead_id)
                    if set(body)!={'provider','account_id','endpoint','approved'} or body.get('approved') is not True:
                        raise ValueError('Explicit scoped approval required')
                    provider, account_id, endpoint = body['provider'], body['account_id'], body['endpoint']
                    if not isinstance(provider,str) or provider not in {'telegram','email','whatsapp','vk'}: raise ValueError('Invalid provider')
                    if not isinstance(account_id,str) or not re.fullmatch(r'[\w@:+.\-]{1,200}',account_id) or '..' in account_id: raise ValueError('Invalid account')
                    if not isinstance(endpoint,str) or endpoint not in channels(lead['facts']).get(provider,[]): raise ValueError('Unsaved endpoint')
                    if self.resolve_thread is None or provider not in {'telegram','email'}: return 503,{'error':'provider_unavailable'}
                    try:
                        resolved = self.resolve_thread(provider,account_id,endpoint)
                        if not isinstance(resolved,dict) or any(resolved.get(k)!=v for k,v in [('provider',provider),('account_id',account_id),('endpoint',endpoint)]) or not resolved.get('self_id'):
                            raise ValueError('Binding identity mismatch')
                        thread_id = self.threads.bind(lead_id,provider,account_id,resolved['peer_id'],endpoint,True)
                    except Exception:
                        return 503,{'error':'provider_unavailable','message':'Не удалось подтвердить выбранный контакт и аккаунт.'}
                    return 200,{'thread_id':thread_id}
                if route[2:]==['audit'] and method=='GET': return 200,{'items':self.repository.audit(lead_id)}
                if route[2:]==['sync'] and method=='POST':
                    self.repository.get(lead_id)
                    if self.sync_thread is None:
                        return 503,{'error':'provider_unavailable','message':'Чтение выбранного диалога ещё не подключено. Сохранённые сообщения не изменены.'}
                    if set(body)!={'thread_id'}: raise ValueError('Select one approved thread')
                    if not isinstance(body['thread_id'],str) or not re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',body['thread_id']):
                        raise ValueError('Invalid thread ID')
                    thread = self.threads.read(body['thread_id'])
                    if thread['lead_id']!=lead_id: raise ValueError('Thread belongs to another lead')
                    binding = {k:thread[k] for k in ('id','lead_id','provider','account_id','peer_id','endpoint','approved_at')}
                    try:
                        result = self.sync_thread(binding)
                        self.threads.ingest(thread['id'],binding,result['messages'],result['coverage'])
                    except Exception:
                        # Provider exceptions may contain private server/session information.
                        coverage = dict(thread['coverage'],error='provider_unavailable',complete=False)
                        self.threads.ingest(thread['id'],binding,[],coverage)
                        return 503,{'error':'provider_unavailable','message':'Не удалось обновить выбранный диалог. Сохранённая история оставлена.'}
                    return 200,self.detail(lead_id)
            return 404,{'error':'not_found'}
        except Conflict:
            return 409,{'error':'revision_conflict','message':'Карточка изменилась. Обновите её перед сохранением.'}
        except KeyError:
            return 404,{'error':'not_found'}
        except (ValueError,TypeError):
            return 400,{'error':'invalid_request'}
