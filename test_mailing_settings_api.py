"""Тесты mailing_settings_api: порог «плохого» рейтинга и шаблоны рассылки."""
import json
import tempfile
import unittest
from pathlib import Path

from mailing_settings_api import save, status


class Settings(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.gettempdir()) / f'mailing-settings-{id(self)}.json'

    def tearDown(self):
        self.path.unlink(missing_ok=True)

    def test_defaults_when_no_file(self):
        s = status(self.path)
        self.assertEqual(s['rating_bad_below'], 3.5)
        self.assertGreaterEqual(len(s['templates']), 3)
        self.assertEqual(s['templates'][0]['condition'], 'universal')

    def test_save_threshold_number_and_string(self):
        s = save(self.path, rating_bad_below=4.0)
        self.assertEqual(s['rating_bad_below'], 4.0)
        s = save(self.path, rating_bad_below='3,8')
        self.assertEqual(s['rating_bad_below'], 3.8)

    def test_threshold_clamped(self):
        s = save(self.path, rating_bad_below=99)
        self.assertEqual(s['rating_bad_below'], 4.9)
        s = save(self.path, rating_bad_below=-5)
        self.assertEqual(s['rating_bad_below'], 1.0)

    def test_bad_threshold_rejected(self):
        with self.assertRaises(ValueError):
            save(self.path, rating_bad_below='abc')

    def test_save_templates_norm_and_kept(self):
        s = save(self.path, templates=[
            {'id': 't1', 'title': 'Нет сайта', 'condition': 'no_site', 'text': 'У [название] нет сайта'},
            {'title': '', 'text': '   '},  # пустой текст отбрасывается
            {'title': 'Универсал', 'condition': 'чушь', 'text': 'Привет [название]'},  # условие чинится
        ])
        self.assertEqual(len(s['templates']), 2)
        self.assertEqual(s['templates'][0]['condition'], 'no_site')
        self.assertEqual(s['templates'][1]['condition'], 'universal')
        self.assertTrue(s['templates'][1]['id'].startswith('tpl-'))

    def test_save_keeps_other_field(self):
        save(self.path, rating_bad_below=3.9)
        raw = json.loads(self.path.read_text(encoding='utf-8'))
        self.assertIn('templates', raw)
        s2 = save(self.path, rating_bad_below=4.1)
        self.assertEqual(s2['rating_bad_below'], 4.1)


if __name__ == '__main__':
    unittest.main()
