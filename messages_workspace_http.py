"""HTTP-neutral /api/messages router, mounted by the existing protected handler.

Constructor: MessagesWorkspaceAPI(lead_api, jobs_reader). jobs_reader is passive
and returns authoritative FULL saved jobs (not list summaries). Same-origin,
CSRF, body limits and Cache-Control:no-store remain the host's responsibility.
GET is local-only; import, bind and sync always require explicit POSTs. No send.
"""
import re
from urllib.parse import parse_qs, urlsplit
from messages_workspace import MessagesWorkspace, saved_points
from lead_workspace import Conflict


class MessagesWorkspaceAPI:
    def __init__(self, lead_api, jobs_reader, *, mailing_history=None, history_candidates=None):
        self.lead_api = lead_api
        self.repository = lead_api.repository
        self.workspace = MessagesWorkspace(lead_api, jobs_reader, mailing_history=mailing_history,history_candidates=history_candidates)

    def handle(self, method, path, body=None):
        try:
            parsed = urlsplit(path)
            if parsed.path != '/api/messages' and not parsed.path.startswith('/api/messages/'):
                return 404, {'error':'not_found'}
            route = parsed.path[len('/api/messages'):].strip('/').split('/')
            if method not in {'GET','POST','PATCH'}:
                return 405, {'error':'method_not_allowed'}
            if method != 'GET' and not isinstance(body, dict):
                return 400, {'error':'invalid_body'}
            if route[0] == 'lead-catalog':
                from lead_catalog import listing, archive, add_saved, edit_card
                if route == ['lead-catalog'] and method == 'GET':
                    items = listing(self.workspace)
                    return 200, {'items':items,'total':len(items)}
                if route == ['lead-catalog','add'] and method == 'POST' and set(body)=={'selections'}:
                    return 200, {'lead_ids':add_saved(self.lead_api,body['selections'])}
                if route == ['lead-catalog','manual'] and method == 'POST':
                    lead=self.repository.create_manual(body,allow_no_channels=True)
                    return 201, {'lead_id':lead['id']}
                if route == ['lead-catalog','yandex-preview'] and method == 'POST' and set(body)=={'url'}:
                    from lead_yandex_fill import lookup
                    try:return 200,lookup(self.workspace,body['url'])
                    except ValueError:raise
                    except Exception:return 503,{'error':'card_unavailable'}
                if route == ['lead-catalog','edit'] and method == 'PATCH':
                    return 200,edit_card(self.lead_api,body)
                if len(route)==2 and method=='PATCH' and re.fullmatch(r'[0-9a-f-]{36}',route[1]) and set(body)=={'archived','revision'}:
                    return 200,archive(self.repository,route[1],body['archived'],body['revision'])
                return 400, {'error':'invalid_request'}
            if route == ['accounts'] and method == 'GET':
                return self.lead_api.handle('GET', '/api/lead-workspace/accounts')
            if route == ['contacts']:
                if method == 'GET':
                    query = parse_qs(parsed.query, keep_blank_values=True)
                    if set(query) - {'provider','q'} or any(len(v) != 1 for v in query.values()):
                        raise ValueError('Unsupported contact filters')
                    filters = {k:v[0] for k,v in query.items()}
                    try:
                        items = self.workspace.contacts(filters)
                    except (ValueError, TypeError): raise
                    except Exception:
                        return 503, {'error':'saved_history_unavailable','outbound_allowed':False}
                    return 200, {'items':items,'total':len(items),'outbound_allowed':False}
                if method == 'POST':
                    lead = self.repository.create_manual(body)
                    return 201, self.lead_api.detail(lead['id'])
            if route == ['dialog-status'] and method == 'POST':
                if set(body) != {'id','status'} or body['status'] not in {'new','replied','interested','declined','paid'}:
                    raise ValueError('Invalid status')
                item = next((r for r in self.workspace.contacts({'provider':'telegram'})
                             if r['id'] == body['id'] and r.get('contacted') is True), None)
                if item is None or item.get('lead_id'):
                    raise Conflict('Reload dialog')
                if item['history_only']:
                    ident = self.repository.import_dialog(item)
                else:
                    job = self.lead_api.job_resolver(item['job_id'])
                    ident = self.repository.import_selected(job, [item['key']])[0]
                lead = self.repository.update(ident, 1, {'status':body['status']})
                return 200, {k:lead[k] for k in ('id','revision','status')}
            if route == ['import'] and method == 'POST':
                if set(body) != {'job_id','key'}: raise ValueError('Select one saved point')
                job_id, key = body['job_id'], body['key']
                if not isinstance(job_id, str) or not re.fullmatch(r'[\w-]{1,128}', job_id):
                    raise ValueError('Invalid job ID')
                if not isinstance(key, str) or not key: raise ValueError('Invalid point key')
                job = self.lead_api.job_resolver(job_id)
                if not isinstance(job, dict) or job.get('id') != job_id: raise ValueError('Resolved job mismatch')
                _, points = saved_points(job)
                if not any(p['key'] == key for p in points): raise ValueError('Not an accepted point')
                ident = self.repository.import_selected(job, [key])[0]
                return 200, dict(self.lead_api.detail(ident), lead_id=ident, lead_ids=[ident])
            if len(route)==3 and route[0]=='contacts' and route[2]=='suggest' and method=='POST':
                from dialog_advisor import suggest, ModelUnavailable
                from mailing_personalize_api import provider_from_settings
                provider = provider_from_settings(self.repository.path.parent / 'ai-settings.json')
                try:
                    return 200, suggest(self.lead_api,route[1],body,provider)
                except ValueError as error:
                    return 400, {'error':str(error)}
                except ModelUnavailable as error:
                    return 503, {'error':str(error)}
            # Convenience aliases; bind/sync retain the existing explicit approval
            # and selected server-stored thread checks. GET never invokes either.
            if len(route) in {2,3} and route[0] == 'contacts' and re.fullmatch(r'[0-9a-f-]{36}', route[1]):
                suffix = '/' + route[2] if len(route) == 3 else ''
                return self.lead_api.handle(method, '/api/lead-workspace/leads/' + route[1] + suffix, body)
            return 404, {'error':'not_found'}
        except Conflict:
            return 409, {'error':'lead_changed'}
        except KeyError:
            return 404, {'error':'not_found'}
        except (ValueError, TypeError):
            return 400, {'error':'invalid_request'}
