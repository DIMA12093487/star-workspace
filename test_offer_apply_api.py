"""Тесты offer_apply_api: применение шаблона со слотами к выбранной точке."""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from offer_apply_api import handle


def make_settings(tmp: Path, threshold=3.5):
    path = tmp / 'mailing-settings.json'
    path.write_text(json.dumps({
        'rating_bad_below': threshold,
        'templates': [
            {'id': 'tpl-bad', 'title': 'Есть плохие точки', 'condition': 'universal',
             'text': 'Здравствуйте, [название]! [плохие 2] — рейтинг ниже нормы при [отзывы] отзывах. Сайт: [сайт].'},
            {'id': 'tpl-none', 'title': 'Пустой', 'condition': 'universal', 'text': 'Привет [худшая]!'},
        ],
    }, ensure_ascii=False), encoding='utf-8')
    return path


def make_lead_db(tmp: Path):
    path = tmp / 'lead-workspace.sqlite3'
    db = sqlite3.connect(path)
    db.execute('CREATE TABLE workspace_leads(id TEXT PRIMARY KEY, point_key TEXT)')
    db.execute('CREATE TABLE workspace_occurrences(lead_id TEXT, search_date TEXT, facts TEXT)')
    lid = 'lead-1'
    db.execute('INSERT INTO workspace_leads VALUES(?,?)', (lid, 'manual:repustar-test'))
    rows = [
        ('2026-12-01', {'key': 'manual:repustar-test', 'name': 'РепуСтар', 'address': 'ул. Тверская, 7, Москва',
                        'rating': 4.6, 'reviews': 120, 'site': 'https://repustar.pro', 'vk': 'https://vk.ru/repustar'}),
        ('2026-12-02', {'key': 'manual:repustar-test#1', 'name': 'РепуСтар — тест 1', 'rating': 2.9, 'reviews': 4}),
        ('2026-12-03', {'key': 'manual:repustar-test#2', 'name': 'РепуСтар — тест 2', 'rating': 3.2, 'reviews': 11}),
    ]
    for date, facts in rows:
        db.execute('INSERT INTO workspace_occurrences VALUES(?,?,?)', (lid, date, json.dumps(facts, ensure_ascii=False)))
    db.commit()
    db.close()
    return path


class Apply(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.settings = make_settings(self.tmp)
        self.lead_db = make_lead_db(self.tmp)

    def handle(self, body, resolver=None):
        return handle('POST', '/api/mailings/apply-template', body,
                      resolver=resolver, settings_path=self.settings, lead_db=self.lead_db)

    def test_manual_template_with_bad_points(self):
        status, data = self.handle({'template_id': 'tpl-bad', 'job_id': 'manual:repustar-test', 'key': 'manual:repustar-test'})
        self.assertEqual(status, 200)
        self.assertEqual(data['name'], 'РепуСтар')
        self.assertIn('2.9, 3.2', data['text'])
        self.assertIn('РепуСтар', data['text'])
        self.assertIn('https://repustar.pro', data['text'])
        self.assertEqual(data['threshold'], 3.5)

    def test_manual_point_reviews_slot_uses_main_point(self):
        status, data = self.handle({'template_id': 'tpl-bad', 'job_id': 'manual:repustar-test', 'key': 'manual:repustar-test#1'})
        self.assertEqual(status, 200)
        self.assertIn('4 отзывах', data['text'])

    def test_job_result_slots(self):
        def resolver(job_id):
            return {'id': job_id, 'created_at': '2026-12-01', 'results': [
                {'key': 'pt1', 'accepted': True, 'name': 'Кофейня', 'address': 'ул. Арбат, 1, Москва, 119002',
                 'rating': 3.1, 'reviews': 134, 'categories': ['Кофейня'], 'site': '', 'vk': '', 'telegram': '', 'whatsapp': ''},
            ]}
        status, data = self.handle({'template_id': 'tpl-none', 'job_id': 'job-abc', 'key': 'pt1'}, resolver=resolver)
        self.assertEqual(status, 200)
        self.assertIn('3.1', data['text'])
        self.assertEqual(data['name'], 'Кофейня')

    def test_missing_template(self):
        status, data = self.handle({'template_id': 'nope', 'job_id': 'manual:repustar-test', 'key': 'manual:repustar-test'})
        self.assertEqual(status, 400)
        self.assertIn('Шаблон не найден', data['error'])

    def test_bad_body(self):
        status, data = self.handle({'template_id': 'tpl-none'})
        self.assertEqual(status, 400)

    def test_wrong_method(self):
        status, _ = handle('GET', '/api/mailings/apply-template', None,
                           settings_path=self.settings, lead_db=self.lead_db)
        self.assertEqual(status, 405)


if __name__ == '__main__':
    unittest.main()
