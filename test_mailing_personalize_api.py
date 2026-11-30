# Тесты API персонализации рассылки: /api/mailings/personalize.
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mailing_personalize_api import handle, personalize_selection, provider_from_settings


def job(job_id="a" * 32, results=None):
    return {"id": job_id, "created_at": "2026-11-30T00:00:00", "results": results}


def accepted(key, **over):
    base = {"key": key, "name": "Coffee Point", "category": "кофейня", "city": "Ужгород",
            "site": "http://x.ucoz.net", "accepted": True}
    base.update(over)
    return base


class PersonalizeTests(unittest.TestCase):
    def call(self, payload, resolver=None, provider=None):
        return handle("POST", "/api/mailings/personalize", payload,
                      resolver=resolver, provider=provider)

    def test_requires_post(self):
        status, _ = handle("GET", "/api/mailings/personalize", None)
        self.assertEqual(status, 405)

    def test_requires_selection(self):
        status, _ = self.call({})
        self.assertEqual(status, 400)
        status, _ = self.call({"selection": []})
        self.assertEqual(status, 400)

    def test_rejects_bad_reference_shape(self):
        status, _ = self.call({"selection": [{"job_id": "a" * 32}]})
        self.assertEqual(status, 400)

    def test_rejects_unknown_job(self):
        status, _ = self.call({"selection": [{"job_id": "b" * 32, "key": "k"}]}, resolver=lambda jid: None)
        self.assertEqual(status, 400)

    def test_rejects_not_accepted_point(self):
        store = {"a" * 32: job(results=[accepted("k", accepted=False)])}
        status, _ = self.call({"selection": [{"job_id": "a" * 32, "key": "k"}]}, resolver=store.get)
        self.assertEqual(status, 400)

    def test_fallback_without_provider(self):
        store = {"a" * 32: job(results=[accepted("k")])}
        status, data = self.call({"selection": [{"job_id": "a" * 32, "key": "k"}],
                                  "service_text": "делаю сайты"}, resolver=store.get)
        self.assertEqual(status, 200)
        self.assertEqual(data["provider"], "fallback")
        self.assertEqual(data["fallback_count"], 1)
        draft = data["drafts"]["k"]
        self.assertTrue(draft["fallback"])
        self.assertIn("нет https", draft["reasons"])
        self.assertIn("notice", data)

    def test_with_mock_provider_marks_ai(self):
        from message_personalization import MockProvider
        store = {"a" * 32: job(results=[accepted("k")])}
        status, data = self.call({"selection": [{"job_id": "a" * 32, "key": "k"}]},
                                 resolver=store.get, provider=MockProvider())
        self.assertEqual(status, 200)
        self.assertEqual(data["ai_count"], 1)
        self.assertEqual(data["drafts"]["k"]["name"], "Coffee Point")

    def test_no_site_item(self):
        store = {"a" * 32: job(results=[accepted("k", site=None)])}
        _, data = self.call({"selection": [{"job_id": "a" * 32, "key": "k"}]}, resolver=store.get)
        self.assertEqual(data["drafts"]["k"]["reasons"], ["сайта нет"])

    def test_oversize_selection_rejected(self):
        selection = [{"job_id": "a" * 32, "key": f"k{i}"} for i in range(501)]
        store = {"a" * 32: job(results=[accepted(f"k{i}") for i in range(501)])}
        with self.assertRaises(ValueError):
            personalize_selection(selection, store.get)

    def test_settings_file_provider(self):
        from message_personalization import ZaiProvider
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ai-settings.json"
            path.write_text(json.dumps({"api_key": "abc", "base_url": "https://z.ai/x", "model": "glm-4.6"}), encoding="utf-8")
            provider = provider_from_settings(path, env={})
            self.assertIsInstance(provider, ZaiProvider)
            self.assertEqual(provider.model, "glm-4.6")

    def test_settings_file_missing_means_none(self):
        self.assertIsNone(provider_from_settings("Z:/no/where.json", env={}))

    def test_env_fallback(self):
        provider = provider_from_settings("Z:/no/where.json", env={"RZP_AI_KEY": "k"})
        self.assertIsNotNone(provider)


if __name__ == "__main__":
    unittest.main()
