# VK-рассылка: правленый в карточке лида VK-контакт должен быть авторитетным
# получателем (снапшот поиска — запасной источник). Защиты blocked/refused
# и «получатель должен существовать» сохраняются.
import tempfile
import unittest
from pathlib import Path

from vk_mailing_send import handle

JOB_ID = 'a' * 32
KEY = 'yandex:100500'
ACCOUNT = 'b' * 32
SNAPSHOT_VK = 'https://vk.com/oldclub'
LEAD_VK = 'https://vk.com/newclub'

class FakeRegistry:
    root = Path('.')

    def accounts(self, provider):
        assert provider == 'vk'
        return [dict(id=ACCOUNT, name='Test Sender', session_saved=True, phase='connected')]


def make_body(endpoint, text='Привет, тест VK'):
    return dict(action='c' * 32, selection=dict(job_id=JOB_ID, key=KEY), account_id=ACCOUNT,
                endpoint=endpoint, text=text, confirmed=True)


def make_job():
    return dict(id=JOB_ID, kind='maps', created_at='2026-12-01T00:00:00+00:00',
                results=[dict(key=KEY, name='Компания', vk=[SNAPSHOT_VK])])


class VkLeadContactTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.jobs = {JOB_ID: make_job()}
        self.sent = []

    def tearDown(self):
        self.tmp.cleanup()

    def run_handle(self, endpoint, contact_facts=None, metadata=None, send=None):
        def default_send(slot, expected_name, boundary, *, slug=None, text='', **_):
            boundary('12345')
            return 'accepted'
        result = handle('POST', '/api/mailings/vk-send', make_body(endpoint),
                        self.folder, FakeRegistry(), self.jobs.get,
                        metadata or (lambda source, key: dict(company_id='company-1', status='new',
                                                              blocked=False, refused=False)),
                        send=send or default_send, contact_facts=contact_facts)
        return result

    def test_endpoint_fixed_in_catalog_card_is_accepted(self):
        # В снапшоте старый VK, в карточке лида — исправленный: отправка идёт на новый.
        status, data = self.run_handle(LEAD_VK, contact_facts=lambda s, k: dict(vk=[LEAD_VK]))
        self.assertEqual(status, 200)
        self.assertEqual(data.get('status'), 'accepted')

    def test_catalog_edit_overrides_snapshot_alias(self):
        # Правка перекрывает даже снапшотные алиасы (vk_urls) и старые значения.
        def facts(source, key):
            return dict(vk_urls=[SNAPSHOT_VK], vk=[LEAD_VK])
        status, data = self.run_handle(LEAD_VK, contact_facts=facts)
        self.assertEqual(status, 200)
        self.assertEqual(data.get('status'), 'accepted')

    def test_unknown_endpoint_still_rejected(self):
        status, data = self.run_handle('https://vk.com/nowhere',
                                       contact_facts=lambda s, k: dict(vk=[LEAD_VK]))
        self.assertEqual(status, 409)

    def test_without_resolver_snapshot_only_keeps_old_behavior(self):
        # Без резолвера правок (старые вызовы) — только снапшот, нового VK нет.
        status, data = self.run_handle(LEAD_VK)
        self.assertEqual(status, 409)

    def test_empty_resolver_result_rejects(self):
        status, data = self.run_handle(LEAD_VK, contact_facts=lambda s, k: None)
        self.assertEqual(status, 409)

    def test_snapshot_endpoint_still_works(self):
        status, data = self.run_handle(SNAPSHOT_VK, contact_facts=lambda s, k: dict(vk=[LEAD_VK]))
        self.assertEqual(status, 200)
        self.assertEqual(data.get('status'), 'accepted')

    def test_blocked_lead_rejected_even_if_endpoint_matches(self):
        metadata = lambda source, key: dict(company_id='company-1', status='blocked',
                                            blocked=True, refused=False)
        status, data = self.run_handle(LEAD_VK, contact_facts=lambda s, k: dict(vk=[LEAD_VK]),
                                       metadata=metadata)
        self.assertEqual(status, 409)

    def test_manual_test_card_without_job_snapshot_is_accepted(self):
        # Тестовая карточка РепуСтар: job-снапшота нет, контакт берётся из карточки.
        def facts(source, key):
            assert source == 'manual' and key == 'manual:repustar-test'
            return dict(vk=[LEAD_VK])
        body = make_body(LEAD_VK)
        body['selection'] = dict(job_id='manual:repustar-test', key='manual:repustar-test')
        def default_send(slot, expected_name, boundary, *, slug=None, text='', **_):
            boundary('12345')
            return 'accepted'
        status, data = handle('POST', '/api/mailings/vk-send', body, self.folder, FakeRegistry(),
                              self.jobs.get,
                              lambda s, k: dict(company_id='company-1', status='new', blocked=False, refused=False),
                              send=default_send, contact_facts=facts)
        self.assertEqual(status, 200)
        self.assertEqual(data.get('status'), 'accepted')

    def test_manual_card_without_resolver_is_rejected(self):
        # Без резолвера правок manual-карточка отклоняется (fail closed).
        body = make_body(LEAD_VK)
        body['selection'] = dict(job_id='manual:repustar-test', key='manual:repustar-test')
        def default_send(slot, expected_name, boundary, *, slug=None, text='', **_):
            boundary('12345')
            return 'accepted'
        status, data = handle('POST', '/api/mailings/vk-send', body, self.folder, FakeRegistry(),
                              self.jobs.get,
                              lambda s, k: dict(company_id='company-1', status='new', blocked=False, refused=False),
                              send=default_send)
        self.assertEqual(status, 409)


if __name__ == '__main__':
    unittest.main()
