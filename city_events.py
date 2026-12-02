#!/usr/bin/env python3
"""Daily Astana events guide for the Telegram bot.

Builds a structured all-day Astana guide with:
- Open-Meteo weather forecast (morning, day, evening, night);
- Theatre performances from Teatr.kz and Astana.kz (with dates, venues, direct links);
- Cinema listings from Kinoafisha and Astana.kz (with genres, years, ratings, showtimes);
- IT & conference events from Astana Hub's public timeline JSON API;
- Exhibitions, concerts, and city events from Astana.kz and Sxodim.com.

Only uses facts extracted directly from public sources and never invents descriptions.
"""
from __future__ import annotations

import html
import json
import logging
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Almaty")
LOG = logging.getLogger("city_events")
UA = "Mozilla/5.0 (compatible; AstanaEventsGuide/4.0; +https://github.com/sayupov/astana-evening-events)"

THEATRE_URL = "https://teatr.kz/ru/astana"
CINEMA_URL = "https://kz.kinoafisha.info/astana/movies/"
ASTANA_HUB_ASTANA_API = "https://astanahub.com/api/event/timeline/?period=upcoming&page_size=30&city=Astana"
ASTANA_HUB_ALL_API = "https://astanahub.com/api/event/timeline/?period=upcoming&page_size=30"
CITY_EVENTS_URL = "https://astana.kz/ru/events/"
SXODIM_URL = "https://sxodim.com/astana/afisha"

WEATHER_CODES = {
    0: "ясно", 1: "преимущественно ясно", 2: "переменная облачность",
    3: "пасмурно", 45: "туман", 48: "изморозь", 51: "морось",
    53: "морось", 55: "сильная морось", 61: "дождь", 63: "дождь",
    65: "сильный дождь", 71: "снег", 73: "снег", 75: "сильный снег",
    80: "ливень", 81: "ливень", 82: "сильный ливень", 95: "гроза",
}

RU_MONTHS = {
    "января": 1, "февраля": 2, "марта": 3, "апреля": 4,
    "мая": 5, "июня": 6, "июля": 7, "августа": 8,
    "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
}

OTHER_KZ_REGIONS = re.compile(
    r"\b(шымкент|алматы|область абай|мангистауск|атырау|актау|актобе|семей|тараз|усть-каменогорск|"
    r"өскемен|оскемен|павлодар|караганд|костанай|кызылорд|петропавловск|туркестан|уральск|орал|"
    r"кокшетау|талдыкорган|жезказган)\b",
    re.I,
)


def fetch(url: str, *, timeout: int = 20, attempts: int = 3, accept: str | None = None) -> str:
    """Fetch a public URL over HTTPS with basic retry for transient errors."""
    headers = {"User-Agent": UA, "Accept-Language": "ru-KZ,ru;q=0.9,en;q=0.7"}
    if accept:
        headers["Accept"] = accept
    last_exc: Exception = RuntimeError("fetch failed")
    for attempt in range(attempts):
        try:
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=timeout) as response:
                charset = response.headers.get_content_charset() or "utf-8"
                return response.read(2_500_000).decode(charset, errors="replace")
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code not in (408, 429, 500, 502, 503, 504) or attempt == attempts - 1:
                raise
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_exc = exc
            if attempt == attempts - 1:
                raise
        time.sleep(2 * (attempt + 1))
    raise last_exc


def plain(value: str) -> str:
    value = re.sub(r"<[^>]+>", " ", value or "")
    return re.sub(r"\s+", " ", html.unescape(value)).strip()


def cut(value: str, limit: int = 160) -> str:
    value = plain(value)
    return value if len(value) <= limit else value[: limit - 1].rstrip(" ,;:-") + "…"


def format_day_label(target_day: date, today: date) -> str:
    if target_day == today:
        return "сегодня"
    if target_day == today + timedelta(days=1):
        return "завтра"
    return target_day.strftime("%d.%m")


def _norm_title_key(title: str) -> str:
    # Strip trailing parenthetical venue tags like "Турандот (Astana Opera)" to collapse duplicates.
    cleaned = re.sub(r"\s*\([^)]{2,50}\)\s*$", "", title).strip()
    return re.sub(r"[\W_]+", "", cleaned.casefold())


def theatre_items(page: str, now: datetime | None = None) -> list[dict]:
    """Parse structured day-grouped show cards from teatr.kz/ru/astana."""
    now = now or datetime.now(TZ)
    today = now.date()
    day_headers = list(re.finditer(r'<h2[^>]+id="day-(\d{4}-\d{2}-\d{2})"[^>]*>', page))
    if not day_headers:
        return []

    result, seen = [], set()
    for idx, header in enumerate(day_headers):
        try:
            event_day = date.fromisoformat(header.group(1))
        except ValueError:
            continue
        if event_day < today:
            continue
        start_pos = header.end()
        end_pos = day_headers[idx + 1].start() if idx + 1 < len(day_headers) else len(page)
        chunk = page[start_pos:end_pos]

        for article_m in re.finditer(r"<article\b[^>]*>(.*?)</article>", chunk, re.S):
            art = article_m.group(1)
            time_m = re.search(r"<time[^>]*>\s*(\d{1,2}:\d{2})\s*</time>", art)
            link_m = re.search(r"<h3[^>]*>.*?<a[^>]+href=\"([^\"]+)\"[^>]*>(.*?)</a>", art, re.S)
            if not time_m or not link_m:
                continue
            hh, mm = map(int, time_m.group(1).split(":"))
            event_dt = datetime(event_day.year, event_day.month, event_day.day, hh, mm, tzinfo=TZ)
            if event_day == today and event_dt <= now:
                continue

            href = urllib.parse.urljoin("https://teatr.kz", html.unescape(link_m.group(1)))
            title = plain(link_m.group(2))
            if not title:
                continue

            age_m = re.search(r"<h3[^>]*>.*?<span[^>]*>\s*(\d{1,2}\+)\s*</span>", art, re.S)
            age = age_m.group(1) if age_m else ""

            p_m = re.search(r"<p[^>]*>(.*?)</p>", art, re.S)
            meta_parts = [part.strip() for part in plain(p_m.group(1)).split("·") if part.strip()] if p_m else []
            place = meta_parts[0] if meta_parts else "театр Астаны"
            extra = [part for part in meta_parts[1:] if part]
            if age:
                extra.append(age)

            dedup_key = (_norm_title_key(title), event_day.isoformat(), time_m.group(1), place.casefold())
            if dedup_key in seen:
                continue
            seen.add(dedup_key)

            result.append({
                "title": title,
                "when": f"{format_day_label(event_day, today)}, {time_m.group(1)}",
                "place": place,
                "about": " · ".join(extra) if extra else "Спектакль (подробности на странице афиши).",
                "url": href,
                "sort_dt": event_dt,
            })

    result.sort(key=lambda item: item["sort_dt"])
    return result


def cinema_items(page: str) -> list[dict]:
    """Parse movie cards (title, genre, year/country, rating, direct Astana URL) from Kinoafisha."""
    body = page.split("</head>", 1)[-1]
    blocks = re.split(r'(?=<div[^>]+class="[^"]*movieList_item\b)', body)
    result, seen = [], set()
    for block_html in blocks[1:]:
        title_m = re.search(
            r'<a[^>]+class="[^"]*movieItem_title[^"]*"[^>]+href="https?://[^/]+/movies/(\d+)/?"[^>]*>(.*?)</a>',
            block_html,
            re.S,
        )
        if not title_m:
            continue
        movie_id, raw_title = title_m.group(1), title_m.group(2)
        title = plain(raw_title)
        key = title.casefold()
        if not title or key in seen:
            continue
        seen.add(key)

        genres_m = re.search(r'<span[^>]+class="[^"]*movieItem_genres[^"]*"[^>]*>(.*?)</span>', block_html, re.S)
        year_m = re.search(r'<span[^>]+class="[^"]*movieItem_year[^"]*"[^>]*>(.*?)</span>', block_html, re.S)
        mark_m = re.search(r'<span[^>]+class="[^"]*mark_num[^"]*"[^>]*>(.*?)</span>', block_html, re.S)

        genres = plain(genres_m.group(1)) if genres_m else ""
        year_country = plain(year_m.group(1)) if year_m else ""
        rating = plain(mark_m.group(1)) if mark_m else ""
        try:
            rating_val = float(rating.replace(",", "."))
        except ValueError:
            rating_val = 0.0

        meta = [part for part in (genres, year_country) if part]
        if rating_val > 0:
            meta.append(f"рейтинг {rating_val:.1f}")

        result.append({
            "title": title,
            "when": "в прокате",
            "place": "кинотеатры Астаны",
            "about": " · ".join(meta) if meta else "Фильм в прокате (сеансы по ссылке).",
            "url": f"https://kz.kinoafisha.info/astana/movies/{movie_id}/",
            "rating": rating_val,
        })

    # Prefer movies with an actual rating first while preserving listing order within ties.
    result.sort(key=lambda item: (item["rating"] > 0, item["rating"]), reverse=True)
    return result


def parse_astanakz_events(page: str, now: datetime | None = None) -> dict[str, list[dict]]:
    """Parse structured event cards from astana.kz/ru/events/ grouped by section."""
    now = now or datetime.now(TZ)
    today = now.date()
    grouped: dict[str, list[dict]] = {"ТЕАТР": [], "КИНО": [], "ВЫСТАВКИ И ДРУГИЕ СОБЫТИЯ": []}
    seen: set[str] = set()

    for m in re.finditer(r'<a[^>]+href="(/ru/events/[0-9a-f-]{36})"[^>]*>(.*?)</a>', page, re.S):
        href, inner = m.group(1), m.group(2)
        h3_m = re.search(r"<h3[^>]*>(.*?)</h3>", inner, re.S)
        if not h3_m:
            continue
        title = plain(h3_m.group(1))
        if not title or href in seen:
            continue
        seen.add(href)

        h5_m = re.search(r"<h5[^>]*>(.*?)</h5>", inner, re.S)
        p_m = re.search(r"<p[^>]*>(.*?)</p>", inner, re.S)
        category = plain(h5_m.group(1)) if h5_m else ""
        meta = plain(p_m.group(1)) if p_m else ""

        when_raw, place = meta, "Астана"
        if "•" in meta:
            when_raw, place = [part.strip() for part in meta.split("•", 1)]
        elif "·" in meta:
            when_raw, place = [part.strip() for part in meta.split("·", 1)]

        event_dt = _parse_ru_date_time(when_raw, today)
        if event_dt is not None:
            if event_dt.date() < today:
                continue
            if event_dt.date() == today and event_dt <= now:
                continue
            when_label = f"{format_day_label(event_dt.date(), today)}, {event_dt:%H:%M}"
        else:
            when_label = when_raw or "дату уточните по ссылке"

        url = f"https://astana.kz{href}"
        cat_low = category.casefold()
        if "театр" in cat_low:
            section = "ТЕАТР"
            about = "Спектакль из городской афиши Astana.kz."
        elif "кино" in cat_low:
            section = "КИНО"
            about = "Киносеанс из афиши Astana.kz."
        else:
            section = "ВЫСТАВКИ И ДРУГИЕ СОБЫТИЯ"
            about = f"Категория: {category}." if category else "Городское событие из афиши Astana.kz."

        # Prioritize exhibitions, concerts, and standup over generic kids/tour promos.
        priority = 0
        if any(k in cat_low for k in ("музе", "выстав", "концерт", "юмор", "фестив")):
            priority = 2
        elif category and "детям" not in cat_low:
            priority = 1

        grouped[section].append({
            "title": title,
            "when": when_label,
            "place": place or "Астана",
            "about": about,
            "url": url,
            "sort_dt": event_dt or datetime(today.year + 1, 1, 1, tzinfo=TZ),
            "priority": priority,
        })

    for section, rows in grouped.items():
        if section == "ВЫСТАВКИ И ДРУГИЕ СОБЫТИЯ":
            rows.sort(key=lambda item: (item["sort_dt"].date(), -item["priority"], item["sort_dt"]))
        else:
            rows.sort(key=lambda item: item["sort_dt"])
    return grouped


def _parse_ru_date_time(value: str, today: date) -> datetime | None:
    m = re.search(r"(\d{1,2})\s+([а-яё]+)(?:\s+(\d{1,2}):(\d{2}))?", value.casefold())
    if not m:
        return None
    day = int(m.group(1))
    month = RU_MONTHS.get(m.group(2))
    if not month:
        return None
    hour = int(m.group(3)) if m.group(3) else 19
    minute = int(m.group(4)) if m.group(4) else 0
    year = today.year
    # Handle December -> January rollover cleanly.
    if month < today.month and (today.month - month) >= 6:
        year += 1
    try:
        return datetime(year, month, day, hour, minute, tzinfo=TZ)
    except ValueError:
        return None


def sxodim_items(page: str) -> list[dict]:
    """Parse city event cards from sxodim.com/astana/afisha as a reliable complement."""
    blocks = re.split(r'(?=<div\s+class="impression-card(?:\s|"))', page)
    result, seen = [], set()
    skip_categories = {"театр", "кино"}
    for card in blocks[1:]:
        cat_m = re.search(r'data-category="([^"]*)"', card)
        title_m = re.search(r'data-title="([^"]*)"', card)
        link_m = re.search(r'href="(https://sxodim\.com/astana/event/[^"]+)"', card)
        info_m = re.search(r'class="impression-card-info"[^>]*>(.*?)</div>', card, re.S)
        if not title_m or not link_m:
            continue
        category = plain(cat_m.group(1)) if cat_m else ""
        if category.casefold() in skip_categories:
            continue
        title = plain(title_m.group(1))
        key = _norm_title_key(title)
        if not title or key in seen:
            continue
        seen.add(key)

        info = plain(info_m.group(1)) if info_m else ""
        result.append({
            "title": title,
            "when": "ближайшие даты",
            "place": cut(info, 90) or "Астана",
            "about": f"Категория: {category}. Подробности и билеты на Sxodim." if category else "Событие в Астане (Sxodim).",
            "url": html.unescape(link_m.group(1)),
        })
    return result


def _localize(value) -> str:
    if isinstance(value, dict):
        return str(value.get("ru") or value.get("en") or value.get("kk") or "")
    return str(value or "")


def astanahub_events(payload: str, now: datetime | None = None, *, astana_only: bool = True) -> list[dict]:
    """Parse upcoming IT/conference events from Astana Hub's public timeline JSON API."""
    now = now or datetime.now(TZ)
    today = now.date()
    data = json.loads(payload)
    result, seen = [], set()

    for ev in data.get("results", []):
        title = plain(_localize(ev.get("title")))
        if not title:
            continue
        slug = str(ev.get("slug") or "")
        url = str(ev.get("absolute_url") or (f"https://astanahub.com/ru/event/{slug}/" if slug else ""))
        if not url:
            continue

        start_dt = _parse_iso_dt(ev.get("datetime_start"))
        end_dt = _parse_iso_dt(ev.get("datetime_end"))
        if end_dt and end_dt < now:
            continue
        if not end_dt and start_dt and start_dt < now - timedelta(hours=3):
            continue

        city = str(ev.get("city") or "")
        event_format = str(ev.get("event_format") or "").casefold()
        is_online = event_format == "online"
        if astana_only and city and city.casefold() != "astana" and not is_online:
            continue

        dedup_key = _norm_title_key(title)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)

        if start_dt and start_dt >= now - timedelta(hours=2):
            day_label = format_day_label(start_dt.date(), today)
            when = day_label if (start_dt.hour == 0 and start_dt.minute == 0) else f"{day_label}, {start_dt:%H:%M}"
            sort_key_dt = start_dt
            is_ongoing = False
        elif end_dt:
            when = f"идёт до {end_dt:%d.%m}"
            sort_key_dt = end_dt
            is_ongoing = True
        else:
            when = "дату уточните по ссылке"
            sort_key_dt = now + timedelta(days=30)
            is_ongoing = True

        address = plain(str(ev.get("address") or ev.get("event_location") or ""))
        if is_online:
            place = "Онлайн · Astana Hub"
        elif address:
            place = cut(address, 90)
        elif city:
            place = f"{city} · Astana Hub"
        else:
            place = "Astana Hub"

        desc = cut(_localize(ev.get("content")), 150) or "IT-событие Astana Hub. Программа и регистрация по ссылке."

        # Prefer offline/hybrid Astana events and real upcoming events over regional online cohorts.
        mentions_other_region = bool(OTHER_KZ_REGIONS.search(title))
        is_astana_in_person = (city.casefold() == "astana" and not is_online)
        rank = (
            0 if is_astana_in_person and not is_ongoing else
            1 if not mentions_other_region and not is_ongoing else
            2 if is_astana_in_person else
            3 if not mentions_other_region else
            4
        )

        result.append({
            "title": title,
            "when": when,
            "place": place,
            "about": desc,
            "url": url,
            "rank": rank,
            "sort_dt": sort_key_dt,
        })

    result.sort(key=lambda item: (item["rank"], item["sort_dt"]))
    return result


def _parse_iso_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.astimezone(TZ) if dt.tzinfo else dt.replace(tzinfo=TZ)
    except ValueError:
        return None


def merge_unique(primary: list[dict], secondary: list[dict]) -> list[dict]:
    merged, seen = [], set()
    for item in (*primary, *secondary):
        key = _norm_title_key(item["title"])
        if key in seen:
            continue
        seen.add(key)
        merged.append(item)
    return merged


RU_WEEKDAYS = ("пн", "вт", "ср", "чт", "пт", "сб", "вс")
SECTION_ICONS = {
    "ТЕАТР": "🎭",
    "КИНО": "🎬",
    "КОНФЕРЕНЦИИ И IT": "💻",
    "ВЫСТАВКИ И ДРУГИЕ СОБЫТИЯ": "🎨",
}


def esc(value: str) -> str:
    return html.escape(str(value or ""), quote=True)


def strip_html(text: str) -> str:
    text = re.sub(r'<a\s+href="([^"]+)">(?:<b>)?([^<]+)(?:</b>)?</a>', r"\2 (\1)", text)
    text = re.sub(r"</?(?:b|i|u|s|code|pre|blockquote(?:\s+expandable)?)>", "", text)
    return html.unescape(text)


def aqi_label(aqi: float) -> str:
    if aqi <= 20:
        return "отличное"
    if aqi <= 40:
        return "хорошее"
    if aqi <= 60:
        return "умеренное"
    if aqi <= 80:
        return "повышенное"
    return "плохое"


def air_quality_summary() -> tuple[str | None, float]:
    """Fetch Astana European AQI & PM2.5 from Open-Meteo Air Quality API."""
    url = (
        "https://air-quality-api.open-meteo.com/v1/air-quality?latitude=51.1694&longitude=71.4491"
        "&hourly=european_aqi,pm2_5&timezone=Asia%2FAlmaty&forecast_days=1"
    )
    try:
        data = json.loads(fetch(url, accept="application/json", attempts=2, timeout=12))
        hourly = data.get("hourly") or {}
        aqis = [x for x in (hourly.get("european_aqi") or []) if isinstance(x, (int, float))]
        pms = [x for x in (hourly.get("pm2_5") or []) if isinstance(x, (int, float))]
        if not aqis:
            return None, 0.0
        peak_aqi = max(aqis)
        peak_pm = max(pms) if pms else 0.0
        pm_part = f", PM2.5 до {peak_pm:.0f} мкг/м³" if pms else ""
        return f"Воздух: AQI {round(peak_aqi)} ({aqi_label(peak_aqi)}){pm_part}.", float(peak_aqi)
    except (KeyError, TypeError, ValueError, urllib.error.URLError, TimeoutError, OSError) as exc:
        LOG.warning("Open-Meteo Air Quality недоступен: %s", exc)
        return None, 0.0


def weather_tip(evening_feels: int, max_wind: int, max_rain: int) -> str:
    """Return a concise, deterministic practical tip based on real forecast numbers."""
    if evening_feels <= -15:
        return "Морозный вечер — комфортнее выбирать площадки в помещении и одеться потеплее."
    if max_rain >= 55:
        return "Высокий шанс осадков — захватите зонт или планируйте досуг в помещении."
    if evening_feels <= 0 and max_wind >= 22:
        return "Прохладно и ветрено — пригодится тёплая непродуваемая одежда."
    if evening_feels <= 2:
        return "Вечером прохладно — одевайтесь теплее."
    if evening_feels >= 14 and max_wind < 22 and max_rain < 30:
        return "Комфортная погода — отлично подойдёт и вечерняя прогулка."
    return "Обычная погода для Астаны — ориентируйтесь на ветер перед выходом."


def weather_day(aqi_result: tuple[str | None, float] | None = None) -> list[str]:
    try:
        url = (
            "https://api.open-meteo.com/v1/forecast?latitude=51.1694&longitude=71.4491"
            "&daily=temperature_2m_max,temperature_2m_min,wind_gusts_10m_max,sunrise,sunset"
            "&hourly=temperature_2m,apparent_temperature,precipitation_probability,"
            "wind_speed_10m,weather_code&timezone=Asia%2FAlmaty&forecast_days=1"
        )
        data = json.loads(fetch(url, accept="application/json"))
        hourly, daily = data["hourly"], data["daily"]

        low, high = round(daily["temperature_2m_min"][0]), round(daily["temperature_2m_max"][0])
        gusts = round((daily.get("wind_gusts_10m_max") or [0])[0] or 0)
        sunrise = daily["sunrise"][0][-5:]
        sunset = daily["sunset"][0][-5:]

        slot_lines: list[str] = []
        min_feels: int | None = None
        evening_feels: int | None = None
        max_wind, max_rain = 0, 0
        for label, hour in (("Утро", "09:00"), ("День", "13:00"), ("Вечер", "18:00"), ("Ночь", "21:00")):
            index = next((i for i, value in enumerate(hourly["time"]) if value.endswith(hour)), None)
            if index is None:
                continue
            temp = round(hourly["temperature_2m"][index])
            feels = round(hourly["apparent_temperature"][index])
            min_feels = feels if min_feels is None else min(min_feels, feels)
            if hour == "18:00":
                evening_feels = feels
            wind = round(hourly["wind_speed_10m"][index])
            rain = int(hourly["precipitation_probability"][index] or 0)
            max_wind = max(max_wind, wind)
            max_rain = max(max_rain, rain)
            condition = WEATHER_CODES.get(hourly["weather_code"][index], "условия уточняются")
            slot_lines.append(
                f"{label} {hour}: {temp:+d} °C (ощущ. {feels:+d} °C), {condition}, ветер {wind} км/ч, осадки {rain}%"
            )

        aqi_line, peak_aqi = aqi_result if aqi_result is not None else air_quality_summary()
        gust_part = f" · порывы до {gusts} км/ч" if gusts >= 25 else ""
        lines = [
            "<b>🌤 ПОГОДА И ВОЗДУХ</b>",
            f"За день: <b>{low:+d}…{high:+d} °C</b>{gust_part} · 🌅 {sunrise} / 🌇 {sunset}",
        ]
        if aqi_line:
            lines.append(esc(aqi_line))

        advisories: list[str] = []
        if min_feels is not None and min_feels <= -20:
            advisories.append(f"мороз (ощущается до {min_feels:+d} °C)")
        if gusts >= 45:
            advisories.append(f"сильный ветер (порывы до {gusts} км/ч)")
        if peak_aqi >= 65:
            advisories.append("повышенное загрязнение воздуха")
        if advisories:
            lines.append(f"⚠️ <i>Обратите внимание: {esc(', '.join(advisories))}.</i>")
        elif evening_feels is not None:
            lines.append(f"💡 <i>{esc(weather_tip(evening_feels, max_wind, max_rain))}</i>")

        if slot_lines:
            lines.append("<blockquote expandable>" + "\n".join(esc(s) for s in slot_lines) + "</blockquote>")
        return lines
    except (KeyError, TypeError, ValueError, urllib.error.URLError, TimeoutError, OSError) as exc:
        LOG.warning("Погода Open-Meteo недоступна: %s", exc)
        return ["<b>🌤 ПОГОДА И ВОЗДУХ</b>", "Прогноз сейчас недоступен. Проверьте погоду перед выходом."]


def section_limit(title: str, now: datetime) -> int:
    """Weekend mode (Fri/Sat) shows a wider lineup; weekdays keep cinema compact."""
    weekday = now.weekday()
    if weekday in (4, 5):
        return 3 if title == "КИНО" else 4
    if title == "КИНО":
        return 3 if weekday == 3 else 2
    return 3


def block(title: str, items: list[dict], maximum: int = 3) -> list[str]:
    icon = SECTION_ICONS.get(title, "📌")
    lines = [f"<b>{icon} {esc(title)}</b>"]
    if not items:
        return lines + ["<i>Пока нет карточек с подтверждёнными данными.</i>", ""]
    for item in items[:maximum]:
        details = " · ".join(part for part in (item["when"], item["place"]) if part)
        url = esc(item["url"])
        card_lines = [
            f'• <a href="{url}"><b>{esc(item["title"])}</b></a>',
            f"  <i>{esc(details)}</i>",
        ]
        about = (item.get("about") or "").strip()
        if about:
            if len(about) > 90:
                card_lines.append(f"<blockquote expandable>{esc(about)}</blockquote>")
            else:
                card_lines.append(f"  {esc(about)}")
        lines.append("\n".join(card_lines))
    lines.append("")
    return lines


def split_message(text: str, limit: int = 3800) -> list[str]:
    """Split Telegram HTML strictly on block/line boundaries without breaking open tags."""
    if len(text) <= limit:
        return [text]

    blocks = text.split("\n\n")
    parts: list[str] = []
    current = ""

    def flush() -> None:
        nonlocal current
        if current:
            parts.append(current)
            current = ""

    for chunk in blocks:
        candidate = f"{current}\n\n{chunk}" if current else chunk
        if len(candidate) <= limit:
            current = candidate
            continue
        flush()
        if len(chunk) <= limit:
            current = chunk
            continue
        plain_chunk = strip_html(chunk)
        while plain_chunk:
            if len(plain_chunk) <= limit:
                parts.append(plain_chunk)
                break
            cut_at = plain_chunk.rfind("\n", 0, limit)
            cut_at = limit if cut_at < limit // 3 else cut_at
            parts.append(plain_chunk[:cut_at].rstrip())
            plain_chunk = plain_chunk[cut_at:].lstrip("\n")

    flush()
    return parts


def send_telegram(text: str, *, parse_mode: str = "HTML") -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    chat = os.getenv("TELEGRAM_CHAT_ID", "")
    if not chat or not re.fullmatch(r"\d+:[A-Za-z0-9_-]+", token):
        raise RuntimeError("TELEGRAM_BOT_TOKEN или TELEGRAM_CHAT_ID не заданы")
    parts = split_message(text)
    for idx, part in enumerate(parts, 1):
        payload = {"chat_id": chat, "text": part, "disable_web_page_preview": "true"}
        if parse_mode:
            payload["parse_mode"] = parse_mode
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data=urllib.parse.urlencode(payload).encode(),
            headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": UA},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=35) as response:
                if not json.loads(response.read()).get("ok"):
                    raise RuntimeError(f"Telegram отклонил часть {idx}")
        except urllib.error.HTTPError as exc:
            if exc.code == 400 and parse_mode:
                LOG.warning("Telegram отклонил HTML в части %d — отправляю plain text", idx)
                plain_req = urllib.request.Request(
                    f"https://api.telegram.org/bot{token}/sendMessage",
                    data=urllib.parse.urlencode(
                        {"chat_id": chat, "text": strip_html(part), "disable_web_page_preview": "true"}
                    ).encode(),
                    headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": UA},
                    method="POST",
                )
                with urllib.request.urlopen(plain_req, timeout=35) as response:
                    if not json.loads(response.read()).get("ok"):
                        raise RuntimeError(f"Telegram отклонил часть {idx}")
            else:
                raise
    LOG.info("Отправлено в Telegram: %d символов (%d сообщ.)", len(text), len(parts))


def _safe_fetch_astana(now: datetime) -> tuple[dict[str, list[dict]], str | None]:
    empty: dict[str, list[dict]] = {"ТЕАТР": [], "КИНО": [], "ВЫСТАВКИ И ДРУГИЕ СОБЫТИЯ": []}
    try:
        grouped = parse_astanakz_events(fetch(CITY_EVENTS_URL), now)
        LOG.info(
            "Astana.kz: театр=%d, кино=%d, события=%d",
            len(grouped["ТЕАТР"]), len(grouped["КИНО"]), len(grouped["ВЫСТАВКИ И ДРУГИЕ СОБЫТИЯ"]),
        )
        return grouped, None
    except (urllib.error.URLError, TimeoutError, UnicodeError, ValueError, OSError) as exc:
        LOG.warning("Astana.kz ошибка: %s", exc)
        return empty, f"Astana.kz: {type(exc).__name__}"


def _safe_fetch_teatr(now: datetime) -> tuple[list[dict], str | None]:
    try:
        items = theatre_items(fetch(THEATRE_URL), now)
        LOG.info("Teatr.kz: %d карточек", len(items))
        return items, None
    except (urllib.error.URLError, TimeoutError, UnicodeError, ValueError, OSError) as exc:
        LOG.warning("Teatr.kz ошибка: %s", exc)
        return [], f"Teatr.kz: {type(exc).__name__}"


def _safe_fetch_cinema() -> tuple[list[dict], str | None]:
    try:
        items = cinema_items(fetch(CINEMA_URL))
        LOG.info("Kinoafisha: %d фильмов", len(items))
        return items, None
    except (urllib.error.URLError, TimeoutError, UnicodeError, ValueError, OSError) as exc:
        LOG.warning("Kinoafisha ошибка: %s", exc)
        return [], f"Kinoafisha: {type(exc).__name__}"


def _safe_fetch_hub(now: datetime) -> tuple[list[dict], str | None]:
    try:
        items = astanahub_events(fetch(ASTANA_HUB_ASTANA_API, accept="application/json"), now, astana_only=True)
        if len(items) < 3:
            extra = astanahub_events(fetch(ASTANA_HUB_ALL_API, accept="application/json"), now, astana_only=False)
            items = merge_unique(items, extra)
        LOG.info("Astana Hub API: %d событий", len(items))
        return items, None
    except (urllib.error.URLError, TimeoutError, UnicodeError, ValueError, OSError) as exc:
        LOG.warning("Astana Hub API ошибка: %s", exc)
        return [], f"Astana Hub: {type(exc).__name__}"


def _safe_fetch_sxodim() -> tuple[list[dict], str | None]:
    try:
        items = sxodim_items(fetch(SXODIM_URL))
        LOG.info("Sxodim.com: %d событий", len(items))
        return items, None
    except (urllib.error.URLError, TimeoutError, UnicodeError, ValueError, OSError) as exc:
        LOG.warning("Sxodim ошибка: %s", exc)
        return [], f"Sxodim: {type(exc).__name__}"


def build_message(now: datetime | None = None) -> str:
    now = now or datetime.now(TZ)

    with ThreadPoolExecutor(max_workers=7) as pool:
        f_aqi = pool.submit(air_quality_summary)
        f_astana = pool.submit(_safe_fetch_astana, now)
        f_teatr = pool.submit(_safe_fetch_teatr, now)
        f_cinema = pool.submit(_safe_fetch_cinema)
        f_hub = pool.submit(_safe_fetch_hub, now)
        f_sxodim = pool.submit(_safe_fetch_sxodim)
        f_weather = pool.submit(lambda: weather_day(f_aqi.result()))

        weather_lines = f_weather.result()
        astana_grouped, err_astana = f_astana.result()
        teatr_list, err_teatr = f_teatr.result()
        cinema_list, err_cinema = f_cinema.result()
        hub_list, err_hub = f_hub.result()
        sxodim_list, err_sxodim = f_sxodim.result()

    errors = [e for e in (err_astana, err_teatr, err_cinema, err_hub, err_sxodim) if e]

    theatre_all = merge_unique(astana_grouped["ТЕАТР"], teatr_list)
    theatre_all.sort(key=lambda item: item.get("sort_dt", now + timedelta(days=30)))

    cinema_all = merge_unique(cinema_list, astana_grouped["КИНО"])
    other_all = merge_unique(astana_grouped["ВЫСТАВКИ И ДРУГИЕ СОБЫТИЯ"], sxodim_list)

    sections = {
        "ТЕАТР": theatre_all,
        "КИНО": cinema_all,
        "КОНФЕРЕНЦИИ И IT": hub_list,
        "ВЫСТАВКИ И ДРУГИЕ СОБЫТИЯ": other_all,
    }
    LOG.info(
        "Итого по блокам: театр=%d, кино=%d, IT=%d, выставки/другое=%d",
        len(sections["ТЕАТР"]), len(sections["КИНО"]),
        len(sections["КОНФЕРЕНЦИИ И IT"]), len(sections["ВЫСТАВКИ И ДРУГИЕ СОБЫТИЯ"]),
    )

    is_weekend = now.weekday() in (4, 5)
    header = "🏙 <b>АФИША АСТАНЫ · ГИД НА ВЫХОДНЫЕ</b>" if is_weekend else "🏙 <b>АФИША АСТАНЫ</b>"
    day_str = f"{now.strftime('%d.%m.%Y')} ({RU_WEEKDAYS[now.weekday()]})"
    lines = [header, f"<i>📅 {day_str}</i>", ""]
    lines += weather_lines + [""]
    for title in ("ТЕАТР", "КИНО", "КОНФЕРЕНЦИИ И IT", "ВЫСТАВКИ И ДРУГИЕ СОБЫТИЯ"):
        lines += block(title, sections[title], maximum=section_limit(title, now))
    lines.append("<i>Время, площадку и наличие билетов уточняйте по ссылке перед выходом.</i>")
    if errors:
        lines.append("<i>Временно недоступны источники: " + esc(", ".join(errors)) + ".</i>")
    return "\n".join(lines).strip()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        message = build_message()
        if os.getenv("DRY_RUN") == "1":
            print(message)
        else:
            send_telegram(message)
    except Exception as exc:  # noqa: BLE001
        LOG.error("СБОЙ: %s", exc)
        sys.exit(1)
