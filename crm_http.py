"""Explicit CRM HTTP boundary sharing the application's live Store."""
from crm_auth import Auth, AuthError, OWNER
import re
from urllib.parse import quote


class Router:
    def __init__(self, store):
        self.store = store
        self.auth = Auth(store)
        self._core = None
        self._docs = None

    @property
    def core(self):
        if self._core is None:
            from crm_core import Core
            self._core = Core(self.store)
        return self._core

    def sync_employee(self, employee):
        return self.core.execute('employee.upsert', employee, dict(OWNER))

    @property
    def docs(self):
        if self._docs is None:
            from crm_documents import Documents
            self._docs = Documents(self.store,
                get_context=lambda actor, deal_id: self.core.document_context(actor, deal_id),
                record_event=lambda *args: self.core.record_event(*args))
        return self._docs

    def dispatch(self, handler, write):
        from crm_core import CRMConflict
        try:
            return self._dispatch(handler, write)
        except CRMConflict:
            handler.reply(409, {'error':'Запись изменена; обновите данные'}); return True
        except ValueError as exc:
            error = {'error':'Некорректные параметры запроса'}
            missing = getattr(exc, 'missing_fields', None)
            if isinstance(missing, list) and all(isinstance(v,str) for v in missing): error['missing_fields'] = missing
            handler.reply(400, error); return True

    def _dispatch(self, handler, write):
        path = handler.path
        cookie = handler.headers.get('Cookie', '')
        if not write and path == '/' and self.auth.configured():
            actor = self.auth.actor(cookie)
            if not actor or actor['role'] != 'owner':
                handler.reply(303, {'redirect':'/crm'}, headers={'Location':'/crm'}); return True
        if not path.startswith('/api/crm/'):
            if path.startswith('/api/'):
                self.auth.require(cookie, owner=True)
            return False
        if not write and path == '/api/crm/session':
            handler.reply(200, self.auth.session(cookie)); return True
        body = handler.body() if write else None
        result = None
        if write and path == '/api/crm/auth/setup':
            result = self.auth.setup(body, self.sync_employee)
        elif write and path == '/api/crm/auth/login':
            result = self.auth.login(body)
        elif write and path == '/api/crm/auth/logout':
            result = self.auth.logout(body, cookie)
        elif write and path == '/api/crm/auth/accept-invite':
            result = self.auth.accept(body, self.sync_employee)
        if result is not None:
            data, session_cookie = result
            handler.reply(200, data, headers={'Set-Cookie': session_cookie}); return True
        actor = self.auth.require(cookie)
        if write and path == '/api/crm/users/invite' and not self.auth.configured():
            raise AuthError(409, 'Сначала настройте пароль владельца')
        if path in ('/api/crm/users', '/api/crm/users/invite', '/api/crm/users/revoke'):
            self.auth.require(cookie, owner=True)
            if not write and path == '/api/crm/users':
                handler.reply(200, self.auth.users()); return True
            if write and path == '/api/crm/users/invite':
                handler.reply(200, self.auth.invite(body, actor)); return True
            if write and path == '/api/crm/users/revoke':
                handler.reply(200, self.auth.revoke(body, self.sync_employee)); return True
        if not write and path == '/api/crm/workspace':
            handler.reply(200, self.core.snapshot(actor)); return True
        if not write and path == '/api/crm/documents/config':
            handler.reply(200, self.docs.config(actor)); return True
        if not write and path == '/api/crm/documents':
            handler.reply(200, self.docs.list(actor)); return True
        if write and path == '/api/crm/documents/issuer':
            self.auth.require(cookie, owner=True)
            handler.reply(200, self.docs.save_issuer(body, actor)); return True
        if write and path == '/api/crm/documents/customer-requisites':
            handler.reply(200, self.docs.save_customer_requisites(body, actor)); return True
        match = re.fullmatch(r'/api/crm/documents/customer-requisites/([a-f0-9]{32})', path)
        if not write and match:
            handler.reply(200, self.docs.customer_requisites(match[1], actor)); return True
        if write and path == '/api/crm/documents/generate':
            handler.reply(200, self.docs.generate(body, actor)); return True
        match = re.fullmatch(r'/api/crm/documents/([a-f0-9]{32})/download', path)
        if not write and match:
            document = self.docs.download(match[1], actor)
            filename = document['filename']
            if (not isinstance(filename,str) or not filename or len(filename)>200
                or any(ord(c)<32 for c in filename) or any(c in filename for c in '/\\:')):
                raise ValueError('Некорректное имя документа')
            handler.reply(200, document['bytes'], document['content_type'],
                headers={'Content-Disposition': "attachment; filename=contract.docx; filename*=UTF-8''" + quote(filename, safe='')})
            return True
        actions = {
            '/api/crm/customers/create':'customer.create', '/api/crm/customers/update':'customer.update',
            '/api/crm/deals/create':'deal.create', '/api/crm/deals/update':'deal.update', '/api/crm/deals/move':'deal.move',
            '/api/crm/tasks/create':'task.create', '/api/crm/tasks/update':'task.update',
            '/api/crm/payments/record':'payment.record', '/api/crm/expenses/record':'expense.record'}
        if write and path in actions:
            if path in ('/api/crm/payments/record','/api/crm/expenses/record'): self.auth.require(cookie, owner=True)
            handler.reply(200, self.core.execute(actions[path], body, actor)); return True
        if write and path == '/api/crm/reports/import':
            self.auth.require(cookie,owner=True)
            from crm_report_history import import_report
            handler.reply(200,import_report(self.core,body,actor));return True
        if write and path == '/api/crm/source-sync':
            self.auth.require(cookie, owner=True)
            if body != {}: raise ValueError('Нужен пустой объект')
            from google_base import SHEET_ID, RANGE
            # Match existing mirror->Store lock ordering. Never call refresh/read_authority.
            with self.store.base.lock, self.store.lock:
                source = self.store.base.snapshot()
                if (source.get('state') not in ('ready','error') or not source.get('refreshed_at')
                    or source.get('source') != {'sheet_id': SHEET_ID, 'tab':'Заказчики', 'range':RANGE}
                    or not isinstance(source.get('rows'),list)
                    or source.get('row_count') != len(source['rows'])
                    or any(not isinstance(r,dict) or r.get('origin') != 'google_base' or not isinstance(r.get('source_fields'),dict) for r in source['rows'])):
                    raise ValueError('Нет доверенного снимка базы')
                result = self.core.sync_sources(source['rows'] + self.store.leads(), actor)
            handler.reply(200, result); return True
        raise AuthError(404, 'Маршрут CRM не найден')
