# Тесты ИИ-персонализации первых сообщений рассылки (RED→GREEN).
# Модуль черновиков: факты компании → поводы сайта → промпт → провайдер → черновик.
# Панель сама ничего не отправляет — только черновик и предпросмотр.
import re
import unittest

from message_personalization import (
    MockProvider,
    FailingProvider,
    ZaiProvider,
    collect_site_reasons,
    collect_facts,
    build_prompt,
    draft_message,
    fallback_message,
)


def company(**over):
    base = {
        "name": "Coffee Point",
        "category": "кофейня",
        "city": "Ужгород",
        "site": "http://coffee-point.ucoz.net",
        "socials": {"telegram": None, "vk": None, "whatsapp": "+380991112233"},
        "rating": 4.9,
        "reviews_count": 212,
        "hours": "09:00–20:00",
    }
    base.update(over)
    return base


def campaign(**over):
    base = {
        "service_text": "делаю сайты для заведений за 3 дня",
        "tone": "normal",
    }
    base.update(over)
    return base


class SiteReasonsTests(unittest.TestCase):
    def test_no_https(self):
        reasons = collect_site_reasons("http://coffee-point.ucoz.net", "<html></html>")
        self.assertIn("нет https", reasons)

    def test_https_ok_no_reason(self):
        reasons = collect_site_reasons("https://coffee-point.ua", "<html></html>")
        self.assertNotIn("нет https", reasons)

    def test_constructor_detected(self):
        for host in ("coffee-point.ucoz.net", "shop.wixsite.com", "site.tilda.cc"):
            reasons = collect_site_reasons(f"https://{host}", "<html></html>")
            self.assertIn("сделан на конструкторе", reasons, host)

    def test_no_mobile_viewport(self):
        html = "<html><head><title>x</title></head><body></body></html>"
        reasons = collect_site_reasons("https://ok.ua", html)
        self.assertIn("нет мобильной версии", reasons)

    def test_stale_year_in_footer(self):
        html = "<html><meta name=\"viewport\" content=\"width=device-width\"><footer>© 2017 Все права защищены</footer></html>"
        reasons = collect_site_reasons("https://ok.ua", html)
        self.assertIn("устаревший год в подвале", reasons)

    def test_fresh_year_not_flagged(self):
        html = "<html><meta name=\"viewport\" content=\"width=device-width\"><footer>© 2026</footer></html>"
        reasons = collect_site_reasons("https://ok.ua", html)
        self.assertNotIn("устаревший год в подвале", reasons)

    def test_socials_only_site(self):
        reasons = collect_site_reasons("https://instagram.com/coffeepoint", "")
        self.assertIn("вместо сайта соцсеть", reasons)

    def test_clean_site_no_reasons(self):
        html = "<html><head><meta name=\"viewport\" content=\"width=device-width\"></head><body>© 2026</body></html>"
        self.assertEqual(collect_site_reasons("https://ok.ua", html), [])


class FactsTests(unittest.TestCase):
    def test_facts_with_site_and_reasons(self):
        report = {"url": "http://coffee-point.ucoz.net", "html": "<html></html>"}
        facts = collect_facts(company(), site_report=report)
        self.assertTrue(facts["site_present"])
        self.assertIn("нет https", facts["site_reasons"])
        self.assertIn("сделан на конструкторе", facts["site_reasons"])

    def test_facts_without_site(self):
        facts = collect_facts(company(site=None))
        self.assertFalse(facts["site_present"])
        self.assertEqual(facts["site_reasons"], ["сайта нет"])

    def test_socials_only_counts_as_site_present_with_reason(self):
        facts = collect_facts(company(site="https://instagram.com/coffeepoint"))
        self.assertTrue(facts["site_present"])
        self.assertIn("вместо сайта соцсеть", facts["site_reasons"])


class PromptTests(unittest.TestCase):
    def test_with_site_prompt_does_not_claim_no_site(self):
        facts = collect_facts(company(), site_report={"url": "https://ok.ua", "html": "<html><meta name='viewport'></html>"})
        prompt = build_prompt(facts, campaign())
        self.assertNotIn("нет сайта", prompt)

    def test_no_site_prompt_mentions_absence(self):
        facts = collect_facts(company(site=None))
        prompt = build_prompt(facts, campaign())
        self.assertIn("сайта нет", prompt)

    def test_reasons_are_in_prompt(self):
        facts = collect_facts(company(), site_report={"url": "http://x.ucoz.net", "html": "<html></html>"})
        prompt = build_prompt(facts, campaign())
        self.assertIn("нет https", prompt)
        self.assertIn("сделан на конструкторе", prompt)

    def test_service_text_in_prompt(self):
        prompt = build_prompt(collect_facts(company()), campaign())
        self.assertIn("делаю сайты для заведений за 3 дня", prompt)

    def test_tone_changes_prompt(self):
        p1 = build_prompt(collect_facts(company()), campaign(tone="normal"))
        p2 = build_prompt(collect_facts(company()), campaign(tone="short"))
        self.assertNotEqual(p1, p2)
        self.assertIn("одно предложение", p2)

    def test_prompt_bans_fabrication_and_signature(self):
        prompt = build_prompt(collect_facts(company()), campaign())
        self.assertIn("не придумывай", prompt)
        self.assertIn("без подписи", prompt)


class DraftTests(unittest.TestCase):
    def test_mock_provider_returns_draft_with_reasons(self):
        facts = collect_facts(company(), site_report={"url": "http://x.ucoz.net", "html": "<html></html>"})
        result = draft_message(company(), campaign(), provider=MockProvider(), site_report={"url": "http://x.ucoz.net", "html": "<html></html>"})
        self.assertTrue(result["text"].strip())
        self.assertFalse(result["fallback"])
        self.assertIn("нет https", result["reasons"])

    def test_fallback_when_no_provider(self):
        result = draft_message(company(), campaign(), provider=None)
        self.assertTrue(result["fallback"])
        self.assertIn("Coffee Point", result["text"])

    def test_fallback_on_provider_failure(self):
        result = draft_message(company(), campaign(), provider=FailingProvider())
        self.assertTrue(result["fallback"])
        self.assertTrue(result["provider_error"])

    def test_fallback_mentions_no_site_only_when_absent(self):
        r_with = fallback_message(collect_facts(company()), campaign())
        self.assertNotIn("нет сайта", r_with)
        r_without = fallback_message(collect_facts(company(site=None)), campaign())
        self.assertIn("сайта нет", r_without)

    def test_draft_is_short(self):
        result = draft_message(company(), campaign(), provider=MockProvider())
        self.assertLessEqual(len(result["text"]), 400)


class ZaiProviderTests(unittest.TestCase):
    def test_requires_key(self):
        with self.assertRaises(ValueError):
            ZaiProvider(api_key="", base_url="https://x", model="m")

    def test_prompt_payload_shape(self):
        p = ZaiProvider(api_key="k", base_url="https://x", model="m")
        payload = p._payload("тест промпт")
        self.assertEqual(payload["model"], "m")
        self.assertEqual(payload["messages"][-1]["role"], "user")
        self.assertEqual(payload["messages"][-1]["content"], "тест промпт")


if __name__ == "__main__":
    unittest.main()
