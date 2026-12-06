"""
Офлайн-анализ отзывов из feedback.db.
Запуск: python analysis.py
Выводит сводку в консоль и сохраняет CSV для Looker Studio / Excel.
"""

import csv
import sqlite3
from datetime import datetime, timedelta

DB_PATH = "feedback.db"


def report() -> None:
    with sqlite3.connect(DB_PATH) as con:
        cur = con.cursor()

        total = cur.execute("SELECT COUNT(*) FROM feedback").fetchone()[0]
        if total == 0:
            print("Нет данных. Сначала соберите отзывы через бота.")
            return

        avg = cur.execute("SELECT ROUND(AVG(rating), 2) FROM feedback").fetchone()[0]
        last7 = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
        week = cur.execute(
            "SELECT COUNT(*) FROM feedback WHERE created_at >= ?", (last7,)
        ).fetchone()[0]

        print("=" * 50)
        print("СВОДКА ОБРАТНОЙ СВЯЗИ")
        print("=" * 50)
        print(f"Всего отзывов:         {total}")
        print(f"За последние 7 дней:   {week}")
        print(f"Средняя оценка:        {avg}")

        print("\nРаспределение оценок:")
        for r, n in cur.execute(
            "SELECT rating, COUNT(*) FROM feedback GROUP BY rating ORDER BY rating"
        ):
            bar = "█" * n
            print(f"  {r}★  {n:3d}  {bar}")

        print("\nТоп тем по негативу (1–2★):")
        for cat, n in cur.execute(
            "SELECT category, COUNT(*) c FROM feedback WHERE rating <= 2 "
            "GROUP BY category ORDER BY c DESC LIMIT 5"
        ):
            print(f"  {cat}: {n}")

        print("\nТоп тем по позитиву (4–5★):")
        for cat, n in cur.execute(
            "SELECT category, COUNT(*) c FROM feedback WHERE rating >= 4 "
            "GROUP BY category ORDER BY c DESC LIMIT 5"
        ):
            print(f"  {cat}: {n}")

        print("\nДинамика по дням:")
        for d, c, a in cur.execute("""
            SELECT DATE(created_at) d, COUNT(*), ROUND(AVG(rating), 2)
            FROM feedback GROUP BY d ORDER BY d
        """):
            print(f"  {d}: {c:3d} отзывов, средняя {a}")

        # Экспорт для Looker Studio / Excel
        out_name = f"report_{datetime.now():%Y%m%d_%H%M}.csv"
        rows = cur.execute(
            "SELECT id, rating, category, comment, created_at FROM feedback ORDER BY created_at"
        ).fetchall()
        with open(out_name, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(["id", "rating", "category", "comment", "created_at"])
            w.writerows(rows)

        print("\n" + "=" * 50)
        print(f"CSV сохранён: {out_name}")


if __name__ == "__main__":
    report()