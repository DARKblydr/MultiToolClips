"""Заказы бота: SQLite без внешних зависимостей.

Схема простая: один заказ — одна покупка. Статусы:

* ``pending``  — счёт выставлен, ждём перевод USDT;
* ``paid``     — перевод найден, ключ выпущен и отправлен;
* ``cancelled``— заказ отменён покупателем или истёк.
"""

import sqlite3
import threading
import time
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parent / "orders.sqlite3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    username TEXT NOT NULL DEFAULT '',
    amount_micro INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    key TEXT NOT NULL DEFAULT '',
    txid TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    paid_at REAL
);
CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id, status);
CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status);
CREATE UNIQUE INDEX IF NOT EXISTS idx_orders_txid ON orders(txid)
    WHERE txid <> '' AND status = 'paid';
"""


class Store:
    """Хранилище заказов; потокобезопасно за счёт отдельного соединения."""

    def __init__(self, path=None):
        self.path = Path(path) if path else DEFAULT_DB
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(str(self.path), timeout=10,
                                    check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self):
        self.conn.close()

    # -- создание и поиск ---------------------------------------------------

    def create_order(self, user_id, username, amount_micro):
        now = time.time()
        with self._lock:
            cur = self.conn.execute(
            "INSERT INTO orders(user_id, username, amount_micro, status, created_at)"
            " VALUES (?, ?, ?, 'pending', ?)",
                (user_id, username or "", int(amount_micro), now),
            )
            self.conn.commit()
            order_id = cur.lastrowid
        return self.get(order_id)

    def get(self, order_id):
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM orders WHERE id = ?", (int(order_id),)
            ).fetchone()
        return dict(row) if row else None

    def open_order(self, user_id):
        """Незавершённый заказ пользователя, если он есть."""
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM orders WHERE user_id = ? AND status = 'pending'"
                " ORDER BY id DESC LIMIT 1",
                (int(user_id),),
            ).fetchone()
        return dict(row) if row else None

    def user_orders(self, user_id, limit=10):
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM orders WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                (int(user_id), int(limit)),
            ).fetchall()
        return [dict(r) for r in rows]

    def used_txids(self):
        """Уже принятые платежи, чтобы не закрыть ими второй заказ."""
        with self._lock:
            rows = self.conn.execute(
                "SELECT txid FROM orders WHERE txid != ''"
            ).fetchall()
        return {str(row["txid"]) for row in rows}

    def pending_orders(self):
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM orders WHERE status = 'pending' ORDER BY id"
            ).fetchall()
        return [dict(r) for r in rows]

    def all_orders(self, limit=20):
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM orders ORDER BY id DESC LIMIT ?", (int(limit),)
            ).fetchall()
        return [dict(r) for r in rows]


    def txid_used(self, txid):
        """Уже закрыт ли этим переводом другой заказ."""
        if not txid:
            return False
        with self._lock:
            row = self.conn.execute(
                "SELECT id FROM orders WHERE txid = ? AND status = 'paid'",
                (str(txid),),
            ).fetchone()
        return row is not None

    # -- статусы ------------------------------------------------------------

    def mark_paid(self, order_id, key, txid):
        with self._lock:
            try:
                self.conn.execute(
                    "UPDATE orders SET status = 'paid', key = ?, txid = ?,"
                    " paid_at = ? WHERE id = ? AND status = 'pending'",
                    (key, txid or "", time.time(), int(order_id)),
                )
                self.conn.commit()
            except sqlite3.IntegrityError:
                # Этот txid уже закрыл другой заказ — не выдаём второй ключ.
                self.conn.rollback()
        return self.get(order_id)

    def cancel(self, order_id):
        with self._lock:
            self.conn.execute(
                "UPDATE orders SET status = 'cancelled'"
                " WHERE id = ? AND status = 'pending'",
                (int(order_id),),
            )
            self.conn.commit()
        return self.get(order_id)
