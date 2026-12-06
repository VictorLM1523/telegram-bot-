"""
Telegram-бот сбора и анализа обратной связи для малого бизнеса.
Команды клиента: /start, /skip
Команды администратора: /stats, /export
"""


import os
import csv
import io
import sqlite3
import logging
from datetime import datetime, timedelta

import telebot
from telebot import types
from dotenv import load_dotenv


load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_IDS = {
    int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()
}
DB_PATH = os.getenv("DB_PATH", "feedback.db")

if not BOT_TOKEN:
    raise SystemExit("Ошибка: не задан BOT_TOKEN. Создайте файл .env (см. .env.example).")
if not ADMIN_IDS:
    logging.warning("ADMIN_IDS пуст — команды /stats и /export будут недоступны.")


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger(__name__)


bot = telebot.TeleBot(BOT_TOKEN)

CATEGORIES = ["Сервис", "Качество", "Цена", "Скорость", "Атмосфера"]
MAX_COMMENT_LEN = 500


state: dict[int, dict] = {}


def init_db() -> None:
    """Создаёт таблицу feedback, если её нет."""
    with sqlite3.connect(DB_PATH) as con:
        con.execute("""
        CREATE TABLE IF NOT EXISTS feedback (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id     INTEGER NOT NULL,
            username    TEXT,
            rating      INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
            category    TEXT    NOT NULL,
            comment     TEXT,
            created_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
        )
        """)
        con.execute("CREATE INDEX IF NOT EXISTS idx_created_at ON feedback(created_at)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_user_id ON feedback(user_id)")


def has_recent_feedback(user_id: int) -> bool:
    """Проверяет, оставлял ли пользователь отзыв за последние 24 часа (антиспам)."""
    with sqlite3.connect(DB_PATH) as con:
        row = con.execute(
            "SELECT COUNT(*) FROM feedback "
            "WHERE user_id = ? AND created_at >= datetime('now', '-1 day', 'localtime')",
            (user_id,),
        ).fetchone()
        return row[0] > 0


def save_feedback(user_id: int, username: str, rating: int, category: str, comment: str | None) -> None:
    """Сохраняет отзыв в БД."""
    with sqlite3.connect(DB_PATH) as con:
        con.execute(
            "INSERT INTO feedback(user_id, username, rating, category, comment) VALUES (?,?,?,?,?)",
            (user_id, username, rating, category, comment),
        )
    log.info("Сохранён отзыв: user_id=%s, rating=%s, category=%s", user_id, rating, category)


@bot.message_handler(commands=["start"])
def cmd_start(msg: types.Message) -> None:
    user_id = msg.from_user.id

    if has_recent_feedback(user_id):
        bot.send_message(
            msg.chat.id,
            "Вы уже оставляли отзыв за последние 24 часа. Спасибо! "
            "Попробуйте снова завтра.",
        )
        return

    state[user_id] = {"step": "rating"}

    kb = types.InlineKeyboardMarkup(row_width=5)
    kb.add(*[types.InlineKeyboardButton(str(i), callback_data=f"rate:{i}") for i in range(1, 6)])

    bot.send_message(
        msg.chat.id,
        "Здравствуйте! Помогите нам стать лучше — оцените, пожалуйста, от 1 до 5:",
        reply_markup=kb,
    )


@bot.callback_query_handler(func=lambda c: c.data.startswith("rate:"))
def on_rate(call: types.CallbackQuery) -> None:
    rating = int(call.data.split(":")[1])
    state[call.from_user.id] = {"step": "category", "rating": rating}

    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(*[types.InlineKeyboardButton(c, callback_data=f"cat:{c}") for c in CATEGORIES])

    bot.edit_message_text(
        f"Оценка: {rating}★. Что больше всего повлияло?",
        call.message.chat.id,
        call.message.message_id,
        reply_markup=kb,
    )
    bot.answer_callback_query(call.id)


@bot.callback_query_handler(func=lambda c: c.data.startswith("cat:"))
def on_category(call: types.CallbackQuery) -> None:
    category = call.data.split(":", 1)[1]
    s = state.get(call.from_user.id, {})
    if "rating" not in s:
        bot.answer_callback_query(call.id, "Начните заново: /start")
        return

    s["category"] = category
    s["step"] = "comment"
    state[call.from_user.id] = s

    bot.edit_message_text(
        "Спасибо! Коротко опишите, что понравилось или что улучшить "
        "(или отправьте /skip, чтобы пропустить):",
        call.message.chat.id,
        call.message.message_id,
    )
    bot.answer_callback_query(call.id)


@bot.message_handler(commands=["skip"])
def cmd_skip(msg: types.Message) -> None:
    """Пропустить комментарий."""
    s = state.get(msg.from_user.id, {})
    if s.get("step") != "comment":
        bot.send_message(msg.chat.id, "Сейчас нечего пропускать. Начните заново: /start")
        return
    _finish(msg, comment=None)


@bot.message_handler(func=lambda m: state.get(m.from_user.id, {}).get("step") == "comment")
def on_comment(msg: types.Message) -> None:
    """Принимает комментарий клиента."""
    comment = (msg.text or "").strip()[:MAX_COMMENT_LEN]
    _finish(msg, comment=comment or None)


def _finish(msg: types.Message, comment: str | None) -> None:
    """Завершает сценарий: сохраняет отзыв и благодарит."""
    user_id = msg.from_user.id
    s = state.get(user_id)

    if not s or "rating" not in s or "category" not in s:
        bot.send_message(msg.chat.id, "Начните заново: /start")
        return

    save_feedback(
        user_id=user_id,
        username=msg.from_user.username or "",
        rating=s["rating"],
        category=s["category"],
        comment=comment,
    )
    state.pop(user_id, None)

    bot.send_message(
        msg.chat.id,
        "Спасибо! Ваш отзыв сохранён. /start — оставить ещё один.",
    )



def _is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


@bot.message_handler(commands=["stats"])
def cmd_stats(msg: types.Message) -> None:
    if not _is_admin(msg.from_user.id):
        bot.send_message(msg.chat.id, "Команда доступна только администратору.")
        return

    with sqlite3.connect(DB_PATH) as con:
        total = con.execute("SELECT COUNT(*) FROM feedback").fetchone()[0]
        if total == 0:
            bot.send_message(msg.chat.id, "Пока нет отзывов.")
            return

        avg = con.execute("SELECT ROUND(AVG(rating), 2) FROM feedback").fetchone()[0]
        negatives = con.execute("SELECT COUNT(*) FROM feedback WHERE rating <= 2").fetchone()[0]
        positives = con.execute("SELECT COUNT(*) FROM feedback WHERE rating >= 4").fetchone()[0]

        last7 = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
        week = con.execute(
            "SELECT COUNT(*) FROM feedback WHERE created_at >= ?", (last7,)
        ).fetchone()[0]

        top_neg = con.execute("""
            SELECT category, COUNT(*) AS c FROM feedback
            WHERE rating <= 2 GROUP BY category ORDER BY c DESC LIMIT 3
        """).fetchall()

        top_pos = con.execute("""
            SELECT category, COUNT(*) AS c FROM feedback
            WHERE rating >= 4 GROUP BY category ORDER BY c DESC LIMIT 3
        """).fetchall()

    neg_share = round(negatives / total * 100, 1)

    text = (
        f"📊 <b>Сводка обратной связи</b>\n\n"
        f"Всего отзывов: <b>{total}</b>\n"
        f"За последние 7 дней: <b>{week}</b>\n"
        f"Средняя оценка: <b>{avg}</b>\n"
        f"Негатив (1–2★): <b>{negatives}</b> ({neg_share}%)\n"
        f"Позитив (4–5★): <b>{positives}</b>\n\n"
        f"🔴 Топ жалоб:\n" +
        ("\n".join(f"  • {c} — {n}" for c, n in top_neg) if top_neg else "  — нет данных") +
        f"\n\n🟢 Топ похвал:\n" +
        ("\n".join(f"  • {c} — {n}" for c, n in top_pos) if top_pos else "  — нет данных")
    )
    bot.send_message(msg.chat.id, text, parse_mode="HTML")


@bot.message_handler(commands=["export"])
def cmd_export(msg: types.Message) -> None:
    if not _is_admin(msg.from_user.id):
        bot.send_message(msg.chat.id, "Команда доступна только администратору.")
        return

    with sqlite3.connect(DB_PATH) as con:
        rows = con.execute(
            "SELECT id, user_id, username, rating, category, comment, created_at "
            "FROM feedback ORDER BY created_at"
        ).fetchall()

    if not rows:
        bot.send_message(msg.chat.id, "Пока нет отзывов для выгрузки.")
        return

    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";", lineterminator="\n")
    writer.writerow(["id", "user_id", "username", "rating", "category", "comment", "created_at"])
    writer.writerows(rows)

    data = buf.getvalue().encode("utf-8-sig")  # BOM для корректного открытия в Excel
    filename = f"feedback_{datetime.now():%Y%m%d_%H%M}.csv"

    bot.send_document(
        msg.chat.id,
        document=(filename, data),
        caption=f"Выгрузка отзывов: {len(rows)} записей.",
    )


if __name__ == "__main__":
    init_db()
    log.info("Бот запущен. БД: %s. Админы: %s", DB_PATH, ADMIN_IDS)
    try:
        bot.infinity_polling(skip_pending=True)
    except KeyboardInterrupt:
        log.info("Остановка по Ctrl+C.")