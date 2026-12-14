"""Telegram-бот продажи BRUT: заказ, оплата USDT TRC20, выдача ключа.

Запуск:  python bot/main.py --check   (проверка токена)
         python bot/main.py           (рабочий режим)

Без внешних библиотек: long polling поверх urllib. Секреты — в
``bot/config.json``; приватный ключ выпуска ключей не читается ботом напрямую,
а берется инструментом ``tools/make_license.py`` на этой же машине.
"""

import argparse
import json
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bot import license_issue, store, usdt  # noqa: E402

CONFIG_PATH = Path(__file__).resolve().parent / "config.json"
API = "https://api.telegram.org/bot{token}/{method}"
POLL_TIMEOUT = 25


# --- конфигурация -----------------------------------------------------------


def load_config(path=None):
    path = Path(path) if path else CONFIG_PATH
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("config.json должен содержать объект")
    return data


def save_config(data, path=None):
    path = Path(path) if path else CONFIG_PATH
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


# --- Telegram API -----------------------------------------------------------


class Telegram:
    """Минимальный клиент Bot API."""

    def __init__(self, token):
        self.token = token

    def call(self, method, **params):
        url = API.format(token=self.token, method=method)
        payload = json.dumps(params).encode("utf-8")
        request = urllib.request.Request(
            url, data=payload,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=40) as response:
            data = json.loads(response.read().decode("utf-8"))
        if not data.get("ok"):
            raise RuntimeError(f"{method}: {data.get('description', 'ошибка')}")
        return data.get("result")

    def send(self, chat_id, text, keyboard=None):
        params = {"chat_id": chat_id, "text": text, "parse_mode": "HTML",
                  "disable_web_page_preview": True}
        if keyboard:
            params["reply_markup"] = {"inline_keyboard": keyboard}
        return self.call("sendMessage", **params)

    def edit(self, chat_id, message_id, text, keyboard=None):
        params = {"chat_id": chat_id, "message_id": message_id, "text": text,
                  "parse_mode": "HTML", "disable_web_page_preview": True}
        if keyboard:
            params["reply_markup"] = {"inline_keyboard": keyboard}
        return self.call("editMessageText", **params)

    def answer(self, callback_id, text=""):
        return self.call("answerCallbackQuery", callback_query_id=callback_id,
                         text=text)


# --- тексты -----------------------------------------------------------------


def product_text(cfg):
    price = usdt.micro_to_usdt(usdt.usdt_to_micro(cfg.get("price_usdt", 0)))
    return (
        f"<b>{cfg.get('product_name', 'BRUT')}</b>\n\n"
        "• Нарезка видео на клипы 9:16 с умными таймкодами\n"
        "• Баннер на клипы и на готовое видео\n"
        "• Генератор UI-кита\n"
        "• Подписка PRO: без лимита клипов и без ограничений\n\n"
        f"Цена: <b>{price} USDT</b> за {cfg.get('days', 30)} дней.\n"
        "Оплата: USDT в сети TRC20."
    )


def payment_text(cfg, order):
    amount = usdt.micro_to_usdt(order["amount_micro"])
    wallet = cfg.get("usdt_address") or "—"
    return (
        f"Заказ <b>№{order['id']}</b>\n\n"
        f"Переведите <b>{amount} USDT</b> (сеть TRC20)\n"
        f"на адрес:\n<code>{wallet}</code>\n\n"
        "Сумму переводите <b>точно</b>, до последней цифры: по ней бот "
        "найдет ваш платеж.\n\n"
        "После перевода нажмите «Я оплатил». Ключ придет автоматически, "
        "обычно в течение минуты."
    )



def is_admin(cfg, user):
    """Администратор: по Telegram ID или по username без @."""
    admin_ids = [str(value) for value in (cfg.get("admin_ids") or [])]
    if str(user.get("id")) in admin_ids:
        return True
    username = str(user.get("username") or "").lstrip("@").lower()
    names = [str(name).lstrip("@").lower()
             for name in (cfg.get("admin_usernames") or [])]
    return bool(username) and username in names


def free_text(cfg):
    link = cfg.get("free_download_url") or cfg.get("download_url") or ""
    if not link:
        return ("Бесплатная версия временно недоступна. "
                "Напишите продавцу: /support")
    return (
        "<b>Бесплатная версия</b>\n\n"
        "• до 3 клипов за запуск\n"
        "• без баннера\n"
        "• без UI-кита\n\n"
        "Ключ не нужен: скачайте и запустите.\n"
        f"Скачать: {link}"
    )

# --- заказы -----------------------------------------------------------------


def create_order(cfg, db, user):
    current = db.open_order(user["id"])
    if current:
        return current
    base = usdt.usdt_to_micro(cfg.get("price_usdt", 0))
    order = db.create_order(user["id"], user.get("username", ""), base)
    amount = usdt.unique_amount(base, order["id"])
    # сумма пересчитывается после присвоения id
    db.conn.execute("UPDATE orders SET amount_micro = ? WHERE id = ?",
                    (amount, order["id"]))
    db.conn.commit()
    return db.get(order["id"])


def deliver_order(tg, cfg, db, order, txid=""):
    """Выпускает ключ и отправляет его покупателю."""
    email = order.get("username") or f"tg{order['user_id']}"
    days = int(cfg.get("days", 30))
    try:
        key = license_issue.issue_key(email=email, days=days,
                                      order_id=order["id"])
    except license_issue.IssueError as exc:
        tg.send(order["user_id"], f"Ошибка выпуска ключа: {exc}")
        return False
    link = cfg.get("download_url") or ""
    lines = [
        "Оплата получена. Спасибо!",
        "",
        f"Ключ активации (PRO, {days} дн.):",
        f"<code>{key}</code>",
        "",
        "Как активировать: откройте приложение → «ПОДПИСКА» → вставьте ключ "
        "→ «Ключ». Подписка работает и без интернета.",
    ]
    if link:
        lines += ["", f"Скачать: {link}"]
    try:
        tg.send(order["user_id"], "\n".join(lines))
    except Exception as exc:
        sys.stderr.write(f"[bot] send key order {order['id']}: {exc}\n")
        return False
    db.mark_paid(order["id"], key, txid or order.get("txid", ""))
    return True


def check_order(tg, cfg, db, order, silent=False):
    """Проверяет оплату заказа и выдает ключ, если перевод найден."""
    if not cfg.get("usdt_address"):
        return False
    try:
        items = usdt.fetch_incoming(
            cfg["usdt_address"], cfg.get("trongrid_api_key", "")
        )
    except (urllib.error.URLError, OSError, ValueError) as exc:
        if not silent:
            tg.send(order["user_id"],
                    "Не удалось проверить платеж, попробуйте через минуту.")
        sys.stderr.write(f"[bot] tron check: {exc}\n")
        return False
    txid = usdt.find_payment(items, cfg["usdt_address"],
                             order["amount_micro"], order["created_at"],
                             skip=db.used_txids())
    if not txid:
        return False
    if db.txid_used(txid):
        return False
    return deliver_order(tg, cfg, db, order, txid)


# --- обработчики ------------------------------------------------------------



def _chat_id(callback):
    """Chat id для callback: из сообщения, иначе личка пользователя."""
    message = callback.get("message") or {}
    chat = message.get("chat") or {}
    return chat.get("id") or (callback.get("from") or {}).get("id")

def handle(tg, cfg, db, update):
    callback = update.get("callback_query")
    if callback:
        data = callback.get("data", "")
        user = callback.get("from", {})
        chat_id = _chat_id(callback)
        try:
            tg.answer(callback["id"])
        except Exception:
            pass
        if data == "free":
            tg.send(chat_id, free_text(cfg))
        elif data == "buy":
            order = create_order(cfg, db, user)
            tg.send(chat_id, payment_text(cfg, order),
                    [[{"text": "Я оплатил", "callback_data": f"paid:{order['id']}"}],
                     [{"text": "Отменить", "callback_data":
                       f"cancel:{order['id']}"}]])
        elif data.startswith("paid:"):
            try:
                order_id = int(data.split(":", 1)[1])
            except (IndexError, ValueError):
                return
            order = db.get(order_id)
            if not order:
                tg.send(chat_id, "Заказ не найден.")
                return
            if order["status"] == "paid":
                tg.send(chat_id, "Этот заказ уже оплачен, ключ отправлен.")
                return
            if check_order(tg, cfg, db, order):
                return
            tg.send(chat_id,
                    "Перевод пока не виден. Проверю автоматически в течение "
                    "минуты — ключ придет сам, как только сеть подтвердит оплату.")
        elif data.startswith("cancel:"):
            try:
                order_id = int(data.split(":", 1)[1])
            except (IndexError, ValueError):
                return
            order = db.get(order_id)
            if order and order["status"] == "pending":
                db.cancel(order["id"])
                tg.send(user["id"], "Заказ отменён.")
        return

    message = update.get("message") or {}
    text = (message.get("text") or "").strip()
    user = message.get("from") or {}
    chat_id = (message.get("chat") or {}).get("id")
    if not text or chat_id is None:
        return
    command = text.split()[0].split("@")[0].lower()

    if command == "/start":
        tg.send(chat_id, product_text(cfg),
                [[{"text": "Купить PRO", "callback_data": "buy"}],
                 [{"text": "Скачать бесплатно", "callback_data": "free"}]])
    elif command == "/buy":
        order = create_order(cfg, db, user)
        tg.send(chat_id, payment_text(cfg, order),
                [[{"text": "Я оплатил", "callback_data": f"paid:{order['id']}"}],
                 [{"text": "Отменить", "callback_data":
                   f"cancel:{order['id']}"}]])
    elif command == "/orders":
        orders = db.user_orders(user.get("id", 0))
        if not orders:
            tg.send(chat_id, "Заказов пока нет. /buy — начать покупку.")
            return
        lines = ["Ваши заказы:"]
        for order in orders:
            amount = usdt.micro_to_usdt(order["amount_micro"])
            lines.append(f"№{order['id']} — {amount} USDT — {order['status']}")
        tg.send(chat_id, "\n".join(lines))
    elif command == "/free":
        tg.send(chat_id, free_text(cfg))
    elif command == "/download":
        link = cfg.get("download_url") or ""
        paid = [o for o in db.user_orders(user.get("id", 0), limit=20)
                if o["status"] == "paid"]
        if not paid:
            tg.send(chat_id, "Файл выдаётся после оплаты. /buy — начать покупку.")
            return
        key = next((o["key"] for o in paid if o.get("key")), "")
        lines = []
        if key:
            lines.append(f"Ключ активации:\n<code>{key}</code>")
        if link:
            lines.append(f"Скачать программу: {link}")
        tg.send(chat_id, "\n\n".join(lines) or
                "Ссылка на файл ещё не настроена. Напишите продавцу.")
    elif command in ("/id", "/myid"):
        tg.send(chat_id, f"Ваш Telegram ID: <code>{user.get('id')}</code>")
    elif command == "/help":
        tg.send(chat_id, "Оплата: USDT TRC20 на адрес продавца, точная сумма "
                         "из счёта.\nКлюч приходит в чат автоматически.\n"
                         "Файл: /download после оплаты.\n"
                         "Поддержка: /support")
    elif command == "/support":
        tg.send(chat_id, "Напишите вопрос прямо в этот чат — продавец ответит.")
    elif command.startswith("/admin"):
        if not is_admin(cfg, user):
            tg.send(chat_id, "Команда только для администратора.")
            return
        orders = db.all_orders()
        if not orders:
            tg.send(chat_id, "Заказов нет.")
            return
        lines = ["Последние заказы:"]
        for order in orders:
            amount = usdt.micro_to_usdt(order["amount_micro"])
            lines.append(
                f"№{order['id']} @{order['username'] or order['user_id']} — "
                f"{amount} — {order['status']}"
            )
        lines.append("\n/confirm <id> — выдать вручную\n"
                     "/issue <user_id> <days> — ключ без заказа\n"
                     "/setwallet <адрес> — кошелек USDT\n"
                     "/setprice <USDT> — цена")
        tg.send(chat_id, "\n".join(lines))
    elif command in ("/confirm", "/issue", "/setwallet", "/setprice"):
        if not is_admin(cfg, user):
            tg.send(chat_id, "Команда только для администратора.")
            return
        parts = text.split()
        if command == "/confirm" and len(parts) == 2:
            order = db.get(parts[1])
            if order and order["status"] == "pending":
                deliver_order(tg, cfg, db, order)
            else:
                tg.send(chat_id, "Заказ не найден или уже оплачен.")
        elif command == "/issue" and len(parts) == 3:
            try:
                days = int(parts[2])
                key = license_issue.issue_key(f"tg{parts[1]}", days, 0)
            except (ValueError, license_issue.IssueError) as exc:
                tg.send(chat_id, f"Не вышло: {exc}")
                return
            tg.send(chat_id, f"Ключ для {parts[1]} на {days} дн.:\n"
                             f"<code>{key}</code>")
        elif command == "/setwallet" and len(parts) == 2:
            cfg["usdt_address"] = parts[1]
            save_config(cfg)
            tg.send(chat_id, "Кошелек сохранён.")
        elif command == "/setprice" and len(parts) == 2:
            try:
                cfg["price_usdt"] = float(parts[1].replace(",", "."))
            except ValueError:
                tg.send(chat_id, "Цена должна быть числом.")
                return
            save_config(cfg)
            tg.send(chat_id, "Цена сохранена.")
        else:
            tg.send(chat_id, "Неверные аргументы.")


def poll_loop(tg, cfg, db, stop_event):
    """Фоновый опрос платежей: выдает ключи без нажатия кнопки."""
    while not stop_event.is_set():
        try:
            for order in db.pending_orders():
                if time.time() - order["created_at"] < 30:
                    continue
                try:
                    check_order(tg, cfg, db, order, silent=True)
                except Exception as exc:
                    sys.stderr.write(f"[bot] order {order['id']}: {exc}\n")
        except Exception as exc:
            sys.stderr.write(f"[bot] poll: {exc}\n")
        stop_event.wait(60)


def run(tg, cfg, db):
    stop_event = threading.Event()
    worker = threading.Thread(target=poll_loop, args=(tg, cfg, db, stop_event),
                              daemon=True)
    worker.start()
    offset = 0
    while True:
        try:
            updates = tg.call("getUpdates", offset=offset, timeout=POLL_TIMEOUT)
        except (urllib.error.URLError, OSError) as exc:
            sys.stderr.write(f"[bot] getUpdates: {exc}\n")
            time.sleep(3)
            continue
        for update in updates or []:
            offset = update["update_id"] + 1
            try:
                handle(tg, cfg, db, update)
            except Exception as exc:
                sys.stderr.write(f"[bot] handle: {exc}\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Telegram-бот продажи BRUT")
    parser.add_argument("--check", action="store_true", help="проверить токен")
    parser.add_argument("--once", action="store_true", help="один проход опроса")
    args = parser.parse_args(argv)

    cfg = load_config()
    if not cfg.get("token"):
        raise SystemExit("В bot/config.json не указан token")
    tg = Telegram(cfg["token"])
    if args.check:
        me = tg.call("getMe")
        print(f"Бот: @{me.get('username')} ({me.get('first_name')})")
        print("Кошелек:", cfg.get("usdt_address") or "не задан")
        print("Цена:", cfg.get("price_usdt"), "USDT")
        return 0

    db = store.Store()
    if args.once:
        updates = tg.call("getUpdates", timeout=0)
        offset = 0
        for update in updates or []:
            offset = max(offset, int(update["update_id"]) + 1)
            handle(tg, cfg, db, update)
        if offset:
            tg.call("getUpdates", offset=offset, timeout=0)
        db.close()
        return 0
    run(tg, cfg, db)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
