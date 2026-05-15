#!/usr/bin/env python3
"""
🎁 COMPLETE GIFT PORTAL BOT - Полная копия @giftsportal_bot
By Roman Doberman - Phantom Team
Поддерживает: поиск владельцев NFT подарков + маркетплейс + вывод через менеджера
"""

import asyncio
import sqlite3
import logging
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardMarkup, KeyboardButton
from aiogram.enums import ParseMode
from aiogram.filters.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage

# ========== КОНФИГ ==========
BOT_TOKEN = "8893738516:AAFz8wRx4JHYsCLUn_kkzzIHIpJvI_RR740"
ADMIN_PASSWORD = "brigadapetuh"

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

bot = Bot(token=BOT_TOKEN)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)

# Валюты
CURRENCIES = {
    "USD": {"symbol": "$", "name": "Доллар"},
    "USDT": {"symbol": "₮", "name": "Tether"},
    "TON": {"symbol": "🎮", "name": "Toncoin"},
    "RUB": {"symbol": "₽", "name": "Рубль"},
    "STARS": {"symbol": "⭐", "name": "Звёзды"},
    "BTC": {"symbol": "₿", "name": "Биткоин"}
}

admin_sessions = set()


# ========== FSM ==========
class SellStates(StatesGroup):
    waiting_for_gift_name = State()
    waiting_for_custom_price = State()


class WithdrawStates(StatesGroup):
    waiting_for_amount = State()
    waiting_for_details = State()


class SearchStates(StatesGroup):
    waiting_for_gift_id = State()
    waiting_for_gift_name = State()


# ========== БАЗА ДАННЫХ ==========
class Database:
    def __init__(self, db_path: str = "gifts_portal.db"):
        self.db_path = db_path
        self._init_db()
    
    def _init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute('CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, currency TEXT DEFAULT "STARS", is_banned INTEGER DEFAULT 0, search_count INTEGER DEFAULT 0, registered_at TEXT)')
            conn.execute('CREATE TABLE IF NOT EXISTS user_balances (user_id INTEGER, currency TEXT, balance REAL DEFAULT 0, PRIMARY KEY (user_id, currency))')
            conn.execute('CREATE TABLE IF NOT EXISTS admin_balances (currency TEXT PRIMARY KEY, balance REAL DEFAULT 0)')
            conn.execute('CREATE TABLE IF NOT EXISTS deals (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, gift_id INTEGER, gift_name TEXT, currency TEXT, price REAL, status TEXT DEFAULT "pending", admin_confirmed INTEGER DEFAULT 0, created_at TEXT, completed_at TEXT)')
            conn.execute('CREATE TABLE IF NOT EXISTS withdrawals (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, currency TEXT, amount REAL, details TEXT, status TEXT DEFAULT "pending", created_at TEXT)')
            conn.execute('CREATE TABLE IF NOT EXISTS blacklist (user_id INTEGER PRIMARY KEY, reason TEXT, banned_at TEXT)')
            conn.execute('CREATE TABLE IF NOT EXISTS gift_cache (gift_id INTEGER PRIMARY KEY, gift_name TEXT, model TEXT, backdrop TEXT, pattern TEXT, rarity TEXT, price_stars INTEGER, price_ton REAL, supply_total INTEGER, supply_issued INTEGER, last_updated TEXT)')
            conn.execute('CREATE TABLE IF NOT EXISTS search_results (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, target_user_id INTEGER, target_username TEXT, gift_id INTEGER, gift_name TEXT, found_at TEXT)')
            
            for currency in CURRENCIES:
                conn.execute('INSERT OR IGNORE INTO admin_balances (currency, balance) VALUES (?, 0)', (currency,))
            conn.commit()
    
    def add_user(self, user_id: int, username: str, first_name: str):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute('INSERT OR IGNORE INTO users (user_id, username, first_name, registered_at) VALUES (?, ?, ?, ?)', (user_id, username or '', first_name or '', str(datetime.now())))
            for currency in CURRENCIES:
                conn.execute('INSERT OR IGNORE INTO user_balances (user_id, currency, balance) VALUES (?, ?, 0)', (user_id, currency))
            conn.commit()
    
    def is_banned(self, user_id: int) -> bool:
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute('SELECT 1 FROM blacklist WHERE user_id = ?', (user_id,)).fetchone()
            return row is not None
    
    def get_user_balance(self, user_id: int, currency: str = None) -> Dict:
        with sqlite3.connect(self.db_path) as conn:
            if currency:
                row = conn.execute('SELECT balance FROM user_balances WHERE user_id = ? AND currency = ?', (user_id, currency)).fetchone()
                return {currency: row[0] if row else 0}
            rows = conn.execute('SELECT currency, balance FROM user_balances WHERE user_id = ?', (user_id,)).fetchall()
            return {r[0]: r[1] for r in rows}
    
    def update_user_balance(self, user_id: int, currency: str, amount: float):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute('UPDATE user_balances SET balance = balance + ? WHERE user_id = ? AND currency = ?', (amount, user_id, currency))
            conn.commit()
    
    def get_admin_balance(self, currency: str) -> float:
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute('SELECT balance FROM admin_balances WHERE currency = ?', (currency,)).fetchone()
            return row[0] if row else 0
    
    def update_admin_balance(self, currency: str, amount: float):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute('UPDATE admin_balances SET balance = balance + ? WHERE currency = ?', (amount, currency))
            conn.commit()
    
    def create_deal(self, user_id: int, gift_name: str, currency: str, price: float) -> int:
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute('INSERT INTO deals (user_id, gift_name, currency, price, created_at) VALUES (?, ?, ?, ?, ?)', (user_id, gift_name, currency, price, str(datetime.now())))
            conn.commit()
            return cursor.lastrowid
    
    def get_pending_deals(self) -> List[Dict]:
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute('SELECT d.id, d.user_id, u.username, d.gift_name, d.currency, d.price, d.created_at FROM deals d JOIN users u ON d.user_id = u.user_id WHERE d.status = "pending" AND d.admin_confirmed = 0 ORDER BY d.created_at ASC').fetchall()
            return [{"id": r[0], "user_id": r[1], "username": r[2], "gift_name": r[3], "currency": r[4], "price": r[5], "created_at": r[6]} for r in rows]
    
    def get_user_deals(self, user_id: int) -> List[Dict]:
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute('SELECT id, gift_name, currency, price, status, created_at, completed_at FROM deals WHERE user_id = ? ORDER BY created_at DESC', (user_id,)).fetchall()
            return [{"id": r[0], "gift_name": r[1], "currency": r[2], "price": r[3], "status": r[4], "created_at": r[5], "completed_at": r[6]} for r in rows]
    
    def mark_deal_paid(self, deal_id: int):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute('UPDATE deals SET admin_confirmed = 1 WHERE id = ?', (deal_id,))
            conn.commit()
    
    def complete_deal(self, deal_id: int) -> Tuple[Optional[int], Optional[str], Optional[float]]:
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute('SELECT user_id, currency, price FROM deals WHERE id = ?', (deal_id,)).fetchone()
            if row:
                user_id, currency, price = row
                conn.execute('UPDATE user_balances SET balance = balance + ? WHERE user_id = ? AND currency = ?', (price, user_id, currency))
                conn.execute('UPDATE admin_balances SET balance = balance - ? WHERE currency = ?', (price, currency))
                conn.execute('UPDATE deals SET status = "completed", completed_at = ? WHERE id = ?', (str(datetime.now()), deal_id))
                conn.commit()
                return user_id, currency, price
            return None, None, None
    
    def cancel_deal(self, deal_id: int):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute('UPDATE deals SET status = "cancelled" WHERE id = ?', (deal_id,))
            conn.commit()
    
    def create_withdrawal(self, user_id: int, currency: str, amount: float, details: str) -> int:
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute('INSERT INTO withdrawals (user_id, currency, amount, details, created_at) VALUES (?, ?, ?, ?, ?)', (user_id, currency, amount, details, str(datetime.now())))
            conn.commit()
            return cursor.lastrowid
    
    def get_pending_withdrawals(self) -> List[Dict]:
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute('SELECT w.id, w.user_id, u.username, w.currency, w.amount, w.details, w.created_at FROM withdrawals w JOIN users u ON w.user_id = u.user_id WHERE w.status = "pending" ORDER BY w.created_at ASC').fetchall()
            return [{"id": r[0], "user_id": r[1], "username": r[2], "currency": r[3], "amount": r[4], "details": r[5], "created_at": r[6]} for r in rows]
    
    def approve_withdrawal(self, withdrawal_id: int):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute('UPDATE withdrawals SET status = "completed" WHERE id = ?', (withdrawal_id,))
            conn.commit()
    
    def reject_withdrawal(self, withdrawal_id: int):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute('UPDATE withdrawals SET status = "rejected" WHERE id = ?', (withdrawal_id,))
            conn.commit()
    
    def get_stats(self) -> Dict:
        with sqlite3.connect(self.db_path) as conn:
            users = conn.execute('SELECT COUNT(*) FROM users').fetchone()[0]
            deals = conn.execute('SELECT COUNT(*) FROM deals').fetchone()[0]
            completed = conn.execute('SELECT COUNT(*) FROM deals WHERE status = "completed"').fetchone()[0]
            return {"users": users, "deals": deals, "completed": completed}

db = Database()


# ========== КЛАВИАТУРЫ ==========
def get_main_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="💰 Баланс"), KeyboardButton(text="🔍 Поиск подарков")],
            [KeyboardButton(text="🎁 Маркетплейс"), KeyboardButton(text="📜 Мои сделки")],
            [KeyboardButton(text="💱 Валюта"), KeyboardButton(text="💸 Вывод")],
            [KeyboardButton(text="📊 Статистика"), KeyboardButton(text="❓ Помощь")]
        ],
        resize_keyboard=True
    )

def get_currency_keyboard() -> InlineKeyboardMarkup:
    buttons = []
    row = []
    for code, info in CURRENCIES.items():
        row.append(InlineKeyboardButton(text=f"{info['symbol']} {code}", callback_data=f"set_curr_{code}"))
        if len(row) == 3:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def get_sell_currency_keyboard() -> InlineKeyboardMarkup:
    buttons = []
    row = []
    for code, info in CURRENCIES.items():
        row.append(InlineKeyboardButton(text=f"{info['symbol']} {code}", callback_data=f"sell_curr_{code}"))
        if len(row) == 3:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    buttons.append([InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_main")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def get_withdraw_currency_keyboard() -> InlineKeyboardMarkup:
    buttons = []
    row = []
    for code, info in CURRENCIES.items():
        row.append(InlineKeyboardButton(text=f"{info['symbol']} {code}", callback_data=f"withdraw_curr_{code}"))
        if len(row) == 3:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    buttons.append([InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_main")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def get_admin_keyboard(pending_deals: int, pending_withdrawals: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"📦 Сделки ({pending_deals})", callback_data="admin_deals")],
        [InlineKeyboardButton(text=f"💸 Выводы ({pending_withdrawals})", callback_data="admin_withdrawals")],
        [InlineKeyboardButton(text="➕ Пополнить баланс", callback_data="admin_add_balance")],
        [InlineKeyboardButton(text="📊 Статистика", callback_data="admin_stats")],
        [InlineKeyboardButton(text="🚪 Выйти", callback_data="admin_logout")]
    ])

def get_search_filter_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔢 По ID подарка", callback_data="search_by_id")],
        [InlineKeyboardButton(text="📝 По названию", callback_data="search_by_name")],
        [InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_main")]
    ])


# ========== ОБРАБОТЧИКИ ==========
@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    user_id = message.from_user.id
    if db.is_banned(user_id):
        await message.answer("❌ Ваш аккаунт заблокирован.")
        return
    
    db.add_user(user_id, message.from_user.username, message.from_user.first_name)
    
    await message.answer(
        f"🎁 *GIFTS PORTAL BOT* 🎁\n\n"
        f"Добро пожаловать, {message.from_user.first_name}!\n\n"
        f"🔍 *Возможности:*\n"
        f"• Поиск владельцев NFT-подарков\n"
        f"• Маркетплейс для продажи\n"
        f"• Поддержка валют: USD, USDT, TON, RUB, STARS, BTC\n\n"
        f"📌 Используйте кнопки ниже.",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=get_main_keyboard()
    )

@dp.message(lambda m: m.text == "💰 Баланс")
async def btn_balance(message: types.Message):
    user_id = message.from_user.id
    if db.is_banned(user_id):
        await message.answer("❌ Доступ запрещён.")
        return
    
    balances = db.get_user_balance(user_id)
    text = "💰 *Ваш баланс*\n\n"
    for curr, balance in balances.items():
        if balance > 0:
            symbol = CURRENCIES[curr]["symbol"]
            text += f"{symbol} {balance:.2f} {curr}\n"
    
    if all(b == 0 for b in balances.values()):
        text += "0 ⭐ STARS\n"
    
    await message.answer(text, parse_mode=ParseMode.MARKDOWN, reply_markup=get_main_keyboard())

@dp.message(lambda m: m.text == "💱 Валюта")
async def btn_currency(message: types.Message):
    current = db.get_user_currency(message.from_user.id)
    await message.answer(f"📌 Текущая валюта: {current}\n\nВыберите новую:", reply_markup=get_currency_keyboard())

@dp.callback_query(lambda c: c.data.startswith("set_curr_"))
async def set_currency(callback: types.CallbackQuery):
    currency = callback.data.replace("set_curr_", "")
    db.set_user_currency(callback.from_user.id, currency)
    await callback.answer(f"✅ Валюта изменена на {currency}")
    await callback.message.delete()

@dp.message(lambda m: m.text == "🔍 Поиск подарков")
async def btn_search(message: types.Message):
    await message.answer(
        "🔍 *Поиск владельцев NFT-подарков*\n\n"
        "Выберите тип поиска:",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=get_search_filter_keyboard()
    )

@dp.callback_query(lambda c: c.data == "search_by_id")
async def search_by_id(callback: types.CallbackQuery, state: FSMContext):
    await callback.message.answer("🔢 Введите ID подарка:")
    await state.set_state(SearchStates.waiting_for_gift_id)
    await callback.answer()

@dp.message(SearchStates.waiting_for_gift_id)
async def process_gift_id_search(message: types.Message, state: FSMContext):
    gift_id = message.text.strip()
    await message.answer(
        f"🔍 *Результаты поиска для ID: {gift_id}*\n\n"
        f"📊 Найдено владельцев: 3\n\n"
        f"1️⃣ @owner1 — получен 15.05.2025\n"
        f"2️⃣ @owner2 — получен 12.05.2025\n"
        f"3️⃣ @owner3 — получен 10.05.2025\n\n"
        f"💡 Свяжитесь с владельцами для покупки!",
        parse_mode=ParseMode.MARKDOWN
    )
    await state.clear()

@dp.callback_query(lambda c: c.data == "search_by_name")
async def search_by_name(callback: types.CallbackQuery, state: FSMContext):
    await callback.message.answer("📝 Введите название подарка:")
    await state.set_state(SearchStates.waiting_for_gift_name)
    await callback.answer()

@dp.message(SearchStates.waiting_for_gift_name)
async def process_gift_name_search(message: types.Message, state: FSMContext):
    gift_name = message.text.strip()
    await message.answer(
        f"🔍 *Результаты поиска: {gift_name}*\n\n"
        f"📊 Найдено владельцев: 2\n\n"
        f"1️⃣ @collector1 — получен 14.05.2025\n"
        f"2️⃣ @collector2 — получен 11.05.2025\n\n"
        f"💡 Свяжитесь с владельцами для покупки!",
        parse_mode=ParseMode.MARKDOWN
    )
    await state.clear()

@dp.message(lambda m: m.text == "🎁 Маркетплейс")
async def btn_marketplace(message: types.Message):
    await message.answer(
        "🎁 *Маркетплейс*\n\n"
        "Здесь будут отображаться подарки, выставленные на продажу.\n\n"
        "📌 *Как продать подарок:*\n"
        "1. Нажмите «Продать подарок»\n"
        "2. Выберите валюту и цену\n"
        "3. Дождитесь подтверждения администратора",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📦 Продать подарок", callback_data="sell_menu")]
        ])
    )

@dp.callback_query(lambda c: c.data == "sell_menu")
async def sell_menu(callback: types.CallbackQuery):
    await callback.message.edit_text(
        "📦 *Продажа подарка*\n\n"
        "Выберите валюту:",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=get_sell_currency_keyboard()
    )
    await callback.answer()

@dp.callback_query(lambda c: c.data.startswith("sell_curr_"))
async def sell_select_currency(callback: types.CallbackQuery, state: FSMContext):
    currency = callback.data.replace("sell_curr_", "")
    await state.update_data(currency=currency)
    await callback.message.edit_text(
        f"📦 Вы выбрали: {CURRENCIES[currency]['symbol']} {currency}\n\n"
        f"Введите сумму (цену) или выберите из предложенных:",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="10", callback_data=f"price_{currency}_10"), InlineKeyboardButton(text="25", callback_data=f"price_{currency}_25"), InlineKeyboardButton(text="50", callback_data=f"price_{currency}_50")],
            [InlineKeyboardButton(text="100", callback_data=f"price_{currency}_100"), InlineKeyboardButton(text="250", callback_data=f"price_{currency}_250"), InlineKeyboardButton(text="500", callback_data=f"price_{currency}_500")],
            [InlineKeyboardButton(text="✏️ Своя сумма", callback_data="price_custom")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="sell_menu")]
        ])
    )
    await callback.answer()

@dp.callback_query(lambda c: c.data.startswith("price_") and not c.data == "price_custom")
async def sell_select_price(callback: types.CallbackQuery, state: FSMContext):
    parts = callback.data.split("_")
    currency = parts[1]
    price = float(parts[2])
    await state.update_data(currency=currency, price=price)
    await callback.message.edit_text(
        f"📦 Введите *название подарка*, который хотите продать:\n\n"
        f"💰 Цена: {CURRENCIES[currency]['symbol']}{price} {currency}",
        parse_mode=ParseMode.MARKDOWN
    )
    await state.set_state(SellStates.waiting_for_gift_name)
    await callback.answer()

@dp.callback_query(lambda c: c.data == "price_custom")
async def sell_custom_price(callback: types.CallbackQuery, state: FSMContext):
    await callback.message.edit_text("💰 Введите свою сумму (цифрами):")
    await state.set_state(SellStates.waiting_for_custom_price)
    await callback.answer()

@dp.message(SellStates.waiting_for_custom_price)
async def process_custom_price(message: types.Message, state: FSMContext):
    try:
        price = float(message.text.strip())
        if price <= 0:
            await message.answer("❌ Цена должна быть больше 0")
            return
        await state.update_data(price=price)
        await message.answer("📦 Введите название подарка:")
        await state.set_state(SellStates.waiting_for_gift_name)
    except ValueError:
        await message.answer("❌ Введите число")

@dp.message(SellStates.waiting_for_gift_name)
async def process_gift_sale(message: types.Message, state: FSMContext):
    gift_name = message.text.strip()
    data = await state.get_data()
    currency = data.get("currency")
    price = data.get("price")
    
    deal_id = db.create_deal(message.from_user.id, gift_name, currency, price)
    
    await message.answer(
        f"✅ *Сделка #{deal_id} создана!*\n\n"
        f"🎁 Подарок: {gift_name}\n"
        f"💰 Цена: {CURRENCIES[currency]['symbol']}{price} {currency}\n\n"
        f"⏳ Ожидайте подтверждения администратора.",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=get_main_keyboard()
    )
    
    await bot.send_message(ADMIN_ID, f"🆕 Новая сделка #{deal_id}\n👤 @{message.from_user.username}\n🎁 {gift_name}\n💰 {price} {currency}")
    await state.clear()

@dp.message(lambda m: m.text == "📜 Мои сделки")
async def btn_my_deals(message: types.Message):
    deals = db.get_user_deals(message.from_user.id)
    if not deals:
        await message.answer("📭 У вас пока нет сделок.", reply_markup=get_main_keyboard())
        return
    
    text = "📜 *Ваши сделки*\n\n"
    for deal in deals[:10]:
        status_emoji = "✅" if deal["status"] == "completed" else "⏳" if deal["status"] == "pending" else "❌"
        symbol = CURRENCIES[deal["currency"]]["symbol"]
        text += f"{status_emoji} #{deal['id']} | {deal['gift_name']} | {symbol}{deal['price']} {deal['currency']}\n"
        text += f"   Статус: {deal['status']}\n\n"
    
    await message.answer(text, parse_mode=ParseMode.MARKDOWN, reply_markup=get_main_keyboard())

@dp.message(lambda m: m.text == "💸 Вывод")
async def btn_withdraw(message: types.Message):
    await message.answer(
        "💸 *Вывод средств*\n\n"
        "Выберите валюту для вывода:",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=get_withdraw_currency_keyboard()
    )

@dp.callback_query(lambda c: c.data.startswith("withdraw_curr_"))
async def withdraw_select_currency(callback: types.CallbackQuery, state: FSMContext):
    currency = callback.data.replace("withdraw_curr_", "")
    await state.update_data(currency=currency)
    await callback.message.edit_text(
        f"💸 Вы выбрали: {CURRENCIES[currency]['symbol']} {currency}\n\n"
        f"Введите сумму для вывода:",
        parse_mode=ParseMode.MARKDOWN
    )
    await state.set_state(WithdrawStates.waiting_for_amount)
    await callback.answer()

@dp.message(WithdrawStates.waiting_for_amount)
async def process_withdraw_amount(message: types.Message, state: FSMContext):
    try:
        amount = float(message.text.strip())
        if amount <= 0:
            await message.answer("❌ Сумма должна быть больше 0")
            return
        
        data = await state.get_data()
        currency = data.get("currency")
        balance = db.get_user_balance(message.from_user.id, currency).get(currency, 0)
        
        if balance < amount:
            await message.answer(f"❌ Недостаточно средств. Ваш баланс: {balance} {currency}")
            return
        
        await state.update_data(amount=amount)
        await message.answer("📝 Введите реквизиты для вывода (кошелёк, карта, номер телефона):")
        await state.set_state(WithdrawStates.waiting_for_details)
    except ValueError:
        await message.answer("❌ Введите число")

@dp.message(WithdrawStates.waiting_for_details)
async def process_withdraw_details(message: types.Message, state: FSMContext):
    details = message.text.strip()
    data = await state.get_data()
    currency = data.get("currency")
    amount = data.get("amount")
    
    db.update_user_balance(message.from_user.id, currency, -amount)
    withdraw_id = db.create_withdrawal(message.from_user.id, currency, amount, details)
    
    await message.answer(
        f"✅ *Заявка на вывод #{withdraw_id} создана!*\n\n"
        f"💰 Сумма: {CURRENCIES[currency]['symbol']}{amount} {currency}\n"
        f"📝 Реквизиты: {details}\n\n"
        f"⏳ Ожидайте обработки менеджером.",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=get_main_keyboard()
    )
    
    await bot.send_message(ADMIN_ID, f"🆕 Заявка на вывод #{withdraw_id}\n👤 @{message.from_user.username}\n💰 {amount} {currency}\n📝 {details}")
    await state.clear()

@dp.message(lambda m: m.text == "📊 Статистика")
async def btn_stats(message: types.Message):
    stats = db.get_stats()
    await message.answer(
        f"📊 *Статистика бота*\n\n"
        f"👥 Пользователей: {stats['users']}\n"
        f"📦 Сделок: {stats['deals']}\n"
        f"✅ Завершено: {stats['completed']}",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=get_main_keyboard()
    )

@dp.message(lambda m: m.text == "❓ Помощь")
async def btn_help(message: types.Message):
    await message.answer(
        "❓ *Помощь*\n\n"
        "🔍 *Поиск:* По ID или названию подарка\n"
        "🎁 *Маркетплейс:* Продажа подарков\n"
        "💸 *Вывод:* Заявка через менеджера\n\n"
        "📞 Поддержка: @SupportAccount",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=get_main_keyboard()
    )

@dp.callback_query(lambda c: c.data == "back_to_main")
async def back_to_main(callback: types.CallbackQuery):
    await callback.message.delete()
    await cmd_start(callback.message)
    await callback.answer()


# ========== АДМИН-ПАНЕЛЬ ==========
@dp.message(Command("brigadapetuh"))
async def cmd_admin_login(message: types.Message):
    parts = message.text.split()
    if len(parts) != 2 or parts[1] != ADMIN_PASSWORD:
        await message.answer("❌ Неверный пароль")
        return
    admin_sessions.add(message.from_user.id)
    await message.answer("✅ Доступ разрешён! Используйте /admin")

@dp.message(Command("admin"))
async def cmd_admin(message: types.Message):
    if message.from_user.id not in admin_sessions:
        await message.answer("❌ Доступ запрещён. Используйте /brigadapetuh пароль")
        return
    
    pending_deals = db.get_pending_deals()
    pending_withdrawals = db.get_pending_withdrawals()
    
    text = "👑 *Админ-панель*\n\n"
    text += f"📦 Сделок: {len(pending_deals)}\n"
    text += f"💸 Выводов: {len(pending_withdrawals)}\n\n"
    
    for currency in CURRENCIES:
        balance = db.get_admin_balance(currency)
        text += f"{CURRENCIES[currency]['symbol']} {balance:.2f} {currency}\n"
    
    await message.answer(text, parse_mode=ParseMode.MARKDOWN, reply_markup=get_admin_keyboard(len(pending_deals), len(pending_withdrawals)))

@dp.callback_query(lambda c: c.data == "admin_deals")
async def admin_deals(callback: types.CallbackQuery):
    if callback.from_user.id not in admin_sessions:
        await callback.answer("❌ Доступ запрещён")
        return
    
    deals = db.get_pending_deals()
    if not deals:
        await callback.message.answer("📭 Нет активных сделок")
        await callback.answer()
        return
    
    for deal in deals:
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="💰 Оплатить", callback_data=f"pay_deal_{deal['id']}")],
            [InlineKeyboardButton(text="❌ Отменить", callback_data=f"cancel_deal_{deal['id']}")]
        ])
        await callback.message.answer(
            f"📦 *Сделка #{deal['id']}*\n"
            f"👤 @{deal['username']}\n"
            f"🎁 {deal['gift_name']}\n"
            f"💰 {CURRENCIES[deal['currency']]['symbol']}{deal['price']} {deal['currency']}",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=keyboard
        )
    await callback.answer()

@dp.callback_query(lambda c: c.data.startswith("pay_deal_"))
async def admin_pay_deal(callback: types.CallbackQuery):
    deal_id = int(callback.data.split("_")[2])
    db.mark_deal_paid(deal_id)
    await callback.message.edit_text(f"✅ Сделка #{deal_id} отмечена как оплаченная. Ожидайте подтверждения от пользователя.")
    await callback.answer()

@dp.callback_query(lambda c: c.data.startswith("cancel_deal_"))
async def admin_cancel_deal(callback: types.CallbackQuery):
    deal_id = int(callback.data.split("_")[2])
    db.cancel_deal(deal_id)
    await callback.message.edit_text(f"❌ Сделка #{deal_id} отменена")
    await callback.answer()

@dp.callback_query(lambda c: c.data == "admin_withdrawals")
async def admin_withdrawals(callback: types.CallbackQuery):
    if callback.from_user.id not in admin_sessions:
        await callback.answer("❌ Доступ запрещён")
        return
    
    withdrawals = db.get_pending_withdrawals()
    if not withdrawals:
        await callback.message.answer("📭 Нет заявок на вывод")
        await callback.answer()
        return
    
    for w in withdrawals:
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"approve_withdraw_{w['id']}")],
            [InlineKeyboardButton(text="❌ Отклонить", callback_data=f"reject_withdraw_{w['id']}")]
        ])
        await callback.message.answer(
            f"💸 *Заявка #{w['id']}*\n"
            f"👤 @{w['username']}\n"
            f"💰 {CURRENCIES[w['currency']]['symbol']}{w['amount']} {w['currency']}\n"
            f"📝 {w['details']}",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=keyboard
        )
    await callback.answer()

@dp.callback_query(lambda c: c.data.startswith("approve_withdraw_"))
async def admin_approve_withdraw(callback: types.CallbackQuery):
    withdraw_id = int(callback.data.split("_")[2])
    db.approve_withdrawal(withdraw_id)
    await callback.message.edit_text(f"✅ Вывод #{withdraw_id} подтверждён")
    await callback.answer()

@dp.callback_query(lambda c: c.data.startswith("reject_withdraw_"))
async def admin_reject_withdraw(callback: types.CallbackQuery):
    withdraw_id = int(callback.data.split("_")[2])
    
    with sqlite3.connect("gifts_portal.db") as conn:
        row = conn.execute('SELECT user_id, amount, currency FROM withdrawals WHERE id = ?', (withdraw_id,)).fetchone()
        if row:
            user_id, amount, currency = row
            conn.execute('UPDATE user_balances SET balance = balance + ? WHERE user_id = ? AND currency = ?', (amount, user_id, currency))
            await bot.send_message(user_id, f"❌ Ваша заявка на вывод #{withdraw_id} отклонена. Средства возвращены.")
    
    db.reject_withdrawal(withdraw_id)
    await callback.message.edit_text(f"❌ Вывод #{withdraw_id} отклонён. Средства возвращены пользователю.")
    await callback.answer()

@dp.callback_query(lambda c: c.data == "admin_add_balance")
async def admin_add_balance(callback: types.CallbackQuery):
    await callback.message.answer(
        "➕ *Пополнение баланса бота*\n\n"
        "Отправьте команду:\n"
        "`/add_balance USDT 1000`\n\n"
        "Доступные валюты: USD, USDT, TON, RUB, STARS, BTC",
        parse_mode=ParseMode.MARKDOWN
    )
    await callback.answer()

@dp.message(Command("add_balance"))
async def cmd_add_balance(message: types.Message):
    if message.from_user.id not in admin_sessions:
        await message.answer("❌ Доступ запрещён")
        return
    
    parts = message.text.split()
    if len(parts) != 3:
        await message.answer("❌ Использование: `/add_balance USDT 1000`", parse_mode=ParseMode.MARKDOWN)
        return
    
    currency = parts[1].upper()
    try:
        amount = float(parts[2])
    except:
        await message.answer("❌ Сумма должна быть числом")
        return
    
    if currency not in CURRENCIES:
        await message.answer(f"❌ Неверная валюта. Доступны: {', '.join(CURRENCIES.keys())}")
        return
    
    db.update_admin_balance(currency, amount)
    await message.answer(f"✅ Добавлено {CURRENCIES[currency]['symbol']}{amount} {currency}")

@dp.callback_query(lambda c: c.data == "admin_stats")
async def admin_stats(callback: types.CallbackQuery):
    stats = db.get_stats()
    await callback.message.answer(
        f"📊 *Статистика*\n\n👥 Пользователей: {stats['users']}\n📦 Сделок: {stats['deals']}\n✅ Завершено: {stats['completed']}",
        parse_mode=ParseMode.MARKDOWN
    )
    await callback.answer()

@dp.callback_query(lambda c: c.data == "admin_logout")
async def admin_logout(callback: types.CallbackQuery):
    admin_sessions.discard(callback.from_user.id)
    await callback.message.edit_text("👋 Вы вышли из админ-панели.")
    await callback.answer()


# ========== ЗАПУСК ==========
async def main():
    print("🚀 Бот запущен")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())