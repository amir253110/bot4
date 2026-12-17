"""🕌 Bot 4 — Namoz vaqtlari (Aladhan API, kalit shart emas)."""

from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timedelta, timezone
from html import escape
from zoneinfo import ZoneInfo

import aiohttp
from aiogram import F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from common import (
    main_entry, register_basics, reply_menu, safe_edit, setup_logging, with_loading,
)

log = setup_logging("namoz")
router = Router()

BTN_TIMES = "🕌 Namoz vaqtlari"
BTN_CITY = "📍 Shahar tanlash"
MENU = reply_menu([[BTN_TIMES, BTN_CITY]])

CITIES = [
    ("Toshkent", "Tashkent"), ("Samarqand", "Samarkand"), ("Buxoro", "Bukhara"),
    ("Namangan", "Namangan"), ("Andijon", "Andijan"), ("Farg'ona", "Fergana"),
    ("Nukus", "Nukus"), ("Xiva", "Khiva"), ("Qarshi", "Karshi"),
    ("Termiz", "Termez"), ("Urganch", "Urgench"), ("Jizzax", "Jizzakh"),
    ("Navoiy", "Navoi"), ("Guliston", "Gulistan"),
]
EN = dict(CITIES)
PRAYERS = [
    ("Bomdod", "Fajr", "🌅"), ("Quyosh", "Sunrise", "🌄"), ("Peshin", "Dhuhr", "☀️"),
    ("Asr", "Asr", "🌇"), ("Shom", "Maghrib", "🌆"), ("Xufton", "Isha", "🌙"),
]
USERS_FILE = os.getenv("NAMOZ_USERS") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "namoz_users.json")
HEADERS = {"User-Agent": "SuperBots/1.0 (Telegram prayer times bot)"}


class CityState(StatesGroup):
    wait = State()


register_basics(
    router,
    title="🕌 <b>Namoz vaqtlari boti</b>",
    body=(
        "Shahringiz bo'yicha bugungi namoz vaqtlari:\n\n🌅 Bomdod  ☀️ Peshin  🌇 Asr\n🌆 Shom  🌙 Xufton\n\n"
        "Keyingi namozgacha qancha vaqt qolganini ham ko'rsataman.\n"
        "<i>Hisoblash: Hanafiy mazhabi (Asr), Karachi usuli.</i>"
    ),
    help_text="📚 «🕌 Namoz vaqtlari» — bugungi jadval. «📍 Shahar tanlash» — shaharni o'zgartirish.",
    kb=MENU,
)


# ───────────── foydalanuvchi shaharlari ─────────────

def _load_users() -> dict[str, str]:
    try:
        with open(USERS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return {str(k): str(v) for k, v in data.items()}
    except (OSError, ValueError):
        return {}


USER_CITY: dict[str, str] = _load_users()


def set_city(uid: int, city: str) -> None:
    USER_CITY[str(uid)] = city
    try:
        with open(USERS_FILE, "w", encoding="utf-8") as f:
            json.dump(USER_CITY, f, ensure_ascii=False)
    except OSError:
        log.warning("Shaharni saqlab bo'lmadi")


# ───────────── API va hisob-kitoblar ─────────────

async def fetch_times(city: str) -> dict | None:
    timeout = aiohttp.ClientTimeout(total=15)
    if city in EN:
        url = "https://api.aladhan.com/v1/timingsByCity"
        params = {"city": EN[city], "country": "Uzbekistan", "method": 1, "school": 1}
    else:
        url = "https://api.aladhan.com/v1/timingsByAddress"
        params = {"address": city, "method": 1, "school": 1}
    async with aiohttp.ClientSession(timeout=timeout, headers=HEADERS) as session:
        async with session.get(url, params=params) as r:
            if r.status in (400, 404):
                return None
            r.raise_for_status()
            js = await r.json(content_type=None)
    if js.get("code") != 200 or "data" not in js:
        return None
    return js["data"]


def clean_time(s: str) -> str:
    return str(s).strip()[:5]


def next_prayer(timings: dict, tzname: str, now: datetime | None = None) -> tuple[str, timedelta]:
    try:
        tz = ZoneInfo(tzname)
    except Exception:
        tz = timezone.utc
    now = now or datetime.now(tz)
    cands = []
    for name, key, _ in PRAYERS:
        if key == "Sunrise":
            continue
        hh, mm = (int(x) for x in clean_time(timings[key]).split(":"))
        cands.append((name, now.replace(hour=hh, minute=mm, second=0, microsecond=0)))
    for name, dt in cands:
        if dt > now:
            return name, dt - now
    name, dt = cands[0]
    return name, dt + timedelta(days=1) - now


def fmt_delta(delta: timedelta) -> str:
    minutes = max(0, int(delta.total_seconds() // 60))
    h, mi = divmod(minutes, 60)
    return f"{h} soat {mi} daqiqa" if h else f"{mi} daqiqa"


def render(city: str, data: dict, shown: int = 6) -> str:
    timings = data["timings"]
    date = data.get("date", {})
    greg = date.get("readable", "")
    h = date.get("hijri", {})
    hijri = f"{h.get('day', '')} {h.get('month', {}).get('en', '')} {h.get('year', '')}".strip()
    nxt_name, delta = next_prayer(timings, data.get("meta", {}).get("timezone", "UTC"))
    lines = [f"🕌 <b>{escape(city)}</b>", f"📅 {escape(greg)}   🌙 {escape(hijri)}", ""]
    for name, key, emoji in PRAYERS[:shown]:
        mark = "  ◀️ <i>keyingi</i>" if (name == nxt_name and shown == len(PRAYERS)) else ""
        lines.append(f"{emoji} <code>{name:<7}</code> <b>{clean_time(timings[key])}</b>{mark}")
    if shown == len(PRAYERS):
        lines += ["", f"⏳ <b>{nxt_name}</b> namoziga: <b>{fmt_delta(delta)}</b>"]
    return "\n".join(lines)


def result_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🔄 Yangilash", callback_data="pt:refresh"),
        InlineKeyboardButton(text="📍 Shahar", callback_data="pt:city"),
    ]])


def cities_kb() -> InlineKeyboardMarkup:
    rows, row = [], []
    for i, (uz, _) in enumerate(CITIES):
        row.append(InlineKeyboardButton(text=uz, callback_data=f"pc:{i}"))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton(text="✏️ Boshqa shahar", callback_data="pc:other")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def show_times(target: Message, city: str, edit: Message | None = None) -> bool:
    """Namoz vaqtlarini ko'rsatadi. Shahar topilsa True qaytaradi."""
    if edit is None:
        status = await target.answer("⠋ <b>Vaqtlar yuklanmoqda</b>")
        try:
            data = await with_loading(status, "Vaqtlar yuklanmoqda", fetch_times(city))
        except Exception:
            log.exception("Namoz API xatosi")
            await safe_edit(status, "⚠️ Xizmatga ulanib bo'lmadi. Birozdan so'ng qayta urinib ko'ring.")
            return False
        if data is None:
            await safe_edit(status, f"🔎 «{escape(city)}» topilmadi. Shahar nomini inglizcha yozib ko'ring (masalan: <i>Istanbul</i>).")
            return False
        for shown in range(1, len(PRAYERS)):  # birin-ketin paydo bo'lish animatsiyasi
            await safe_edit(status, render(city, data, shown))
            await asyncio.sleep(0.45)
        await safe_edit(status, render(city, data), result_kb())
        return True
    try:
        data = await fetch_times(city)
    except Exception:
        log.exception("Namoz API xatosi")
        return False
    if data is None:
        return False
    await safe_edit(edit, render(city, data), result_kb())
    return True


# ───────────── handlerlar ─────────────

@router.message(F.text == BTN_TIMES)
async def times_btn(m: Message, state: FSMContext) -> None:
    await state.clear()
    city = USER_CITY.get(str(m.from_user.id if m.from_user else 0))
    if not city:
        await m.answer("📍 Avval shaharni tanlang:", reply_markup=cities_kb())
        return
    await show_times(m, city)


@router.message(F.text == BTN_CITY)
async def city_btn(m: Message, state: FSMContext) -> None:
    await state.clear()
    await m.answer("📍 <b>Shaharni tanlang:</b>", reply_markup=cities_kb())


@router.callback_query(F.data.startswith("pc:"))
async def city_chosen(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    if not isinstance(call.message, Message) or not call.data:
        return
    value = call.data.split(":", 1)[1]
    if value == "other":
        await state.set_state(CityState.wait)
        await call.message.answer("✏️ Shahar nomini yozing (inglizcha, masalan: <i>Istanbul</i>, <i>Moscow</i>):")
        return
    try:
        city = CITIES[int(value)][0]
    except (ValueError, IndexError):
        return
    set_city(call.from_user.id, city)
    await state.clear()
    await show_times(call.message, city)


@router.callback_query(F.data == "pt:city")
async def city_from_result(call: CallbackQuery) -> None:
    await call.answer()
    if isinstance(call.message, Message):
        await call.message.answer("📍 <b>Shaharni tanlang:</b>", reply_markup=cities_kb())


@router.callback_query(F.data == "pt:refresh")
async def refresh(call: CallbackQuery) -> None:
    city = USER_CITY.get(str(call.from_user.id))
    if not city or not isinstance(call.message, Message):
        await call.answer("Avval shaharni tanlang", show_alert=True)
        return
    ok = await show_times(call.message, city, edit=call.message)
    await call.answer("🔄 Yangilandi" if ok else "⚠️ Yangilab bo'lmadi")


@router.message(CityState.wait, F.text)
async def city_typed(m: Message, state: FSMContext) -> None:
    city = (m.text or "").strip()[:60]
    if not city:
        return
    if await show_times(m, city):
        set_city(m.from_user.id if m.from_user else 0, city)
        await state.clear()
    else:
        await m.answer("↩️ Boshqa nom yozing yoki /cancel bosing.")


@router.message(F.text, StateFilter(None))
async def fallback(m: Message) -> None:
    await m.answer("🤔 Menyudan tanlang 👇", reply_markup=MENU)


if __name__ == "__main__":
    main_entry(router, "namoz", [
        ("start", "Botni ishga tushirish"), ("menu", "Asosiy menyu"),
        ("help", "Yordam"), ("cancel", "Bekor qilish"),
    ])
