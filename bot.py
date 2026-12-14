
import os
import hmac
import logging
import asyncpg
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, HTTPException
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    LabeledPrice
)
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    PreCheckoutQueryHandler, MessageHandler,
    ContextTypes, filters
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("ZENPAY")

TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
DATABASE_URL = os.environ["DATABASE_URL"]
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")
BASE_URL = os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")

PRODUCTS = {
    "ff100": ("Free Fire - 100 Diamonds", 30, "games"),
    "ff310": ("Free Fire - 310 Diamonds", 85, "games"),
    "pubg60": ("PUBG Mobile - 60 UC", 35, "games"),
    "pubg325": ("PUBG Mobile - 325 UC", 170, "games"),
    "stars50": ("Telegram - 50 Stars", 40, "stars"),
    "stars100": ("Telegram - 100 Stars", 75, "stars"),
    "stars250": ("Telegram - 250 Stars", 180, "stars"),
    "premium3": ("Telegram Premium - 3 months", 500, "premium"),
    "premium6": ("Telegram Premium - 6 months", 900, "premium"),
    "premium12": ("Telegram Premium - 12 months", 1600, "premium"),
}

db = None
bot_app = None


async def init_database():
    global db
    db = await asyncpg.create_pool(DATABASE_URL)

    async with db.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                id BIGSERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                username TEXT,
                product TEXT NOT NULL,
                amount INTEGER NOT NULL,
                currency TEXT NOT NULL,
                charge_id TEXT UNIQUE NOT NULL,
                status TEXT DEFAULT 'PAID',
                created_at TIMESTAMP DEFAULT NOW()
            )
        """)


def main_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🎮 Game Donat", callback_data="games")],
        [InlineKeyboardButton("⭐ Telegram Stars", callback_data="stars")],
        [InlineKeyboardButton("👑 Telegram Premium", callback_data="premium")],
        [InlineKeyboardButton("📦 My Orders", callback_data="myorders")],
        [InlineKeyboardButton("☎️ Support", callback_data="support")]
    ])


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "💙 ZENPAY SHOP\n"
        "━━━━━━━━━━━━━━\n"
        "Welcome to ZENPAY!\n\n"
        "Choose your service:",
        reply_markup=main_menu()
    )


async def category(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    section = query.data

    if section == "myorders":
        rows = await db.fetch(
            """
            SELECT id, product, amount, status
            FROM orders WHERE user_id=$1
            ORDER BY id DESC LIMIT 10
            """,
            query.from_user.id
        )

        if not rows:
            await query.message.reply_text("You have no orders yet.")
            return

        text = "📦 YOUR ORDERS\n\n"
        for row in rows:
            text += (
                f"Order #{row['id']}\n"
                f"{row['product']}\n"
                f"⭐ {row['amount']} | {row['status']}\n\n"
            )

        await query.message.reply_text(text)
        return

    if section == "support":
        await query.message.reply_text(
            "☎️ ZENPAY SUPPORT\n"
            "Contact the shop administrator for assistance."
        )
        return

    items = [
        (key, value) for key, value in PRODUCTS.items()
        if value[2] == section
    ]

    keyboard = []

    for key, (name, price, _) in items:
        keyboard.append([
            InlineKeyboardButton(
                f"{name} — ⭐ {price}",
                callback_data=f"buy:{key}"
            )
        ])

    keyboard.append([
        InlineKeyboardButton("⬅️ Back", callback_data="home")
    ])

    await query.message.reply_text(
        "💙 Choose a product:",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def home(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.message.reply_text(
        "💙 ZENPAY MAIN MENU",
        reply_markup=main_menu()
    )


async def buy(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    product_id = query.data.split(":", 1)[1]
    product = PRODUCTS.get(product_id)

    if not product:
        await query.message.reply_text("Product unavailable.")
        return

    name, price, _ = product

    await context.bot.send_invoice(
        chat_id=query.from_user.id,
        title=name,
        description=f"ZENPAY order: {name}",
        payload=product_id,
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(name, price)]
    )


async def precheckout(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    query = update.pre_checkout_query
    product = PRODUCTS.get(query.invoice_payload)

    if not product:
        await query.answer(
            ok=False,
            error_message="Product unavailable."
        )
        return

    _, expected_price, _ = product

    if query.currency != "XTR" or query.total_amount != expected_price:
        await query.answer(
            ok=False,
            error_message="Invalid payment amount."
        )
        return

    await query.answer(ok=True)


async def successful_payment(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    payment = update.message.successful_payment
    user = update.effective_user

    product = PRODUCTS.get(payment.invoice_payload)

    if not product:
        await update.message.reply_text(
            "Payment received. Please contact support."
        )
        return

    name, price, _ = product

    result = await db.execute(
        """
        INSERT INTO orders
        (user_id, username, product, amount, currency, charge_id)
        VALUES ($1, $2, $3, $4, $5, $6)
        ON CONFLICT (charge_id) DO NOTHING
        """,
        user.id,
        user.username or "",
        name,
        payment.total_amount,
        payment.currency,
        payment.telegram_payment_charge_id
    )

    await update.message.reply_text(
        "✅ PAYMENT RECEIVED!\n\n"
        f"Product: {name}\n"
        f"Paid: ⭐ {payment.total_amount}\n\n"
        "Your order is waiting for administrator processing."
    )

    if ADMIN_ID and result != "INSERT 0 0":
        await context.bot.send_message(
            ADMIN_ID,
            "🛒 NEW ZENPAY ORDER\n\n"
            f"User: {user.full_name}\n"
            f"User ID: {user.id}\n"
            f"Product: {name}\n"
            f"Amount: ⭐ {payment.total_amount}\n"
            "Status: PAID / WAITING"
        )


async def admin_orders(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    if not ADMIN_ID or update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("Access denied.")
        return

    rows = await db.fetch(
        """
        SELECT id, user_id, product, amount, status
        FROM orders ORDER BY id DESC LIMIT 20
        """
    )

    if not rows:
        await update.message.reply_text("No orders yet.")
        return

    text = "📊 ZENPAY ADMIN ORDERS\n\n"

    for row in rows:
        text += (
            f"#{row['id']} | User: {row['user_id']}\n"
            f"{row['product']}\n"
            f"⭐ {row['amount']} | {row['status']}\n\n"
        )

    await update.message.reply_text(text)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global bot_app

    if not BASE_URL:
        raise RuntimeError("RENDER_EXTERNAL_URL is missing")

    await init_database()

    bot_app = Application.builder().token(TOKEN).build()

    bot_app.add_handler(CommandHandler("start", start))
    bot_app.add_handler(CommandHandler("orders", admin_orders))
    bot_app.add_handler(CallbackQueryHandler(home, pattern="^home$"))
    bot_app.add_handler(
        CallbackQueryHandler(
            category,
            pattern="^(games|stars|premium|myorders|support)$"
        )
    )
    bot_app.add_handler(
        CallbackQueryHandler(buy, pattern="^buy:")
    )
    bot_app.add_handler(PreCheckoutQueryHandler(precheckout))
    bot_app.add_handler(
        MessageHandler(filters.SUCCESSFUL_PAYMENT, successful_payment)
    )

    await bot_app.initialize()
    await bot_app.start()

    await bot_app.bot.set_webhook(
        url=f"{BASE_URL}/telegram/webhook",
        secret_token=WEBHOOK_SECRET or None,
        allowed_updates=Update.ALL_TYPES
    )

    logger.info("ZENPAY webhook started")

    try:
        yield
    finally:
        await bot_app.bot.delete_webhook()
        await bot_app.stop()
        await bot_app.shutdown()
        await db.close()


app = FastAPI(lifespan=lifespan)


@app.get("/")
async def health():
    return {"status": "ZENPAY online"}


@app.post("/telegram/webhook")
async def telegram_webhook(request: Request):
    if WEBHOOK_SECRET:
        supplied = request.headers.get(
            "X-Telegram-Bot-Api-Secret-Token", ""
        )
        if not hmac.compare_digest(supplied, WEBHOOK_SECRET):
            raise HTTPException(status_code=403, detail="Forbidden")

    data = await request.json()
    update = Update.de_json(data, bot_app.bot)
    await bot_app.process_update(update)

    return {"ok": True}
