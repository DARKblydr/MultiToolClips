"""Проверка входящих USDT TRC20 без сторонних библиотек.

Адрес кошелька продавца ищется через публичный TronGrid. Сопоставление
заказа идет по точной сумме: каждому заказу выдается уникальная сумма
(5.0013 USDT и т.п.), поэтому чужой перевод не закроет заказ.
"""

import json
import urllib.parse
import urllib.request

USDT_CONTRACT = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"
TRONGRID_URL = "https://api.trongrid.io/v1/accounts/{address}/transactions/trc20"

MICRO = 1_000_000


def usdt_to_micro(value) -> int:
    """'5.0013' -> 5001300 (шесть знаков после запятой)."""
    text = str(value).strip().replace(",", ".")
    if not text:
        return 0
    whole, _, frac = text.partition(".")
    frac = (frac + "000000")[:6]
    try:
        return int(whole or "0") * MICRO + int(frac)
    except ValueError:
        return 0


def micro_to_usdt(value: int) -> str:
    """5001300 -> '5.0013' (без лишних нулей)."""
    whole, frac = divmod(int(value), MICRO)
    text = f"{whole}.{frac:06d}".rstrip("0").rstrip(".")
    return text or "0"


def unique_amount(base_micro: int, order_id: int) -> int:
    """Уникальная сумма заказа: базовая цена + номер заказа в микро.

    Надбавка 0.001–0.01 USDT не мешает покупателю и делает сумму
    узнаваемой: по ней платеж сопоставляется с заказом.
    """
    bonus = 1000 + (int(order_id) % 9000)
    return int(base_micro) + bonus


def fetch_incoming(address: str, api_key: str = "", limit: int = 200):
    """Входящие переводы USDT TRC20 на адрес (список словарей)."""
    if not address:
        return []
    query = urllib.parse.urlencode({
        "only_to": "true",
        "limit": max(1, min(int(limit), 200)),
        "contract_address": USDT_CONTRACT,
    })
    url = TRONGRID_URL.format(address=address) + "?" + query
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    if api_key:
        request.add_header("TRON-PRO-API-KEY", api_key)
    with urllib.request.urlopen(request, timeout=20) as response:
        data = json.loads(response.read().decode("utf-8"))
    items = data.get("data") if isinstance(data, dict) else None
    return items if isinstance(items, list) else []


def find_payment(items, address: str, amount_micro: int, not_before: float,
                 skip=None):
    """Ищет перевод ровно на сумму заказа после времени создания.

    Возвращает transaction_id или пустую строку. Сравнение идет по
    значению ``value`` (микро USDT), получателю и времени блока.
    """
    address = (address or "").strip()
    for item in items or []:
        if not isinstance(item, dict):
            continue
        if str(item.get("to", "")).strip() != address:
            continue
        token = item.get("token_info") or {}
        try:
            decimals = int(token.get("decimals", 6))
        except (TypeError, ValueError):
            decimals = 6
        try:
            raw_value = int(str(item.get("value", "0")))
        except (TypeError, ValueError):
            continue
        if decimals != 6:
            raw_value = raw_value * (10 ** 6) // (10 ** decimals)
        if raw_value != int(amount_micro):
            continue
        try:
            stamp = float(item.get("block_timestamp", 0)) / 1000.0
        except (TypeError, ValueError):
            stamp = 0.0
        if stamp and stamp < float(not_before) - 60:
            continue
        txid = str(item.get("transaction_id", "")).strip()
        if txid and txid not in (skip or set()):
            return txid
    return ""
