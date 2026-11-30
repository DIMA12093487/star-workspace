"""Passive scoped adapter selection; general campaign sender remains unavailable."""
import json
from mailing_campaigns import email_subject
from pathlib import Path


def load_policy(path):
    try:
        path=Path(path)
        if path.is_symlink() or path.stat().st_size>10000:return {}
        result=json.loads(path.read_text(encoding='utf-8'))
        required={'enabled','lead_id','provider','point_key','job_id','channels','account_ids'}
        if not isinstance(result,dict) or set(result)!=required or result.get('enabled') is not True or result.get('provider')!='manual':return {}
        if any(not isinstance(result.get(k),str) or not result[k] for k in ('lead_id','point_key','job_id')):return {}
        if not isinstance(result['channels'],dict) or set(result['channels'])!={'telegram','whatsapp','email'}:return {}
        if not all(isinstance(v,str) and v for v in result['channels'].values()):return {}
        if not isinstance(result['account_ids'],dict) or set(result['account_ids'])!=set(result['channels']):return {}
        if not all(isinstance(ids,list) and ids and all(isinstance(i,str) and i for i in ids) for ids in result['account_ids'].values()):return {}
        return result
    except (OSError,ValueError,TypeError):return {}


class OwnTestAdapters:
    def __init__(self,registry_factory,policy):
        self.registry_factory,self.policy=registry_factory,policy

    def _adapter(self,channel,account_id):
        policy=self.policy()
        if policy.get('enabled') is not True or account_id not in policy.get('account_ids',{}).get(channel,[]):raise ValueError('Этот аккаунт не разрешён для тестовой отправки')
        endpoints=policy['channels']
        registry=self.registry_factory()
        if channel=='whatsapp':
            from own_test_whatsapp import WhatsAppTestAdapter
            return WhatsAppTestAdapter(registry,endpoints[channel])
        if channel in {'telegram','email'}:
            from own_test_tg_email import TelegramEmailTestAdapters
            return TelegramEmailTestAdapters(registry,{key:endpoints[key] for key in ('telegram','email')})
        raise ValueError('Channel not allowed')

    def available(self,channel,account_id):
        try:return self._adapter(channel,account_id).available(channel,account_id)
        except Exception:return {'ready':False,'reason':'Тестовый отправщик не готов или аккаунт недоступен'}

    def send(self,channel,account_id,endpoint,text,*,subject=''):
        email_subject(channel,subject)
        if self.policy().get('channels',{}).get(channel)!=endpoint:raise ValueError('Разрешённый адресат изменился')
        return self._adapter(channel,account_id).send(channel,account_id,endpoint,text,**({'subject':subject} if channel=='email' else {}))
