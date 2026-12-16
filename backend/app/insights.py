"""Слой выводов «Что это значит»: детерминированные правила + опциональный ИИ
(YandexGPT / GigaChat), кэш в таблице ai_insights и автоматический откат на правила.

Важно: цифры всегда считает код (аналитика), ИИ только переформулирует факты.
Если ключ не задан или провайдер недоступен — возвращаются выводы на правилах.
"""
from __future__ import annotations

import json
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

from app.analytics import analytics_dynamics, analytics_summary
from app.config import Settings
from app.db import Database

logger = logging.getLogger(__name__)

INSIGHT_KINDS = ("positive", "warning", "info", "opportunity")

SYSTEM_PROMPT = (
    "Ты — аналитик закупочных цен для кондитеров, поваров и небольших кухонь в России. "
    "По фактам из JSON сформулируй 3–5 коротких выводов на русском языке: что это значит для себестоимости "
    "и на что обратить внимание. Не придумывай числа — используй только факты из JSON. "
    "Пиши простым языком, без воды, каждое пояснение 1–2 предложения. "
    'Ответ — строго JSON без пояснений: {"insights": [{"kind": "positive|warning|info|opportunity", "title": "...", "text": "..."}]}.'
)


def _fmt(value: Any, digits: int = 2) -> str:
    try:
        return f"{float(value):,.{digits}f}".replace(",", " ").replace(".", ",")
    except (TypeError, ValueError):
        return str(value)


def _fmt_date(iso: str) -> str:
    parts = str(iso or "").split("-")
    return f"{parts[2]}.{parts[1]}.{parts[0]}" if len(parts) == 3 else str(iso)


# --------------------------------------------------------------------------- #
# Детерминированные правила (бесплатно, без ИИ)
# --------------------------------------------------------------------------- #


def build_rules_insights(summary: dict, dynamics: dict | None = None) -> list[dict]:
    insights: list[dict] = []

    def add(kind: str, title: str, text: str) -> None:
        insights.append({"kind": kind, "title": title, "text": text})

    region = summary.get("region")
    coverage = summary.get("coverage", {})
    items_total = int(coverage.get("items_total", 0))
    with_region = int(coverage.get("items_with_region_data", 0))

    if region:
        if with_region == 0:
            add(
                "info",
                "Регион пока без подтверждённых цен",
                f"По региону «{region['name']}» ещё нет одобренных наблюдений — в каталоге используются "
                "федеральные ориентировочные цены. Внесите цены с полок или импортируйте прайс, "
                "чтобы аналитика стала региональной.",
            )
        else:
            share = with_region / items_total * 100.0 if items_total else 0.0
            add(
                "info",
                "Покрытие данными по региону",
                f"В регионе «{region['name']}» подтверждены цены на {with_region} из {items_total} товаров "
                f"каталога ({_fmt(share, 1)}%). Чем больше данных, тем точнее сравнения.",
            )
    else:
        add(
            "info",
            "Выбран федеральный ориентир",
            "Показаны средние цены по России. Выберите регион и город в шапке сайта, чтобы увидеть "
            "локальные цены, отклонения от ориентира и динамику.",
        )

    categories = summary.get("categories", [])
    changed = [c for c in categories if c.get("avg_change_vs_base_percent") is not None]
    if changed:
        most_up = max(changed, key=lambda c: c["avg_change_vs_base_percent"])
        most_down = min(changed, key=lambda c: c["avg_change_vs_base_percent"])
        if most_up["avg_change_vs_base_percent"] > 0.5:
            add(
                "warning",
                "Что дороже федерального ориентира",
                f"Категория «{most_up['name']}» в среднем дороже базовых цен на "
                f"{_fmt(most_up['avg_change_vs_base_percent'], 1)}% (по товарам с региональными ценами).",
            )
        if most_down["avg_change_vs_base_percent"] < -0.5 and most_down["id"] != most_up["id"]:
            add(
                "positive",
                "Что дешевле федерального ориентира",
                f"Категория «{most_down['name']}» в среднем дешевле базовых цен на "
                f"{_fmt(abs(most_down['avg_change_vs_base_percent']), 1)}%.",
            )

    top_changes = summary.get("top_changes") or []
    if top_changes:
        ups = [c for c in top_changes if c["change_percent"] > 0][:2]
        downs = [c for c in top_changes if c["change_percent"] < 0][:2]
        if ups:
            text = "; ".join(
                f"{c['name']}: {_fmt(c['base_price'])} → {_fmt(c['price'])} ₽ "
                f"(+{_fmt(c['change_percent'], 1)}%)"
                for c in ups
            )
            add("warning", "Подорожало относительно ориентира", text + ".")
        if downs:
            text = "; ".join(
                f"{c['name']}: {_fmt(c['base_price'])} → {_fmt(c['price'])} ₽ "
                f"({_fmt(c['change_percent'], 1)}%)"
                for c in downs
            )
            add("positive", "Подешевело относительно ориентира", text + ".")

    spreads = summary.get("top_spread_groups") or []
    if spreads:
        group = spreads[0]
        add(
            "info",
            "Самый большой разброс цен между марками",
            f"Группа «{group['group_name']}»: разница между самой выгодной и самой дорогой маркой — "
            f"{_fmt(group['spread_percent'], 1)}% (от {_fmt(group['min_per_base'])} до "
            f"{_fmt(group['max_per_base'])} ₽/{group['per_base_label']}). Выгоднее: «{group['cheapest_brand']}», "
            f"дороже: «{group['priciest_brand']}».",
        )
        savings = float(group["max_per_base"]) - float(group["min_per_base"])
        if savings > 0:
            add(
                "opportunity",
                "На чём можно сэкономить",
                f"В группе «{group['group_name']}» замена самой дорогой марки на самую выгодную экономит "
                f"{_fmt(savings)} ₽ на каждом {group['per_base_label']} — это "
                f"{_fmt(group['spread_percent'], 1)}% разницы. Для кондитера это прямой резерв себестоимости.",
            )

    if dynamics and dynamics.get("dates"):
        dates = dynamics["dates"]
        series = dynamics.get("series") or []
        if len(dates) >= 2 and series:
            first, last = series[0], series[-1]
            diff = float(last["index"]) - float(first["index"])
            period = f"{_fmt_date(dates[0])} — {_fmt_date(dates[-1])}"
            if abs(diff) < 0.05:
                add("info", "Динамика цен за период", f"С {period} индекс цен не изменился (100).")
            elif diff > 0:
                add(
                    "warning",
                    "Цены растут",
                    f"С {period} индекс цен вырос на {_fmt(diff, 2)}% (до {_fmt(last['index'], 2)}).",
                )
            else:
                add(
                    "positive",
                    "Цены снижаются",
                    f"С {period} индекс цен снизился на {_fmt(abs(diff), 2)}% (до {_fmt(last['index'], 2)}).",
                )
            changes = dynamics.get("changes") or []
            if changes:
                change = changes[0]
                direction = "подорожал" if change["change_percent"] > 0 else "подешевел"
                sign = "+" if change["change_percent"] > 0 else ""
                add(
                    "info",
                    "Главное изменение периода",
                    f"Сильнее всего {direction} «{change['name']}»: {_fmt(change['first_price'])} → "
                    f"{_fmt(change['last_price'])} ₽ ({sign}{_fmt(change['change_percent'], 1)}%).",
                )
        elif len(dates) == 1:
            add(
                "info",
                "История цен только начинается",
                f"Первый снимок цен сделан на {_fmt_date(dates[0])}. Следующие появятся автоматически "
                "раз в день — тогда здесь появится динамика.",
            )

    return insights[:8]


# --------------------------------------------------------------------------- #
# ИИ-провайдеры
# --------------------------------------------------------------------------- #


def _facts_for_prompt(summary: dict, dynamics: dict | None, rules: list[dict]) -> dict:
    return {
        "region": summary.get("region"),
        "coverage": summary.get("coverage"),
        "categories": [
            {
                "name": c["name"],
                "items": c["items"],
                "groups_count": c.get("groups_count"),
                "avg_change_vs_base_percent": c.get("avg_change_vs_base_percent"),
                "avg_spread_percent": c.get("avg_spread_percent"),
            }
            for c in summary.get("categories", [])
        ],
        "top_spread_groups": summary.get("top_spread_groups", [])[:5],
        "top_changes": summary.get("top_changes", [])[:5],
        "dynamics": {
            "dates": (dynamics or {}).get("dates", []),
            "series": (dynamics or {}).get("series", [])[-7:],
            "changes": (dynamics or {}).get("changes", [])[:5],
            "items_tracked": (dynamics or {}).get("items_tracked", 0),
        },
        "rule_based_insights": rules,
    }


def parse_ai_insights(text: str) -> list[dict]:
    """Достаёт JSON с выводами из ответа модели, чистит и валидирует."""
    cleaned = (text or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("В ответе ИИ не найден JSON")
    data = json.loads(cleaned[start : end + 1])
    raw = data.get("insights") if isinstance(data, dict) else data
    if not isinstance(raw, list) or not raw:
        raise ValueError("ИИ вернул пустой список выводов")
    result: list[dict] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()[:120]
        text_value = str(item.get("text") or "").strip()[:600]
        kind = str(item.get("kind") or "info").strip().lower()
        if kind not in INSIGHT_KINDS:
            kind = "info"
        if title and text_value:
            result.append({"kind": kind, "title": title, "text": text_value})
        if len(result) >= 6:
            break
    if not result:
        raise ValueError("ИИ не вернул корректных выводов")
    return result


def call_yandex(settings: Settings, facts: dict) -> list[dict]:
    if not settings.yandex_api_key or not settings.yandex_folder_id:
        raise RuntimeError("Не заданы YANDEX_API_KEY / YANDEX_FOLDER_ID")
    url = "https://llm.api.cloud.yandex.net/foundationModels/v1/completion"
    model_uri = f"gpt://{settings.yandex_folder_id}/{settings.yandex_model}"
    payload = {
        "modelUri": model_uri,
        "completionOptions": {"stream": False, "temperature": 0.2, "maxTokens": 1200},
        "messages": [
            {"role": "system", "text": SYSTEM_PROMPT},
            {"role": "user", "text": "Факты (JSON):\n" + json.dumps(facts, ensure_ascii=False)},
        ],
    }
    with httpx.Client(timeout=settings.ai_timeout_seconds) as client:
        response = client.post(
            url,
            headers={
                "Authorization": f"Api-Key {settings.yandex_api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
        response.raise_for_status()
        data = response.json()
    text = data["result"]["alternatives"][0]["message"]["text"]
    return parse_ai_insights(text)


def call_gigachat(settings: Settings, facts: dict) -> list[dict]:
    if not settings.gigachat_auth_key:
        raise RuntimeError("Не задана GIGACHAT_AUTHORIZATION_KEY")
    # GigaChat использует сертификаты российского УЦ (Минцифры): подставляем
    # сборный CA-bundle (certifi + Russian Trusted Root/Sub CA), если он есть.
    verify: bool | str = settings.gigachat_verify_tls
    if verify and settings.gigachat_ca_bundle:
        bundle = Path(settings.gigachat_ca_bundle)
        if bundle.is_file():
            verify = str(bundle)
    with httpx.Client(timeout=settings.ai_timeout_seconds, verify=verify) as client:
        token_response = client.post(
            "https://ngw.devices.sberbank.ru:9443/api/v2/oauth",
            headers={
                "Authorization": f"Basic {settings.gigachat_auth_key}",
                "RqUID": str(uuid.uuid4()),
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
            },
            data={"scope": settings.gigachat_scope},
        )
        token_response.raise_for_status()
        access_token = token_response.json()["access_token"]
        payload = {
            "model": settings.gigachat_model,
            "temperature": 0.2,
            "max_tokens": 1200,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": "Факты (JSON):\n" + json.dumps(facts, ensure_ascii=False)},
            ],
        }
        chat_response = client.post(
            "https://gigachat.devices.sberbank.ru/api/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
        chat_response.raise_for_status()
        content = chat_response.json()["choices"][0]["message"]["content"]
    return parse_ai_insights(content)


def call_mock(settings: Settings, facts: dict) -> list[dict]:
    region = (facts.get("region") or {}).get("name")
    return [
        {
            "kind": "info",
            "title": "Демо-режим ИИ",
            "text": f"Это тестовый ответ ИИ-провайдера (mock) для региона: {region or 'Россия'}. "
            "В продакшене здесь будет текст от YandexGPT или GigaChat.",
        },
        {
            "kind": "opportunity",
            "title": "Что проверить",
            "text": "Сравните самые дорогие и самые выгодные марки в топе разброса цен — разница в цене "
            "за кг/л может достигать десятков процентов.",
        },
    ]


def ai_provider_configured(settings: Settings) -> bool:
    provider = (settings.ai_provider or "none").lower()
    if provider == "yandex":
        return bool(settings.yandex_api_key and settings.yandex_folder_id)
    if provider == "gigachat":
        return bool(settings.gigachat_auth_key)
    if provider == "mock":
        return True
    return False


def generate_with_provider(settings: Settings, facts: dict) -> tuple[str, list[dict]]:
    """Возвращает (название источника, список выводов). Бросает исключение при ошибке."""
    provider = (settings.ai_provider or "none").lower()
    if provider == "yandex":
        return "yandexgpt", call_yandex(settings, facts)
    if provider == "gigachat":
        return "gigachat", call_gigachat(settings, facts)
    if provider == "mock":
        return "mock", call_mock(settings, facts)
    raise RuntimeError(f"Неизвестный или не настроенный AI_PROVIDER={settings.ai_provider!r}")


# --------------------------------------------------------------------------- #
# Кэш и оркестрация
# --------------------------------------------------------------------------- #


def get_insights(
    db: Database,
    settings: Settings,
    region_id: int | None = None,
    *,
    refresh: bool = False,
) -> dict:
    region = db.get_region(region_id) if region_id is not None else None
    region_key = int(region_id) if region_id is not None else 0
    now = datetime.now(timezone.utc)
    ttl = timedelta(hours=max(1, int(settings.ai_cache_ttl_hours)))

    if not refresh:
        cached = db.get_insight_cache("summary", region_key)
        if cached:
            generated_at = datetime.fromisoformat(cached["generated_at"])
            if generated_at.tzinfo is None:
                generated_at = generated_at.replace(tzinfo=timezone.utc)
            if now - generated_at < ttl:
                payload = json.loads(cached["payload_json"])
                payload["cached"] = True
                return payload

    summary = analytics_summary(db, region_id)
    dynamics = analytics_dynamics(db, region_id, days=90)
    rules = build_rules_insights(summary, dynamics)
    source = "rules"
    result_insights = rules

    if ai_provider_configured(settings):
        try:
            facts = _facts_for_prompt(summary, dynamics, rules)
            source, result_insights = generate_with_provider(settings, facts)
        except Exception as exc:  # сеть, ключ, невалидный JSON — откат на правила
            logger.warning(
                "ИИ-провайдер %s недоступен — используются правила: %s", settings.ai_provider, exc
            )
            source = "rules"
            result_insights = rules

    payload = {
        "region": region,
        "source": source,
        "generated_at": now.isoformat(timespec="seconds"),
        "insights": result_insights,
        "cached": False,
    }
    try:
        db.save_insight_cache(
            "summary", region_key, source, json.dumps(payload, ensure_ascii=False), payload["generated_at"]
        )
    except Exception:  # кэш не должен ломать ответ
        logger.exception("Не удалось сохранить кэш выводов")
    return payload
