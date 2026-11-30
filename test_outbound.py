"""Explicit own-test-only outbound boundary. Never grants general campaign sending."""
import json
from lead_workspace import channels
from mailing_campaigns import Conflict, text, outbound_text, required_email_subject, safe_evidence

class OwnTestOutbound:
    def __init__(self, repository, policy, lead, adapters):
        self.repository,self.policy,self.lead,self.adapters=repository,policy,lead,adapters

    def relevant(self, body):
        policy=self.policy()
        selection=body.get('selection') if isinstance(body,dict) else None
        if not isinstance(selection,list):return False
        return any(isinstance(ref,dict) and (ref.get('key')==policy.get('point_key') or ref.get('job_id')==policy.get('job_id')) for ref in selection)

    def account_ready(self,channel,account_id):
        try:
            policy=self.policy()
            item,message,state=self._resolve(dict(channel=channel,account_ids=[account_id],selection=[{'job_id':policy.get('job_id'),'key':policy.get('point_key')}],text='Capability check only',**({'subject':'Capability check only'} if channel=='email' else {})))
            return state.get('ready') is True
        except Exception:return False

    def _resolve(self,body):
        p=self.policy()
        if not isinstance(p,dict) or p.get('enabled') is not True:raise ValueError('Тестовая отправка не разрешена')
        allowed={'channel','selection','account_ids','text','template_id','idempotency_key'}
        if body.get('channel')=='email':allowed.add('subject')
        if set(body)-allowed:raise ValueError('Unexpected fields')
        provider=body.get('channel')
        endpoint=p.get('channels',{}).get(provider)
        if provider not in {'telegram','whatsapp','email'} or not isinstance(endpoint,str):raise ValueError('Channel not allowed')
        if body.get('selection')!=[{'job_id':p.get('job_id'),'key':p.get('point_key')}]:raise ValueError('Разрешена только одна тестовая компания РепуСтар; уберите остальных получателей')
        accounts=body.get('account_ids')
        if not isinstance(accounts,list) or len(accounts)!=1 or not isinstance(accounts[0],str):raise ValueError('Для теста выберите ровно один отправляющий аккаунт')
        message=outbound_text(provider,body.get('text'))
        subject=required_email_subject(provider,body.get('subject',''))
        lead=self.lead(p['lead_id'])
        if lead.get('id')!=p['lead_id'] or lead.get('provider')!='manual' or lead.get('point_key')!=p['point_key'] or lead.get('facts',{}).get('is_test') is not True:raise ValueError('Test company identity mismatch')
        if lead.get('status') in {'blocked','declined','refused'} or lead.get('blocked') or lead.get('refused'):raise ValueError('Получатель отказался или заблокирован')
        if channels(lead['facts']).get(provider)!=[endpoint]:raise ValueError('Контакт изменился: нужно новое разрешение для адресата')
        if not any(o.get('job_id')==p['job_id'] for o in lead.get('occurrences',[])):raise ValueError('Manual record mismatch')
        if body.get('template_id'):
            template=self.repository.get_template(body['template_id'])
            if template['channel']!=provider or template['text']!=message:raise ValueError('Template changed')
            if provider=='email' and template.get('subject','')!=subject:raise ValueError('Template subject changed')
        state=self.adapters.available(provider,accounts[0])
        return dict(job_id=p['job_id'],key=p['point_key'],source='manual',company_id=p['lead_id'],recipient=endpoint,account_id=accounts[0]),message,state

    def preview(self,body):
        item,message,state=self._resolve(body)
        ready=state.get('ready') is True
        duplicate=self.repository.is_test_reserved(body['channel'],item)
        reason='Адресат уже зарезервирован: повторная отправка заблокирована' if duplicate else state.get('reason','')
        allowed=ready and not duplicate
        return dict(eligible=[item] if allowed else [],skipped=[] if allowed else [dict(item,reason=reason)],counts=dict(selected=1,eligible=int(allowed),skipped=int(not allowed)),outbound_allowed=allowed,test_only=True,reason='Только РепуСтар — тест. '+reason,**({'subject':body.get('subject','')} if body['channel']=='email' else {}))

    def start(self,body):
        # Freeze caller-owned input before authorization and provider dispatch.
        body=json.loads(json.dumps(body))
        key=text(body.get('idempotency_key'),200,'idempotency key')
        item,message,state=self._resolve(body)
        if state.get('ready') is not True:raise ValueError(state.get('reason') or 'Аккаунт не готов к тестовой отправке')
        # Durable shared recipient/company reservation prevents account rotation and races.
        campaign=self.repository.reserve_test(body['channel'],item,message,key,template=body.get('template_id') or None,**({'subject':body.get('subject','')} if body['channel']=='email' else {}))
        def authorize(claim):
            fresh,body_text,status=self._resolve(body)
            return fresh==item and body_text==message and status.get('ready') is True
        claim=self.repository.claim_next(campaign['id'],authorize=authorize)
        if claim is not None:
            # A crash or ambiguous provider error keeps this claim locked forever.
            evidence=dict(stage='provider_dispatch',send_invoked=None,provider_accepted=False)
            try:
                receipt=self.adapters.send(body['channel'],item['account_id'],item['recipient'],message,**({'subject':claim['subject']} if body['channel']=='email' and 'subject' in body else {}))
                evidence=dict(stage='provider_receipt',error_code='provider_receipt_unconfirmed',send_invoked=None,provider_accepted=False)
                if not isinstance(receipt,dict) or receipt.get('status')!='accepted' or not isinstance(receipt.get('provider_message_id'),str) or not receipt['provider_message_id']:raise RuntimeError('Provider result is not confirmed')
                evidence=dict(stage='receipt_storage',error_code='receipt_storage_failed',send_invoked=True,provider_accepted=True)
                self.repository.accept_test_claim(claim,receipt)
            except Exception as error:
                if not evidence.get('provider_accepted'): evidence=safe_evidence(getattr(error,'evidence',evidence))
                self.repository.record_unknown(claim['id'],claim['claim_token'],evidence=evidence)
        result=self.repository.campaign(campaign['id'])
        statuses={row['status'] for row in result['items']}
        result['status']='accepted' if statuses=={'accepted'} else 'unknown' if statuses & {'claimed','quarantined'} else 'pending' if 'reserved' in statuses else 'skipped'
        result['outbound_allowed']=False
        result['test_only']=True
        result['reason']=self.repository.attempt(key)['reason']
        return result
