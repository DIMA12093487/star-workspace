# Тесты настроек ключа ИИ: GET/POST /api/mailings/ai-settings. Ключ не должен
# возвращаться целиком и не должен попадать в исключения/логи.
import json
import tempfile
import unittest
from pathlib import Path

from ai_settings_api import handle, load_settings, status


class AiSettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "ai-settings.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_requires_right_path_and_method(self):
        status_code, _ = handle("GET", "/api/mailings/other", None, settings_path=self.path)
        self.assertEqual(status_code, 405)
        status_code, _ = handle("DELETE", "/api/mailings/ai-settings", None, settings_path=self.path)
        self.assertEqual(status_code, 405)

    def test_empty_status_when_no_file(self):
        status_code, data = handle("GET", "/api/mailings/ai-settings", None, settings_path=self.path)
        self.assertEqual(status_code, 200)
        self.assertFalse(data["configured"])
        self.assertEqual(data["model"], "glm-5.4")
        self.assertEqual(data["key_hint"], "")

    def test_save_and_status_masks_key(self):
        secret = "sk-test-0123456789abcdef"
        status_code, data = handle("POST", "/api/mailings/ai-settings",
                                   {"api_key": secret, "model": "glm-5.4"},
                                   settings_path=self.path)
        self.assertEqual(status_code, 200)
        self.assertTrue(data["configured"])
        self.assertEqual(data["model"], "glm-5.4")
        self.assertTrue(data["key_hint"].endswith("cdef"))
        self.assertNotIn(secret, json.dumps(data))
        # файл записан атомарно и читается
        stored = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(stored["api_key"], secret)

    def test_rejects_short_key(self):
        status_code, data = handle("POST", "/api/mailings/ai-settings",
                                   {"api_key": "abc"}, settings_path=self.path)
        self.assertEqual(status_code, 400)
        self.assertFalse(self.path.exists())

    def test_post_requires_json(self):
        status_code, _ = handle("POST", "/api/mailings/ai-settings", None, settings_path=self.path)
        self.assertEqual(status_code, 400)

    def test_clear_removes_key(self):
        handle("POST", "/api/mailings/ai-settings", {"api_key": "sk-test-0123456789abcdef"}, settings_path=self.path)
        status_code, data = handle("POST", "/api/mailings/ai-settings", {"api_key": ""}, settings_path=self.path)
        self.assertEqual(status_code, 200)
        self.assertFalse(data["configured"])
        self.assertFalse(self.path.exists())

    def test_corrupt_file_treated_as_empty(self):
        self.path.write_text("не-json", encoding="utf-8")
        data = status(self.path)
        self.assertFalse(data["configured"])
        self.assertEqual(load_settings(self.path), {})


if __name__ == "__main__":
    unittest.main()


class AiTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / 'ai-settings.json'

    def test_empty_answer_reported(self):
        class Empty:
            model = 'free-model'
            def draft(self, prompt): return '  '
        status, data = handle('POST', '/api/mailings/ai-test', {}, settings_path=self.path, provider_factory=Empty)
        self.assertEqual(status, 200)
        self.assertFalse(data['ok'])
        self.assertIn('пустым текстом', data['error'])

    def test_answer_ok(self):
        class Good:
            model = 'glm-5.3-flash'
            def draft(self, prompt): return 'Привет, я модель glm-5.3-flash, готова писать тексты!'
        status, data = handle('POST', '/api/mailings/ai-test', {}, settings_path=self.path, provider_factory=Good)
        self.assertEqual(status, 200)
        self.assertTrue(data['ok'])
        self.assertIn('Привет, я модель', data['text'])

    def test_no_key(self):
        status, data = handle('POST', '/api/mailings/ai-test', {}, settings_path=self.path, provider_factory=lambda: None)
        self.assertEqual(status, 200)
        self.assertFalse(data['ok'])
        self.assertIn('Ключ не настроен', data['error'])


if __name__ == '__main__':
    unittest.main()
