"""
TAKSICHI MOLIYA BOTI
--------------------
Daromad, harajat, hamyon va qarz/kredit hisobini yurituvchi Telegram bot.
Texnologiya: Python 3.10+, aiogram 3.x, SQLite

Ishga tushirishdan oldin:
1) pip install aiogram
2) Quyida BOT_TOKEN o'rniga @BotFather dan olingan tokenni yozing
3) python taxi_finance_bot.py
"""

import asyncio
import os
import sqlite3
from datetime import datetime, timedelta

from aiogram import Bot, Dispatcher, Router, F
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiohttp import web

# ============================================================
# SOZLAMALAR
# ============================================================
# Tokenni Render'da "Environment Variables" bo'limiga BOT_TOKEN nomi bilan
# qo'shasiz. Kompyuteringizda test qilish uchun pastdagi "yoki" qismidagi
# qatorni o'chirib, tokenni to'g'ridan-to'g'ri yozishingiz ham mumkin.
BOT_TOKEN = os.environ.get("BOT_TOKEN", "SIZNING_BOT_TOKENINGIZ_BU_YERGA")

# Render'ning bepul rejasida disk vaqtinchalik (har deploy/restartda o'chadi).
# Doimiy saqlash kerak bo'lsa, Render'da "Persistent Disk" ulab, DB_PATH ni
# o'sha disk yo'liga (masalan /data/moliya.db) ko'rsating.
DB_NAME = os.environ.get("DB_PATH", "moliya.db")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())
router = Router()
dp.include_router(router)

INCOME_CATEGORIES = ["Taksilikdan", "Oylik", "Stipendiya", "Avans", "IT", "Boshqa"]
EXPENSE_CATEGORIES = [
    "Kommunal", "Oziq-ovqat", "Dori", "Yoqilg'i", "Taksopark 10%",
    "Kiyim", "Jarimalar", "Ehson", "Telefon", "Mashina remonti", "Boshqa"
]

# ============================================================
# MA'LUMOTLAR BAZASI
# ============================================================
def db_init():
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS income (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER, category TEXT, amount REAL, date TEXT
    )""")
    cur.execute("""CREATE TABLE IF NOT EXISTS expense (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER, category TEXT, amount REAL, date TEXT
    )""")
    cur.execute("""CREATE TABLE IF NOT EXISTS debts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER, type TEXT, amount REAL, source TEXT, reason TEXT,
        term_value INTEGER, term_unit TEXT, monthly_day INTEGER, monthly_amount REAL,
        paid_amount REAL DEFAULT 0, created_date TEXT, status TEXT DEFAULT 'faol'
    )""")
    cur.execute("""CREATE TABLE IF NOT EXISTS debt_payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        debt_id INTEGER, amount REAL, date TEXT
    )""")
    conn.commit()
    conn.close()


def get_conn():
    return sqlite3.connect(DB_NAME)


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def parse_amount(text: str):
    return float(text.replace(" ", "").replace(",", "."))


# ============================================================
# HOLATLAR (FSM)
# ============================================================
class IncomeState(StatesGroup):
    waiting_amount = State()


class ExpenseState(StatesGroup):
    waiting_amount = State()


class QarzState(StatesGroup):
    waiting_amount = State()
    waiting_source = State()
    waiting_term_unit = State()
    waiting_term_value = State()


class KreditState(StatesGroup):
    waiting_amount = State()
    waiting_term_unit = State()
    waiting_term_value = State()
    waiting_monthly_day = State()
    waiting_monthly_amount = State()
    waiting_reason = State()
    waiting_source = State()


class PaymentState(StatesGroup):
    waiting_payment_amount = State()


# ============================================================
# KLAVIATURALAR
# ============================================================
def main_menu_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💰 Daromad", callback_data="menu_income"),
         InlineKeyboardButton(text="💸 Harajat", callback_data="menu_expense")],
        [InlineKeyboardButton(text="👛 Hamyon", callback_data="menu_wallet"),
         InlineKeyboardButton(text="📒 Qarz va kreditlar", callback_data="menu_debt")],
        [InlineKeyboardButton(text="🔄 Restart", callback_data="menu_restart")],
    ])


def income_menu_kb():
    buttons = [[InlineKeyboardButton(text=c, callback_data=f"inc_{c}")] for c in INCOME_CATEGORIES]
    buttons.append([InlineKeyboardButton(text="⬅️ Asosiy menyu", callback_data="back_main")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def expense_menu_kb():
    buttons = [[InlineKeyboardButton(text=c, callback_data=f"exp_{c}")] for c in EXPENSE_CATEGORIES]
    buttons.append([InlineKeyboardButton(text="⬅️ Asosiy menyu", callback_data="back_main")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def debt_type_menu_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📕 Qarz", callback_data="debt_qarz")],
        [InlineKeyboardButton(text="🏦 Kredit", callback_data="debt_kredit")],
        [InlineKeyboardButton(text="⬅️ Asosiy menyu", callback_data="back_main")],
    ])


def qarz_menu_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Yangi qarz", callback_data="qarz_new")],
        [InlineKeyboardButton(text="💵 Qarz to'lash", callback_data="qarz_pay")],
        [InlineKeyboardButton(text="📋 Qarzlarim ro'yxati", callback_data="qarz_list")],
        [InlineKeyboardButton(text="⬅️ Orqaga", callback_data="menu_debt")],
    ])


def kredit_menu_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Yangi kredit", callback_data="kredit_new")],
        [InlineKeyboardButton(text="💵 Kredit to'lash", callback_data="kredit_pay")],
        [InlineKeyboardButton(text="📋 Kreditlarim ro'yxati", callback_data="kredit_list")],
        [InlineKeyboardButton(text="⬅️ Orqaga", callback_data="menu_debt")],
    ])


def term_unit_kb(prefix):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Soat", callback_data=f"{prefix}_unit_soat"),
         InlineKeyboardButton(text="Kun", callback_data=f"{prefix}_unit_kun")],
        [InlineKeyboardButton(text="Oy", callback_data=f"{prefix}_unit_oy"),
         InlineKeyboardButton(text="Yil", callback_data=f"{prefix}_unit_yil")],
    ])


def back_kb(callback_data):
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Orqaga", callback_data=callback_data)]])


# ============================================================
# HISOB-KITOB YORDAMCHI FUNKSIYALAR
# ============================================================
def period_start(period):
    now = datetime.now()
    if period == "kunlik":
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "haftalik":
        start = now - timedelta(days=now.weekday())
        return start.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "oylik":
        return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    raise ValueError("noto'g'ri period")


def sum_table(table, user_id, period):
    start = period_start(period)
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(f"SELECT SUM(amount) FROM {table} WHERE user_id=? AND date>=?",
                (user_id, start.strftime("%Y-%m-%d %H:%M:%S")))
    result = cur.fetchone()[0]
    conn.close()
    return result or 0


def main_menu_text(user_id):
    d = {p: sum_table("income", user_id, p) for p in ("kunlik", "haftalik", "oylik")}
    h = {p: sum_table("expense", user_id, p) for p in ("kunlik", "haftalik", "oylik")}
    return (
        "📊 <b>Asosiy menyu</b>\n\n"
        "💰 <b>Daromad</b>\n"
        f"  Kunlik: {d['kunlik']:,.0f} so'm\n"
        f"  Haftalik: {d['haftalik']:,.0f} so'm\n"
        f"  Oylik: {d['oylik']:,.0f} so'm\n\n"
        "💸 <b>Harajat</b>\n"
        f"  Kunlik: {h['kunlik']:,.0f} so'm\n"
        f"  Haftalik: {h['haftalik']:,.0f} so'm\n"
        f"  Oylik: {h['oylik']:,.0f} so'm\n\n"
        "Quyidagi bo'limlardan birini tanlang:"
    )


# ============================================================
# /start
# ============================================================
@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    greeting = (
        "Assalomu alaykum va rohmatullohi va barakatuh! 🤲\n"
        "Moliyaviy hisob-kitob botiga xush kelibsiz."
    )
    await message.answer(greeting)
    await message.answer(main_menu_text(message.from_user.id), reply_markup=main_menu_kb(), parse_mode="HTML")


@router.callback_query(F.data == "back_main")
async def back_main(call: CallbackQuery, state: FSMContext):
    await call.answer()
    await state.clear()
    await call.message.edit_text(main_menu_text(call.from_user.id), reply_markup=main_menu_kb(), parse_mode="HTML")


# ============================================================
# 1) DAROMAD
# ============================================================
@router.callback_query(F.data == "menu_income")
async def menu_income(call: CallbackQuery):
    await call.answer()
    await call.message.edit_text("💰 Daromad turini tanlang:", reply_markup=income_menu_kb())


@router.callback_query(F.data.startswith("inc_"))
async def income_category_chosen(call: CallbackQuery, state: FSMContext):
    await call.answer()
    category = call.data.split("inc_", 1)[1]
    await state.update_data(category=category)
    await state.set_state(IncomeState.waiting_amount)
    await call.message.edit_text(f"'{category}' bo'yicha summani kiriting (so'mda):")


@router.message(IncomeState.waiting_amount)
async def income_amount_entered(message: Message, state: FSMContext):
    try:
        amount = parse_amount(message.text)
    except ValueError:
        await message.answer("Iltimos, faqat raqam kiriting. Masalan: 50000")
        return
    data = await state.get_data()
    category = data["category"]
    conn = get_conn()
    conn.execute("INSERT INTO income (user_id, category, amount, date) VALUES (?, ?, ?, ?)",
                 (message.from_user.id, category, amount, now_str()))
    conn.commit()
    conn.close()
    await state.clear()
    await message.answer(f"✅ {amount:,.0f} so'm '{category}' bo'yicha daromad sifatida qo'shildi.")
    await message.answer(main_menu_text(message.from_user.id), reply_markup=main_menu_kb(), parse_mode="HTML")


# ============================================================
# 2) HARAJAT
# ============================================================
@router.callback_query(F.data == "menu_expense")
async def menu_expense(call: CallbackQuery):
    await call.answer()
    await call.message.edit_text("💸 Harajat turini tanlang:", reply_markup=expense_menu_kb())


@router.callback_query(F.data.startswith("exp_"))
async def expense_category_chosen(call: CallbackQuery, state: FSMContext):
    await call.answer()
    category = call.data.split("exp_", 1)[1]
    await state.update_data(category=category)
    await state.set_state(ExpenseState.waiting_amount)
    await call.message.edit_text(f"'{category}' bo'yicha summani kiriting (so'mda):")


@router.message(ExpenseState.waiting_amount)
async def expense_amount_entered(message: Message, state: FSMContext):
    try:
        amount = parse_amount(message.text)
    except ValueError:
        await message.answer("Iltimos, faqat raqam kiriting. Masalan: 25000")
        return
    data = await state.get_data()
    category = data["category"]
    conn = get_conn()
    conn.execute("INSERT INTO expense (user_id, category, amount, date) VALUES (?, ?, ?, ?)",
                 (message.from_user.id, category, amount, now_str()))
    conn.commit()
    conn.close()
    await state.clear()
    await message.answer(f"✅ {amount:,.0f} so'm '{category}' bo'yicha harajat sifatida qo'shildi.")
    await message.answer(main_menu_text(message.from_user.id), reply_markup=main_menu_kb(), parse_mode="HTML")


# ============================================================
# 3) HAMYON
# ============================================================
@router.callback_query(F.data == "menu_wallet")
async def menu_wallet(call: CallbackQuery):
    await call.answer()
    user_id = call.from_user.id
    text = "👛 <b>Hamyon</b>\n\n"
    for period, label in [("kunlik", "Kunlik"), ("haftalik", "Haftalik"), ("oylik", "Oylik")]:
        inc = sum_table("income", user_id, period)
        exp = sum_table("expense", user_id, period)
        text += (f"📅 <b>{label}</b>\n"
                 f"  Daromad: {inc:,.0f} so'm\n"
                 f"  Harajat: {exp:,.0f} so'm\n"
                 f"  Ortiqcha: {inc - exp:,.0f} so'm\n\n")

    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT SUM(paid_amount) FROM debts WHERE user_id=?", (user_id,))
    paid_total = cur.fetchone()[0] or 0
    conn.close()

    oy_balance = sum_table("income", user_id, "oylik") - sum_table("expense", user_id, "oylik") - paid_total
    text += f"💳 Qarz/kredit uchun to'langan (jami): {paid_total:,.0f} so'm\n"
    text += f"🟢 <b>Oylik sof qoldiq</b> (to'lovlar chegirilgan): {oy_balance:,.0f} so'm"

    await call.message.edit_text(text, reply_markup=back_kb("back_main"), parse_mode="HTML")


# ============================================================
# 4) QARZ VA KREDITLAR
# ============================================================
@router.callback_query(F.data == "menu_debt")
async def menu_debt(call: CallbackQuery, state: FSMContext):
    await call.answer()
    await state.clear()
    await call.message.edit_text("📒 Qarz va kreditlar bo'limi:", reply_markup=debt_type_menu_kb())


# ---------- QARZ ----------
@router.callback_query(F.data == "debt_qarz")
async def debt_qarz(call: CallbackQuery):
    await call.answer()
    await call.message.edit_text("📕 Qarz bo'limi:", reply_markup=qarz_menu_kb())


@router.callback_query(F.data == "qarz_new")
async def qarz_new(call: CallbackQuery, state: FSMContext):
    await call.answer()
    await state.set_state(QarzState.waiting_amount)
    await call.message.edit_text("Qancha summa qarz oldingiz? (so'mda kiriting)")


@router.message(QarzState.waiting_amount)
async def qarz_amount(message: Message, state: FSMContext):
    try:
        amount = parse_amount(message.text)
    except ValueError:
        await message.answer("Iltimos, faqat raqam kiriting.")
        return
    await state.update_data(amount=amount)
    await state.set_state(QarzState.waiting_source)
    await message.answer("Kimdan qarz oldingiz? (ism yoki tashkilot nomi)")


@router.message(QarzState.waiting_source)
async def qarz_source(message: Message, state: FSMContext):
    await state.update_data(source=message.text)
    await state.set_state(QarzState.waiting_term_unit)
    await message.answer("Qaytarish muddati qanday o'lchovda?", reply_markup=term_unit_kb("qarz"))


@router.callback_query(F.data.startswith("qarz_unit_"), QarzState.waiting_term_unit)
async def qarz_term_unit(call: CallbackQuery, state: FSMContext):
    await call.answer()
    unit = call.data.split("qarz_unit_", 1)[1]
    await state.update_data(term_unit=unit)
    await state.set_state(QarzState.waiting_term_value)
    await call.message.edit_text(f"Necha {unit}? Raqam kiriting:")


@router.message(QarzState.waiting_term_value)
async def qarz_term_value(message: Message, state: FSMContext):
    try:
        value = int(message.text)
    except ValueError:
        await message.answer("Iltimos, butun raqam kiriting.")
        return
    data = await state.get_data()
    conn = get_conn()
    conn.execute("""INSERT INTO debts (user_id, type, amount, source, term_value, term_unit, paid_amount, created_date, status)
                    VALUES (?, 'qarz', ?, ?, ?, ?, 0, ?, 'faol')""",
                 (message.from_user.id, data["amount"], data["source"], value, data["term_unit"], now_str()))
    conn.commit()
    conn.close()
    await state.clear()
    await message.answer(f"✅ Qarz qo'shildi: {data['amount']:,.0f} so'm, {data['source']}dan, {value} {data['term_unit']} muddatga.")
    await message.answer("📕 Qarz bo'limi:", reply_markup=qarz_menu_kb())


@router.callback_query(F.data == "qarz_list")
async def qarz_list(call: CallbackQuery):
    await call.answer()
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""SELECT amount, source, term_value, term_unit, paid_amount, created_date, status
                   FROM debts WHERE user_id=? AND type='qarz' ORDER BY id DESC""", (call.from_user.id,))
    rows = cur.fetchall()
    conn.close()
    if not rows:
        text = "Sizda hozircha qarzlar yo'q."
    else:
        text = "📋 <b>Qarzlaringiz:</b>\n\n"
        for amount, source, tv, tu, paid, created, status in rows:
            remaining = amount - paid
            text += (f"🔹 <b>{source}</b>dan: {amount:,.0f} so'm\n"
                     f"   Muddat: {tv} {tu} (olingan sana: {created})\n"
                     f"   To'langan: {paid:,.0f} so'm | Qolgan: {remaining:,.0f} so'm\n"
                     f"   Holati: {status}\n\n")
    await call.message.edit_text(text, reply_markup=back_kb("debt_qarz"), parse_mode="HTML")


@router.callback_query(F.data == "qarz_pay")
async def qarz_pay_start(call: CallbackQuery):
    await call.answer()
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT id, amount, source, paid_amount FROM debts WHERE user_id=? AND type='qarz' AND status='faol'",
                (call.from_user.id,))
    rows = cur.fetchall()
    conn.close()
    if not rows:
        await call.message.edit_text("Faol qarzlaringiz yo'q.", reply_markup=qarz_menu_kb())
        return
    buttons = [[InlineKeyboardButton(text=f"{source} - qolgan {amount - paid:,.0f} so'm",
                                      callback_data=f"debtpay_{_id}")] for _id, amount, source, paid in rows]
    buttons.append([InlineKeyboardButton(text="⬅️ Orqaga", callback_data="debt_qarz")])
    await call.message.edit_text("Qaysi qarzni to'lamoqchisiz?", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


# ---------- KREDIT ----------
@router.callback_query(F.data == "debt_kredit")
async def debt_kredit(call: CallbackQuery):
    await call.answer()
    await call.message.edit_text("🏦 Kredit bo'limi:", reply_markup=kredit_menu_kb())


@router.callback_query(F.data == "kredit_new")
async def kredit_new(call: CallbackQuery, state: FSMContext):
    await call.answer()
    await state.set_state(KreditState.waiting_amount)
    await call.message.edit_text("Qancha summaga kredit oldingiz?")


@router.message(KreditState.waiting_amount)
async def kredit_amount(message: Message, state: FSMContext):
    try:
        amount = parse_amount(message.text)
    except ValueError:
        await message.answer("Iltimos, faqat raqam kiriting.")
        return
    await state.update_data(amount=amount)
    await state.set_state(KreditState.waiting_term_unit)
    await message.answer("Qancha muddatga oldingiz?", reply_markup=term_unit_kb("kredit"))


@router.callback_query(F.data.startswith("kredit_unit_"), KreditState.waiting_term_unit)
async def kredit_term_unit(call: CallbackQuery, state: FSMContext):
    await call.answer()
    unit = call.data.split("kredit_unit_", 1)[1]
    await state.update_data(term_unit=unit)
    await state.set_state(KreditState.waiting_term_value)
    await call.message.edit_text(f"Necha {unit}?")


@router.message(KreditState.waiting_term_value)
async def kredit_term_value(message: Message, state: FSMContext):
    try:
        value = int(message.text)
    except ValueError:
        await message.answer("Butun raqam kiriting.")
        return
    await state.update_data(term_value=value)
    data = await state.get_data()
    if data["term_unit"] in ("oy", "yil"):
        await state.set_state(KreditState.waiting_monthly_day)
        await message.answer("Har oyning qaysi sanasida to'lashingiz kerak? (1-31 oralig'ida raqam)")
    else:
        await state.update_data(monthly_day=None, monthly_amount=None)
        await state.set_state(KreditState.waiting_reason)
        await message.answer("Kreditni nima sababdan olgansiz?")


@router.message(KreditState.waiting_monthly_day)
async def kredit_monthly_day(message: Message, state: FSMContext):
    try:
        day = int(message.text)
        if not (1 <= day <= 31):
            raise ValueError
    except ValueError:
        await message.answer("1 dan 31 gacha bo'lgan raqam kiriting.")
        return
    await state.update_data(monthly_day=day)
    await state.set_state(KreditState.waiting_monthly_amount)
    await message.answer("Har oy qancha summadan to'lashingiz kerak?")


@router.message(KreditState.waiting_monthly_amount)
async def kredit_monthly_amount(message: Message, state: FSMContext):
    try:
        amt = parse_amount(message.text)
    except ValueError:
        await message.answer("Faqat raqam kiriting.")
        return
    await state.update_data(monthly_amount=amt)
    await state.set_state(KreditState.waiting_reason)
    await message.answer("Kreditni nima sababdan olgansiz?")


@router.message(KreditState.waiting_reason)
async def kredit_reason(message: Message, state: FSMContext):
    await state.update_data(reason=message.text)
    await state.set_state(KreditState.waiting_source)
    await message.answer("Qaysi bank yoki tashkilotdan kredit oldingiz?")


@router.message(KreditState.waiting_source)
async def kredit_source(message: Message, state: FSMContext):
    data = await state.get_data()
    conn = get_conn()
    conn.execute("""INSERT INTO debts (user_id, type, amount, source, reason, term_value, term_unit,
                    monthly_day, monthly_amount, paid_amount, created_date, status)
                    VALUES (?, 'kredit', ?, ?, ?, ?, ?, ?, ?, 0, ?, 'faol')""",
                 (message.from_user.id, data["amount"], message.text, data["reason"],
                  data["term_value"], data["term_unit"], data.get("monthly_day"), data.get("monthly_amount"),
                  now_str()))
    conn.commit()
    conn.close()
    await state.clear()
    await message.answer(f"✅ Kredit qo'shildi: {data['amount']:,.0f} so'm, {message.text}dan.")
    await message.answer("🏦 Kredit bo'limi:", reply_markup=kredit_menu_kb())


@router.callback_query(F.data == "kredit_list")
async def kredit_list(call: CallbackQuery):
    await call.answer()
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""SELECT amount, source, reason, term_value, term_unit, monthly_day, monthly_amount,
                   paid_amount, created_date, status FROM debts
                   WHERE user_id=? AND type='kredit' ORDER BY id DESC""", (call.from_user.id,))
    rows = cur.fetchall()
    conn.close()
    if not rows:
        text = "Sizda hozircha kreditlar yo'q."
    else:
        text = "📋 <b>Kreditlaringiz:</b>\n\n"
        for amount, source, reason, tv, tu, mday, mamt, paid, created, status in rows:
            remaining = amount - paid
            text += (f"🔹 <b>{source}</b> — {amount:,.0f} so'm\n"
                     f"   Sabab: {reason}\n"
                     f"   Muddat: {tv} {tu} (olingan sana: {created})\n")
            if mday:
                text += f"   Har oyning {mday}-sanasida {mamt:,.0f} so'mdan to'lash kerak\n"
            text += f"   To'langan: {paid:,.0f} so'm | Qolgan: {remaining:,.0f} so'm | Holati: {status}\n\n"
    await call.message.edit_text(text, reply_markup=back_kb("debt_kredit"), parse_mode="HTML")


@router.callback_query(F.data == "kredit_pay")
async def kredit_pay_start(call: CallbackQuery):
    await call.answer()
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT id, amount, source, paid_amount FROM debts WHERE user_id=? AND type='kredit' AND status='faol'",
                (call.from_user.id,))
    rows = cur.fetchall()
    conn.close()
    if not rows:
        await call.message.edit_text("Faol kreditlaringiz yo'q.", reply_markup=kredit_menu_kb())
        return
    buttons = [[InlineKeyboardButton(text=f"{source} - qolgan {amount - paid:,.0f} so'm",
                                      callback_data=f"debtpay_{_id}")] for _id, amount, source, paid in rows]
    buttons.append([InlineKeyboardButton(text="⬅️ Orqaga", callback_data="debt_kredit")])
    await call.message.edit_text("Qaysi kreditni to'lamoqchisiz?", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


# ---------- QARZ/KREDIT UMUMIY TO'LOV OQIMI ----------
@router.callback_query(F.data.startswith("debtpay_"))
async def debt_pay_choose(call: CallbackQuery, state: FSMContext):
    await call.answer()
    debt_id = int(call.data.split("debtpay_", 1)[1])
    await state.update_data(debt_id=debt_id)
    await state.set_state(PaymentState.waiting_payment_amount)
    await call.message.edit_text("Qancha to'lamoqchisiz? Summani kiriting:")


@router.message(PaymentState.waiting_payment_amount)
async def pay_amount_entered(message: Message, state: FSMContext):
    try:
        amount = parse_amount(message.text)
    except ValueError:
        await message.answer("Iltimos, faqat raqam kiriting.")
        return
    data = await state.get_data()
    debt_id = data["debt_id"]
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT amount, paid_amount, source, type FROM debts WHERE id=?", (debt_id,))
    total, paid, source, dtype = cur.fetchone()
    new_paid = paid + amount
    status = "yopilgan" if new_paid >= total else "faol"
    cur.execute("UPDATE debts SET paid_amount=?, status=? WHERE id=?", (new_paid, status, debt_id))
    cur.execute("INSERT INTO debt_payments (debt_id, amount, date) VALUES (?, ?, ?)", (debt_id, amount, now_str()))
    conn.commit()
    conn.close()
    remaining = max(total - new_paid, 0)
    await state.clear()
    await message.answer(
        f"✅ {source}ga {amount:,.0f} so'm to'landi.\n"
        f"Jami to'langan: {new_paid:,.0f} so'm\n"
        f"Qolgan: {remaining:,.0f} so'm"
    )
    if dtype == "qarz":
        await message.answer("📕 Qarz bo'limi:", reply_markup=qarz_menu_kb())
    else:
        await message.answer("🏦 Kredit bo'limi:", reply_markup=kredit_menu_kb())


# ============================================================
# 5) RESTART
# ============================================================
@router.callback_query(F.data == "menu_restart")
async def menu_restart_confirm(call: CallbackQuery):
    await call.answer()
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Ha, hammasini o'chir", callback_data="restart_confirm"),
         InlineKeyboardButton(text="❌ Bekor qilish", callback_data="back_main")]
    ])
    await call.message.edit_text(
        "⚠️ Diqqat! Barcha daromad, harajat, qarz va kredit ma'lumotlaringiz butunlay o'chib ketadi.\n"
        "Rostdan ham davom etasizmi?",
        reply_markup=kb
    )


@router.callback_query(F.data == "restart_confirm")
async def menu_restart_do(call: CallbackQuery, state: FSMContext):
    await call.answer()
    user_id = call.from_user.id
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("DELETE FROM income WHERE user_id=?", (user_id,))
    cur.execute("DELETE FROM expense WHERE user_id=?", (user_id,))
    cur.execute("SELECT id FROM debts WHERE user_id=?", (user_id,))
    debt_ids = [r[0] for r in cur.fetchall()]
    for did in debt_ids:
        cur.execute("DELETE FROM debt_payments WHERE debt_id=?", (did,))
    cur.execute("DELETE FROM debts WHERE user_id=?", (user_id,))
    conn.commit()
    conn.close()
    await state.clear()
    await call.message.edit_text("🔄 Barcha ma'lumotlar tozalandi. Botni qaytadan boshlash uchun /start bosing.")


# ============================================================
# RENDER "WEB SERVICE" UCHUN SOXTA VEB-SERVER
# ============================================================
# Render'ning bepul rejasi faqat "Web Service" turini qo'llab-quvvatlaydi,
# u esa xizmat portni tinglayotganini tekshiradi. Bot o'zi port tinglamaydi
# (u faqat Telegramga ulanadi), shuning uchun shu kichik veb-server Render'ga
# "men ishlayapman" degan signal berish uchun qo'shildi. Buni brauzerda ochsangiz
# oddiy "Bot ishlayapti" degan matn ko'rasiz, xolos — asosiy ish pastdagi bot orqali ketadi.
async def health(request):
    return web.Response(text="Bot ishlayapti ✅")


async def start_web_server():
    app = web.Application()
    app.router.add_get("/", health)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 10000))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()


# ============================================================
# ISHGA TUSHIRISH
# ============================================================
async def main():
    db_init()
    await asyncio.gather(
        start_web_server(),
        dp.start_polling(bot),
    )


if __name__ == "__main__":
    asyncio.run(main())
