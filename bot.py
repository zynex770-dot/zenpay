
import os
import logging
import asyncpg

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LabeledPrice
)
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    PreCheckoutQueryHandler,
    MessageHandler,
    ContextTypes,
    filters
)

# =========================
# ZENPAY CONFIGURATION
# =========================

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
DATABASE_URL = os.getenv("DATABASE_URL")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("ZENPAY")

db = None

# Test prices in Telegram Stars (XTR)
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


# =========================
# DATABASE
# =========================

async def init_db(app):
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

    logger.info("ZENPAY DATABASE CONNECTED")


async def close_db(app):
    global db

    if db:
        await db.close()


# =========================
# MAIN MENU
# =========================

def main_menu():

    keyboard = [
        [
            InlineKeyboardButton(
                "🎮 Game Donat",
                callback_data="games"
            )
        ],
        [
            InlineKeyboardButton(
                "⭐ Telegram Stars",
                callback_data="stars"
            )
        ],
        [
            InlineKeyboardButton(
                "👑 Telegram Premium",
                callback_data="premium"
            )
        ],
        [
            InlineKeyboardButton(
                "📦 My Orders",
                callback_data="myorders"
            )
        ],
        [
            InlineKeyboardButton(
                "☎️ Support",
                callback_data="support"
            )
        ]
    ]

    return InlineKeyboardMarkup(keyboard)


# =========================
# START COMMAND
# =========================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):

    user = update.effective_user

    text = (
        "💙 ZENPAY SHOP\n"
        "━━━━━━━━━━━━━━━━\n\n"
        f"Hello, {user.first_name}!\n\n"
        "Welcome to ZENPAY.\n"
        "Choose your digital service below:"
    )

    await update.message.reply_text(
        text,
        reply_markup=main_menu()
    )


# =========================
# CATEGORY HANDLER
# =========================

async def category(update: Update, context: ContextTypes.DEFAULT_TYPE):

    query = update.callback_query
    await query.answer()

    section = query.data

    if section == "myorders":

        rows = await db.fetch(
            """
            SELECT id, product, amount, status
            FROM orders
            WHERE user_id=$1
            ORDER BY id DESC
            LIMIT 10
            """,
            query.from_user.id
        )

        if not rows:
            await query.message.reply_text(
                "📦 You have no orders yet."
            )
            return

        text = "📦 YOUR ORDERS\n\n"

        for row in rows:
            text += (
                f"Order #{row['id']}\n"
                f"Product: {row['product']}\n"
                f"Price: ⭐ {row['amount']}\n"
                f"Status: {row['status']}\n\n"
            )

        await query.message.reply_text(text)
        return

    if section == "support":

        await query.message.reply_text(
            "☎️ ZENPAY SUPPORT\n\n"
            "Please contact the administrator."
        )
        return

    items = [
        (key, value)
        for key, value in PRODUCTS.items()
        if value[2] == section
    ]

    keyboard = []

    for key, product in items:

        name, price, _ = product

        keyboard.append([
            InlineKeyboardButton(
                f"{name} — ⭐ {price}",
                callback_data=f"buy:{key}"
            )
        ])

    keyboard.append([
        InlineKeyboardButton(
            "⬅️ Back",
            callback_data="home"
        )
    ])

    await query.message.reply_text(
        "💙 ZENPAY CATALOG\n\nChoose your product:",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


# =========================
# PRODUCT PURCHASE
# =========================

async def buy(update: Update, context: ContextTypes.DEFAULT_TYPE):

    query = update.callback_query
    await query.answer()

    product_id = query.data.split(":")[1]

    product = PRODUCTS.get(product_id)

    if not product:
        await query.message.reply_text(
            "Product not found."
        )
        return

    name, price, _ = product

    await context.bot.send_invoice(
        chat_id=query.from_user.id,
        title=name,
        description=f"ZENPAY order: {name}",
        payload=product_id,
        provider_token="",
        currency="XTR",
        prices=[
            LabeledPrice(name, price)
        ]
    )


# =========================
# PAYMENT VERIFICATION
# =========================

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

    expected_name, expected_price, _ = product

    if (
        query.currency != "XTR"
        or query.total_amount != expected_price
    ):
        await query.answer(
            ok=False,
            error_message="Invalid payment amount."
        )
        return

    await query.answer(ok=True)


# =========================
# SUCCESSFUL PAYMENT
# =========================

async def successful_payment(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    payment = update.message.successful_payment
    user = update.effective_user

    product = PRODUCTS.get(payment.invoice_payload)

    if not product:
        await update.message.reply_text(
            "Payment received. Contact support."
        )
        return

    name, price, _ = product

    await db.execute(
        """
        INSERT INTO orders
        (
            user_id,
            username,
            product,
            amount,
            currency,
            charge_id
        )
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
        "✅ PAYMENT SUCCESSFUL!\n\n"
        f"Product: {name}\n"
        f"Paid: ⭐ {payment.total_amount}\n\n"
        "Your order has been received.\n"
        "Our administrator will process it."
    )

    if ADMIN_ID:

        await context.bot.send_message(
            ADMIN_ID,
            "🛒 NEW ZENPAY ORDER\n\n"
            f"User: {user.full_name}\n"
            f"User ID: {user.id}\n"
            f"Product: {name}\n"
            f"Amount: ⭐ {payment.total_amount}\n"
            "Status: PAID / WAITING"
        )


# =========================
# ADMIN COMMAND
# =========================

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
        FROM orders
        ORDER BY id DESC
        LIMIT 20
        """
    )

    if not rows:
        await update.message.reply_text(
            "No orders yet."
        )
        return

    text = "📊 ZENPAY ADMIN PANEL\n\n"

    for row in rows:

        text += (
            f"#{row['id']}\n"
            f"User: {row['user_id']}\n"
            f"Product: {row['product']}\n"
            f"Price: ⭐ {row['amount']}\n"
            f"Status: {row['status']}\n\n"
        )

    await update.message.reply_text(text)


# =========================
# BACK TO HOME
# =========================

async def home(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    query = update.callback_query
    await query.answer()

    await query.message.reply_text(
        "💙 ZENPAY MAIN MENU",
        reply_markup=main_menu()
    )


# =========================
# APPLICATION
# =========================

def main():

    if not TOKEN or not DATABASE_URL:
        raise RuntimeError(
            "BOT_TOKEN and DATABASE_URL are required."
        )

    app = (
        Application.builder()
        .token(TOKEN)
        .post_init(init_db)
        .post_shutdown(close_db)
        .build()
    )

    app.add_handler(
        CommandHandler("start", start)
    )

    app.add_handler(
        CommandHandler("orders", admin_orders)
    )

    app.add_handler(
        CallbackQueryHandler(
            home,
            pattern="^home$"
        )
    )

    app.add_handler(
        CallbackQueryHandler(
            category,
            pattern="^(games|stars|premium|myorders|support)$"
        )
    )

    app.add_handler(
        CallbackQueryHandler(
            buy,
            pattern="^buy:"
        )
    )

    app.add_handler(
        PreCheckoutQueryHandler(precheckout)
    )

    app.add_handler(
        MessageHandler(
            filters.SUCCESSFUL_PAYMENT,
            successful_payment
        )
    )

    logger.info("ZENPAY BOT STARTING...")

    app.run_polling()


if __name__ == "__main__":
    main()
