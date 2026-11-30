"""Pure parsed /api/mailings router; no providers, inbox access or sender.

Mounting handler MUST enforce Host/same-origin/CSRF, bounded JSON body and
Cache-Control: no-store. Instantiate repository only separately after backup.

MailingCampaignAPI(repository, job_resolver, *, account_choices=None,
                   lead_metadata=None, resolved_binding=None)
- job_resolver(job_id): authoritative original saved job (same contract as
  LeadWorkspaceAPI). Selection is exact (job_id,key), never latest CRM facts.
- account_choices(): authorized account snapshots; no service construction or
  login. Internal fields: id/provider/label/phase/connected/self_id,
  identity_verified. Missing identity/capability denies; safe DTO strips secrets.
- lead_metadata(source,key): read-only current saved metadata, including
  company_id (stable canonical company, NOT branch ID), status, blocked, refused,
  profile_restricted/private_identity_restricted. Return an explicit new-point
  default ONLY after checking persistent stop-lists/company suppression. Missing
  adapter or unknown metadata denies; do not import leads during preview.
- resolved_binding(source,key,channel,account_id,endpoint): ONLY previously
  authorized verified saved binding, no private lookup. Required fields:
  provider/account_id/endpoint/self_id/peer_id/verified/approved/
  private_identity_allowed. No arbitrary client peers or account/session paths.

Preview eligible means facts/binding eligible for preparation, NOT permission to
send. Current API always denies campaign start (409), even if snapshots claim
outbound_allowed=True: there is no implemented sender. Queue primitives exist
only as trusted internal APIs for future integration and isolated safety tests.
"""
import re
from urllib.parse import parse_qs, urlsplit
from lead_workspace import channels
from mailing_campaigns import CHANNELS, Conflict, channel, text, outbound_text, email_subject, required_email_subject

DENIAL = 'Отправка не подключена: нет разрешённого адаптера отправки. Сообщения не отправлены, очередь не запущена.'


class AdapterUnavailable(Exception):
    pass


def canonical_email(value):
    if not isinstance(value,str): return None
    # Saved public email only; no display names, mailto params, headers or inference.
    if len(value)>254 or not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,63}", value): return None
    local, domain = value.rsplit('@',1)
    if len(local)>64 or '..' in value or local.startswith('.') or local.endswith('.'): return None
    return local.casefold()+'@'+domain.casefold()


class MailingCampaignAPI:
    def __init__(self, repository, job_resolver, *, account_choices=None, lead_metadata=None, resolved_binding=None, test_outbound=None):
        self.repository=repository
        self.job_resolver=job_resolver
        self.account_choices=account_choices
        self.lead_metadata=lead_metadata
        self.resolved_binding=resolved_binding
        self.test_outbound=test_outbound

    @staticmethod
    def _call(callback, *args):
        try: return callback(*args)
        except Exception: raise AdapterUnavailable() from None

    def _accounts(self):
        rows=self._call(self.account_choices) if self.account_choices else []
        if not isinstance(rows,list) or len(rows)>300: raise AdapterUnavailable()
        result={}
        for row in rows:
            if not isinstance(row,dict) or row.get('provider') not in CHANNELS: raise AdapterUnavailable()
            ident=row.get('id')
            if not isinstance(ident,str) or not re.fullmatch(r'[\w@:+.\-]{1,200}',ident) or '..' in ident or ident in result:
                raise AdapterUnavailable()
            result[ident]=dict(row)
        return result

    @staticmethod
    def _safe_account(row):
        return dict(id=row['id'],provider=row['provider'],label=str(row.get('label') or row['provider'])[:160],
                    phase=str(row.get('phase') or 'unknown')[:80],connected=row.get('connected') is True,
                    outbound_allowed=False)

    def preview(self, body):
        allowed={'channel','selection','account_ids','text','template_id'}
        if isinstance(body,dict) and body.get('channel')=='email': allowed.add('subject')
        if not isinstance(body,dict) or set(body)-allowed: raise ValueError('Unexpected fields')
        provider=channel(body.get('channel')); message=outbound_text(provider,body.get('text'))
        subject=email_subject(provider,body.get('subject',''))
        template=None
        if 'template_id' in body:
            template=self.repository.get_template(body['template_id'])
            if template['channel']!=provider: raise ValueError('Template channel mismatch')
        selection=body.get('selection'); ids=body.get('account_ids')
        if not isinstance(selection,list) or not 1<=len(selection)<=500: raise ValueError('Select 1..500 points')
        if not isinstance(ids,list) or not 1<=len(ids)<=50 or any(not isinstance(i,str) for i in ids) or len(set(ids))!=len(ids):
            raise ValueError('Select accounts')
        accounts=self._accounts()
        if any(i not in accounts or accounts[i]['provider']!=provider for i in ids): raise ValueError('Account not owned or wrong channel')
        usable=[accounts[i] for i in ids if accounts[i].get('connected') is True and accounts[i].get('identity_verified') is True and accounts[i].get('self_id')]
        jobs={}; eligible=[]; skipped=[]; seen_recipients=set(); seen_companies=set(); seen_refs=set()
        for ref in selection:
            if not isinstance(ref,dict) or set(ref)!={'job_id','key'}: raise ValueError('Exact saved references required')
            job_id=text(ref['job_id'],128,'job id'); key=text(ref['key'],500,'point key')
            if not re.fullmatch(r'[\w-]{1,128}',job_id): raise ValueError('Invalid job id')
            if job_id not in jobs:
                job=self._call(self.job_resolver,job_id)
                if not isinstance(job,dict) or job.get('id')!=job_id or not job.get('created_at'): raise ValueError('Saved job mismatch')
                source={'maps':'yandex','google_maps':'google','dgis':'2gis'}.get(job.get('kind','maps'))
                if not source: raise ValueError('Invalid source')
                saved=job.get('results')
                if not isinstance(saved,list) or any(not isinstance(r,dict) or not isinstance(r.get('key'),str) or not r['key'] for r in saved): raise ValueError('Invalid saved results')
                index={r['key']:r for r in saved}
                if len(index)!=len(saved): raise ValueError('Ambiguous saved keys')
                jobs[job_id]=(source,index)
            source,index=jobs[job_id]
            if key not in index or ('accepted' in index[key] and index[key]['accepted'] is not True): raise ValueError('Not an accepted saved result')
            facts=index[key]; item=dict(job_id=job_id,key=key,source=source)
            reason=None; recipient=None; chosen=None
            metadata=self._call(self.lead_metadata,source,key) if self.lead_metadata else None
            if not isinstance(metadata,dict) or not isinstance(metadata.get('company_id'),str) or not metadata['company_id'].strip():
                reason='metadata_unavailable'
            elif metadata.get('blocked') is not False or metadata.get('refused') is not False or metadata.get('status') in {'declined','refused','blocked'}:
                reason='refused_or_blocked'
            elif metadata.get('profile_restricted') or metadata.get('private_identity_restricted'):
                reason='private_identity_restricted'
            elif not usable: reason='account_identity_unverified_or_disconnected'
            endpoints=channels(facts).get(provider,[])
            if reason is None:
                if provider=='email':
                    recipient=next((c for c in (canonical_email(v) for v in endpoints) if c),None)
                    chosen=usable[0]
                elif self.resolved_binding:
                    for account in usable:
                        for endpoint in endpoints:
                            binding=self._call(self.resolved_binding,source,key,provider,account['id'],endpoint)
                            if not isinstance(binding,dict): continue
                            expected=dict(provider=provider,account_id=account['id'],self_id=account['self_id'],endpoint=endpoint,
                                          verified=True,approved=True,private_identity_allowed=True)
                            if any(type(binding.get(k)) is not type(v) or binding.get(k)!=v for k,v in expected.items()): continue
                            peer=binding.get('peer_id')
                            # Require stable provider peer IDs; URLs/usernames/phones are not bindings.
                            if not isinstance(peer,str) or not re.fullmatch(r'[A-Za-z0-9_:@.\-]{1,200}',peer): continue
                            recipient=provider+':'+peer; chosen=account; break
                        if recipient: break
                if not recipient: reason='public_email_missing' if provider=='email' else 'verified_binding_required'
            if reason is None:
                company=text(metadata['company_id'],500,'company id')
                if (job_id,key) in seen_refs or recipient in seen_recipients or company in seen_companies or self.repository.is_reserved(provider,recipient,company):
                    reason='duplicate_or_reserved'
                else:
                    seen_refs.add((job_id,key)); seen_recipients.add(recipient); seen_companies.add(company)
                    item.update(company_id=company,recipient=recipient,account_id=chosen['id'])
            if reason: skipped.append(dict(item,reason=reason))
            else: eligible.append(item)
        return dict(eligible=eligible,skipped=skipped,counts=dict(selected=len(selection),eligible=len(eligible),skipped=len(skipped)),
                    outbound_allowed=False,reason=DENIAL,**({'subject':subject} if provider=='email' else {}))

    def handle(self, method, path, body=None):
        try:
            parsed=urlsplit(path); route=parsed.path.strip('/').split('/')
            if route[:2]!=['api','mailings']: return 404,dict(error='not_found')
            route=route[2:]
            if method not in {'GET','POST','PATCH'}: return 405,dict(error='method_not_allowed')
            if method!='GET' and not isinstance(body,dict): raise ValueError('JSON object required')
            if method=='GET' and route==['attempt']:
                query=parse_qs(parsed.query,keep_blank_values=True)
                if set(query)!={'key'} or len(query['key'])!=1: raise ValueError('One key required')
                return 200,self.repository.attempt(query['key'][0])
            if method=='POST' and route in (['preview'],['campaigns']) and self.test_outbound is not None and self.test_outbound.relevant(body):
                try:
                    result=self.test_outbound.start(body) if route==['campaigns'] else self.test_outbound.preview(body)
                    return 200,result
                except (ValueError,KeyError):
                    return 409,dict(error='test_outbound_denied',outbound_allowed=False,reason='Тестовая отправка запрещена: проверьте единственного получателя РепуСтар, неизменность контактов и один готовый аккаунт.')
            if route==['accounts'] and method=='GET':
                items=[]
                for row in self._accounts().values():
                    item=self._safe_account(row)
                    if self.test_outbound is not None:
                        item['test_outbound_ready']=self.test_outbound.account_ready(row['provider'],row['id'])
                    items.append(item)
                return 200,dict(items=items,outbound_allowed=False)
            if route==['templates']:
                if method=='GET':
                    query=parse_qs(parsed.query,keep_blank_values=True)
                    if set(query)!={'channel'} or len(query['channel'])!=1: raise ValueError('One channel required')
                    return 200,dict(items=self.repository.list_templates(query['channel'][0]))
                if method=='POST':
                    if set(body)-({'channel','name','text','subject'} if body.get('channel')=='email' else {'channel','name','text'}) or not {'channel','name','text'}<=set(body): raise ValueError('Unexpected template fields')
                    required_email_subject(body['channel'],body.get('subject',''))
                    return 200,self.repository.save_template(body['channel'],body['name'],body['text'],subject=body.get('subject',''))
            if len(route)>=2 and route[0]=='templates':
                if len(route)==3 and route[2]=='delete' and method=='POST':
                    if body: raise ValueError('Empty delete body required')
                    return 200,self.repository.delete_template(route[1])
                if len(route)==3 and route[2]=='use' and method=='POST':
                    if body: raise ValueError('Empty use body required')
                    return 200,self.repository.use_template(route[1])
                if len(route)==2 and method=='PATCH':
                    if set(body)-({'channel','name','text','revision','subject'} if body.get('channel')=='email' else {'channel','name','text','revision'}) or not {'channel','name','text','revision'}<=set(body): raise ValueError('Unexpected template fields')
                    if 'subject' in body: required_email_subject(body['channel'],body['subject'])
                    return 200,self.repository.save_template(body['channel'],body['name'],body['text'],template_id=route[1],revision=body['revision'],**({'subject':body['subject']} if 'subject' in body else {}))
            if route==['preview'] and method=='POST': return 200,self.preview(body)
            if route==['campaigns'] and method=='POST':
                payload=dict(body); text(payload.pop('idempotency_key',None),200,'idempotency key')
                preview=self.preview(payload)
                # Fail closed independently of client or cached capability flags.
                return 409,dict(error='outbound_denied',status='denied',counts=preview['counts'],outbound_allowed=False,reason=DENIAL)
            return 404,dict(error='not_found')
        except AdapterUnavailable:
            return 503,dict(error='authoritative_data_unavailable',reason='Не удалось проверить сохранённые данные или аккаунты. Отправка запрещена.')
        except Conflict:
            return 409,dict(error='revision_conflict')
        except KeyError:
            return 404,dict(error='not_found')
        except (ValueError,TypeError):
            return 400,dict(error='invalid_request')
