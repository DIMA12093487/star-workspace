# -*- coding: utf-8 -*-
"""GET/POST /api/mailings/settings — настройки рассылки (порог «плохого» рейтинга, шаблоны).

GET  → {rating_bad_below, templates}
POST {rating_bad_below?, templates?} → сохранить в .runtime/mailing-settings.json (атомарно).

rating_bad_below: число 1.0–4.9, по умолчанию 3.5 — точки с рейтингом ниже считаются «плохими».
templates: список {id, title, condition, text}; condition ∈ site|no_site|social|universal.
"""
from __future__ import annotations

import json
import uuid

from account_cache import atomic_write
from offer_slots import DEFAULT_THRESHOLD

CONDITIONS = ("site", "no_site", "social", "universal")

DEFAULT_TEMPLATES = [
    {
        "id": "tpl-universal",
        "title": "Универсальный",
        "condition": "universal",
        "text": "Здравствуйте! Проверил [название] в картах: [адрес] — рейтинг [рейтинг] при [отзывы] отзывах, всего [точек] точек. Помогаю бизнесу поднимать рейтинги и заявки. Интересно?",
    },
    {
        "id": "tpl-no-site",
        "title": "Нет сайта",
        "condition": "no_site",
        "text": "Здравствуйте! У [название] нет сайта, клиенты приходят только из карт. Одна просадка рейтинга — и поток обрывается. Помогаю закрывать этот риск.",
    },
    {
        "id": "tpl-bad-points",
        "title": "Есть плохие точки",
        "condition": "universal",
        "text": "Здравствуйте! Посмотрел [название]: [плохие 3] — рейтинг ниже нормы при [отзывы] отзывах. Занимаюсь такими ситуациями: точки возвращаются к 4+. Интересно?",
    },
]


def load_settings(settings_path):
    try:
        data = json.loads(settings_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _norm_templates(templates):
    out = []
    if not isinstance(templates, list):
        return list(DEFAULT_TEMPLATES)
    for item in templates:
        if not isinstance(item, dict):
            continue
        text = (item.get("text") or "").strip()
        if not text:
            continue
        condition = (item.get("condition") or "universal").strip()
        out.append({
            "id": (item.get("id") or f"tpl-{uuid.uuid4().hex[:8]}").strip()[:64],
            "title": (item.get("title") or "Шаблон").strip()[:80],
            "condition": condition if condition in CONDITIONS else "universal",
            "text": text[:4000],
        })
    return out or list(DEFAULT_TEMPLATES)


def status(settings_path):
    data = load_settings(settings_path)
    try:
        threshold = float(data.get("rating_bad_below"))
    except (TypeError, ValueError):
        threshold = DEFAULT_THRESHOLD
    threshold = min(4.9, max(1.0, threshold))
    return {
        "rating_bad_below": threshold,
        "templates": _norm_templates(data.get("templates")),
    }


def save(settings_path, rating_bad_below=None, templates=None):
    data = load_settings(settings_path)
    if rating_bad_below is not None:
        raw = str(rating_bad_below).replace(',', '.').strip()
        try:
            data["rating_bad_below"] = float(raw)
        except (TypeError, ValueError):
            raise ValueError("Порог должен быть числом (например 3.5)")
    if templates is not None:
        data["templates"] = templates
    payload = {
        "rating_bad_below": data.get("rating_bad_below", DEFAULT_THRESHOLD),
        "templates": data.get("templates", DEFAULT_TEMPLATES),
    }
    atomic_write(settings_path, json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    return status(settings_path)


def handle(command, path, payload, settings_path):
    if not path.endswith("/api/mailings/settings"):
        return 405, {"error": "Метод не разрешён"}
    if command == "GET":
        return 200, status(settings_path)
    if command == "POST":
        if not isinstance(payload, dict):
            return 400, {"error": "Нужен JSON"}
        try:
            return 200, save(settings_path,
                             payload.get("rating_bad_below"),
                             payload.get("templates"))
        except ValueError as error:
            return 400, {"error": str(error)}
    return 405, {"error": "Метод не разрешён"}
