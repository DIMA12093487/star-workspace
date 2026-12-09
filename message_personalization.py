# -*- coding: utf-8 -*-
"""ИИ-персонализация первых сообщений рассылки (черновики).

Факты о компании берутся из уже собранных данных карточки; сайт проверяется
на «поводы» (нет https, конструктор, нет мобильной версии, устаревший год,
соцсеть вместо сайта) — поводы попадают в промпт, чтобы владелец видел,
что сообщение написано именно про его место.

Панель сама ничего не отправляет: модуль возвращает ЧЕРНОВИК, отправка —
за человеком (предпросмотр в рассылке).
"""
from __future__ import annotations

import json
import re
import urllib.request
from urllib.parse import urlparse

# --- поводы сайта ------------------------------------------------------------

CONSTRUCTOR_HOSTS = (
    "ucoz.net", "narod.ru", "wixsite.com", "wix.com", "tilda.cc",
    "sites.google.com", "jimdosite.com", "weebly.com", "jimdofree.com",
    "beget.tech", "business.site", "webnode.com", "myspreadshop",
)
SOCIAL_HOSTS = (
    "instagram.com", "facebook.com", "vk.com", "t.me", "telegram.me",
    "wa.me", "api.whatsapp.com", "tiktok.com", "ok.ru",
)
STALE_YEAR_MAX = 2023  # всё, что <= этого года, считаем устаревшим
STALE_YEAR_RE = re.compile(r"(?:©|\(c\)|Copyright)[^\d<]{0,40}(20\d{2})", re.I)
VIEWPORT_RE = re.compile(r"<meta[^>]+name=[\"']viewport[\"']", re.I)


def collect_site_reasons(url, html):
    """Поводы сайта по URL и HTML-странице. Без html — только URL-поводы."""
    reasons = []
    url = (url or "").strip()
    if not url:
        return ["сайта нет"]
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        host = ""
    if url.startswith("http://"):
        reasons.append("нет https")
    if any(host == h or host.endswith("." + h) or host.endswith(h) for h in CONSTRUCTOR_HOSTS):
        reasons.append("сделан на конструкторе")
    if any(host == h or host.endswith("." + h) for h in SOCIAL_HOSTS):
        reasons.append("вместо сайта соцсеть")
    if html:
        if not VIEWPORT_RE.search(html):
            reasons.append("нет мобильной версии")
        m = STALE_YEAR_RE.search(html)
        if m and int(m.group(1)) <= STALE_YEAR_MAX:
            reasons.append("устаревший год в подвале")
    return reasons


# --- факты -------------------------------------------------------------------

def collect_facts(company, site_report=None):
    """facts — плоский словарь с уже готовыми строками для промпта."""
    name = (company.get("name") or "заведение").strip()
    category = (company.get("category") or "").strip()
    city = (company.get("city") or "").strip()
    site = (company.get("site") or "").strip() or None
    report = site_report or {}
    url = report.get("url") or site
    html = report.get("html") or ""
    reasons = collect_site_reasons(url, html) if url else ["сайта нет"]
    socials = company.get("socials") or {}
    messengers = [k for k in ("telegram", "vk", "whatsapp") if socials.get(k)]
    rating = company.get("rating")
    reviews = company.get("reviews_count")
    return {
        "name": name,
        "category": category,
        "city": city,
        "site_present": bool(url),
        "site_url": url or "",
        "site_reasons": reasons,
        "messengers": messengers,
        "rating": rating,
        "reviews_count": reviews,
        "hours": (company.get("hours") or "").strip(),
    }


# --- промпт ------------------------------------------------------------------

TONES = {
    "normal": "нейтрально и по делу",
    "short": "максимально коротко, строго одно предложение",
    "warm": "тепло и по-человечески, без пафоса и канцелярита",
}


def build_prompt(facts, campaign, tone=None):
    tone = tone or campaign.get("tone") or "normal"
    tone_text = TONES.get(tone, TONES["normal"])
    service = (campaign.get("service_text") or "").strip()
    lines = [
        f"Заведение: {facts['name']}.",
    ]
    if facts["category"]:
        lines.append(f"Категория: {facts['category']}.")
    if facts["city"]:
        lines.append(f"Город: {facts['city']}.")
    if facts["rating"] is not None and facts["reviews_count"] is not None:
        lines.append(f"Рейтинг {facts['rating']} при {facts['reviews_count']} отзывах.")
    if facts["hours"]:
        lines.append(f"Часы работы: {facts['hours']}.")
    if facts["site_present"]:
        lines.append(f"Сайт: {facts['site_url']}.")
        if facts["site_reasons"]:
            lines.append("Что заметно на сайте: " + "; ".join(facts["site_reasons"]) + ".")
            lines.append("Мягко упомяни один самый веский из этих поводов — владелец должен понять, что сайт смотрели именно его.")
        else:
            lines.append("Сайт в порядке — НЕ criticizing сайт и не говори, что его нет.")
    else:
        lines.append("Сайта нет. Можно аккуратно сказать, что сайта нет, и чем это мешает клиентам.")
    if service:
        lines.append(f"Услуга отправителя (своими словами): {service}.")
    lines += [
        "Напиши зачин первого сообщения: 1–2 предложения, до 220 символов, на русском.",
        f"Тон: {tone_text}.",
        "Без приветствия («здравствуйте» и т.п.), без подписи, без вопроса в конце.",
        "Правила: не придумывай фактов, которых нет выше; не преувеличивай.",
        "Верни только текст зачина, без кавычек и пояснений.",
    ]
    return "\n".join(lines)


# --- провайдеры --------------------------------------------------------------

class MockProvider:
    """Детерминированный черновик для тестов и офлайн-проверок."""
    name = "mock"

    def draft(self, prompt):
        m = re.search(r"Заведение: ([^\n]+)", prompt)
        r = re.search(r"Что заметно на сайте: ([^\n]+)", prompt)
        place = m.group(1).strip() if m else "заведение"
        noticed = r.group(1).strip().rstrip(".") if r else ""
        text = f"Посмотрели {place} — {noticed}." if noticed else f"Смотрели {place}."
        return text[:220]


class FailingProvider:
    name = "failing"

    def draft(self, prompt):
        raise RuntimeError("provider down")


class _ModelRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ZaiProvider:
    """Черновик через OpenAI-совместимый API (Z.AI / GLM). Ключ задаётся в панели."""
    name = "zai"

    def __init__(self, api_key, base_url, model, timeout=20, owner_context=""):
        if not api_key:
            raise ValueError("нужен api_key")
        self.api_key = api_key
        self.base_url = (base_url or "").rstrip("/")
        self.model = model
        self.timeout = timeout
        self.owner_context = owner_context

    def _payload(self, prompt, system=""):
        body = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.7,
            "max_tokens": 500,
        }
        system = "\n".join(part for part in (system, self.owner_context) if part)
        if system:
            body["messages"].insert(0, {"role":"system","content":system})
        host = self.base_url.lower()
        if 'z.ai' in host or 'bigmodel' in host:
            # GLM-модели с «размышлениями»: без этого поле content часто приходит пустым.
            body["thinking"] = {"type": "disabled"}
        return body

    def draft(self, prompt, *, system=""):
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=json.dumps(self._payload(prompt, system)).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + self.api_key,
            },
            method="POST",
        )
        with urllib.request.build_opener(_ModelRedirects()).open(req, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        message = ((data.get("choices") or [{}])[0]).get("message") or {}
        text = (message.get("content") or "").strip()
        if not text:
            text = (message.get("reasoning_content") or "").strip()
        return text


# --- черновик ----------------------------------------------------------------

def fallback_message(facts, campaign):
    """Шаблонный зачин без ИИ: только проверенные факты."""
    bits = []
    place = facts["category"] or "место"
    where = f" в {facts['city']}" if facts["city"] else ""
    if not facts["site_present"]:
        bits.append(f"Заметили, что у вашего {place}{where} сайта нет")
        if facts["messengers"]:
            bits.append(" — а клиенты сейчас ищут вас в мессенджерах")
        bits.append(". Показали, как это может выглядеть.")
        return "".join(bits)
    if facts["site_reasons"]:
        bits.append(f"Зашли на сайт {facts['name']} ({place}{where}): {facts['site_reasons'][0]}.")
        bits.append(" Собрали, как это может выглядеть современнее.")
        return "".join(bits)
    bits.append(f"Смотрели ваш {place}{where}")
    if facts["rating"] and facts["reviews_count"]:
        bits.append(f" — {facts['rating']} при {facts['reviews_count']} отзывах, впечатляет.")
    else:
        bits.append(" — приятное место.")
    return "".join(bits)


def draft_message(company, campaign, provider=None, tone=None, site_report=None):
    """Черновик зачина. При сбое провайдера — fallback, без исключений наружу."""
    facts = collect_facts(company, site_report=site_report)
    result = {
        "text": "", "facts": facts, "reasons": facts["site_reasons"],
        "provider": None, "fallback": True, "provider_error": False,
    }
    if provider is not None:
        try:
            text = provider.draft(build_prompt(facts, campaign, tone=tone))
            if text and len(text.strip()) >= 10:
                result.update(text=text.strip()[:400], provider=getattr(provider, "name", "ai"), fallback=False)
                return result
        except Exception:
            result["provider_error"] = True
    result["text"] = fallback_message(facts, campaign)
    return result
