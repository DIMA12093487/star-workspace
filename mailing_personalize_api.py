# -*- coding: utf-8 -*-
"""POST /api/mailings/personalize — ИИ-черновики первых сообщений по выбранным точкам.

Вход:  {selection:[{job_id,key}], service_text:'', tone:'normal'}
       selection — те же сохранённые ссылки, что и у preview/campaigns.
Выход: {provider, ai_count, fallback_count, drafts:{<key>:{name, text, provider, fallback, reasons}}}

Факты (название, категория, город, сайт) сервер берёт из сохранённого результата
поиска по (job_id, key) — только принятые точки. Сайт проверяется на «поводы»
(нет https, конструктор, соцсеть вместо сайта). Черновик — не отправка: панель
ничего не шлёт, текст копирует человек.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from message_personalization import ZaiProvider, draft_message


def _text(value, size, name):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{name}: нужна строка")
    return value.strip()[:size]


def _call(callback, *args):
    return callback(*args) if callback else None


def provider_from_settings(settings_path, env=None):
    """Провайдер из .runtime/ai-settings.json, иначе env, иначе None (fallback)."""
    env = env if env is not None else os.environ
    data = {}
    try:
        data = json.loads(Path(settings_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    key = (data.get("api_key") or env.get("RZP_AI_KEY") or "").strip()
    if not key:
        return None
    base = (data.get("base_url") or env.get("RZP_AI_URL") or
            "https://api.z.ai/api/coding/paas/v4").strip()
    model = (data.get("model") or env.get("RZP_AI_MODEL") or "glm-5.4").strip()
    try:
        from ai_settings_api import owner_profile, PROFILE_FIELDS
        profile = owner_profile(Path(settings_path))
        selected = {PROFILE_FIELDS[k]:v for k,v in profile.items() if v}
        context = ('Профиль владельца, для персонализации ответа: ' +
                   json.dumps(selected, ensure_ascii=False)) if selected else ''
        return ZaiProvider(api_key=key, base_url=base, model=model, owner_context=context)
    except ValueError:
        return None


def personalize_selection(selection, resolver, service_text="", tone="normal", provider=None):
    """Черновики по выбранным сохранённым точкам (job_id + key). Без провайдера — fallback."""
    if not isinstance(selection, list) or not 1 <= len(selection) <= 500:
        raise ValueError("Выбери от 1 до 500 компаний")
    if resolver is not None and not callable(resolver):
        raise ValueError("resolver должен быть вызываемым")
    service_text = _text(service_text, 500, "service_text")
    tone = _text(tone, 20, "tone") or "normal"
    jobs = {}
    drafts = {}
    used = []
    for ref in selection:
        if not isinstance(ref, dict) or set(ref) != {"job_id", "key"}:
            raise ValueError("Нужны точные ссылки job_id + key")
        job_id = _text(ref["job_id"], 128, "job id")
        key = _text(ref["key"], 500, "point key")
        if not re.fullmatch(r"[\w-]{1,128}", job_id):
            raise ValueError("Invalid job id")
        if job_id not in jobs:
            job = _call(resolver, job_id)
            if not isinstance(job, dict) or job.get("id") != job_id or not job.get("created_at"):
                raise ValueError("Сохранённый поиск не найден")
            saved = job.get("results")
            if not isinstance(saved, list) or any(not isinstance(r, dict) or not isinstance(r.get("key"), str) or not r["key"] for r in saved):
                raise ValueError("В поиске нет сохранённых точек")
            index = {r["key"]: r for r in saved}
            if len(index) != len(saved):
                raise ValueError("Дубликаты ключей в поиске")
            jobs[job_id] = index
        index = jobs[job_id]
        if key not in index or ("accepted" in index[key] and index[key]["accepted"] is not True):
            raise ValueError("Точка не принята или не найдена: " + key)
        facts_row = index[key]
        company = {
            "name": (facts_row.get("name") or "заведение"),
            "category": (facts_row.get("category") or ""),
            "city": (facts_row.get("city") or ""),
            "site": (facts_row.get("site") or None),
            "rating": facts_row.get("rating"),
            "reviews_count": facts_row.get("reviews", facts_row.get("reviews_count")),
        }
        result = draft_message(company, {"service_text": service_text, "tone": tone}, provider=provider)
        drafts[key] = {"name": company["name"], "text": result["text"], "provider": result["provider"],
                       "fallback": result["fallback"], "reasons": result["reasons"]}
        used.append(result["provider"] or "fallback")
    ai = sum(1 for p in used if p not in (None, "fallback"))
    return {"provider": (provider.name if provider else "fallback"), "ai_count": ai,
            "fallback_count": len(used) - ai, "drafts": drafts}


def handle(command, path, payload, resolver=None, settings_path=None, provider=None):
    if command != "POST" or not path.endswith("/api/mailings/personalize"):
        return 405, {"error": "Метод не разрешён"}
    if not isinstance(payload, dict):
        return 400, {"error": "Нужен JSON"}
    if provider is None and settings_path:
        provider = provider_from_settings(settings_path)
    try:
        result = personalize_selection(payload.get("selection"), resolver,
                                       payload.get("service_text") or "",
                                       payload.get("tone") or "normal", provider=provider)
    except ValueError as error:
        return 400, {"error": str(error)}
    if provider is None:
        result["notice"] = "Ключ ИИ не настроен: черновики шаблонные. Ключ кладётся в .runtime/ai-settings.json"
    return 200, result
