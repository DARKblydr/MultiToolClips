import unittest
from datetime import date
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest import mock

from bot import license_issue, store, usdt


class MoneyTests(unittest.TestCase):
    def test_usdt_to_micro(self):
        self.assertEqual(usdt.usdt_to_micro("5"), 5_000_000)
        self.assertEqual(usdt.usdt_to_micro("5.0013"), 5_001_300)
        self.assertEqual(usdt.usdt_to_micro("5,5"), 5_500_000)
        self.assertEqual(usdt.usdt_to_micro(""), 0)
        self.assertEqual(usdt.usdt_to_micro("abc"), 0)

    def test_micro_to_usdt(self):
        self.assertEqual(usdt.micro_to_usdt(5_000_000), "5")
        self.assertEqual(usdt.micro_to_usdt(5_001_300), "5.0013")
        self.assertEqual(usdt.micro_to_usdt(0), "0")

    def test_unique_amounts_differ_and_are_above_base(self):
        base = 5_000_000
        first = usdt.unique_amount(base, 1)
        second = usdt.unique_amount(base, 2)
        self.assertNotEqual(first, second)
        self.assertGreater(first, base)
        self.assertLess(first, base + 10_000)


class PaymentMatchTests(unittest.TestCase):
    def test_finds_exact_amount_to_wallet(self):
        items = [{
            "transaction_id": "abc123",
            "to": "TWALLET",
            "value": "5001300",
            "token_info": {"decimals": 6},
            "block_timestamp": 1_800_000_000_000,
        }]
        txid = usdt.find_payment(items, "TWALLET", 5_001_300, 1_799_999_000)
        self.assertEqual(txid, "abc123")

    def test_ignores_wrong_amount_or_wallet(self):
        items = [{
            "transaction_id": "abc123",
            "to": "TOTHER",
            "value": "5001300",
            "token_info": {"decimals": 6},
            "block_timestamp": 1_800_000_000_000,
        }, {
            "transaction_id": "def456",
            "to": "TWALLET",
            "value": "5000000",
            "token_info": {"decimals": 6},
            "block_timestamp": 1_800_000_000_000,
        }]
        self.assertEqual(usdt.find_payment(items, "TWALLET", 5_001_300,
                                           1_799_999_000), "")

    def test_ignores_old_transfer(self):
        items = [{
            "transaction_id": "old",
            "to": "TWALLET",
            "value": "5001300",
            "token_info": {"decimals": 6},
            "block_timestamp": 1_700_000_000_000,
        }]
        self.assertEqual(usdt.find_payment(items, "TWALLET", 5_001_300,
                                           1_799_999_000), "")


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.db = store.Store(Path(self.temp.name) / "orders.sqlite3")
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.db.close)

    def test_create_order_and_find_open(self):
        order = self.db.create_order(10, "buyer", 5_000_000)
        self.assertEqual(order["status"], "pending")
        again = self.db.open_order(10)
        self.assertEqual(again["id"], order["id"])

    def test_mark_paid_and_cancel(self):
        order = self.db.create_order(10, "buyer", 5_000_000)
        paid = self.db.mark_paid(order["id"], "KEY", "tx")
        self.assertEqual(paid["status"], "paid")
        self.assertEqual(paid["key"], "KEY")
        other = self.db.create_order(11, "buyer2", 5_000_000)
        cancelled = self.db.cancel(other["id"])
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertEqual(self.db.open_order(11), None)

    def test_txid_used_only_after_payment(self):
        order = self.db.create_order(10, "buyer", 5_000_000)
        self.assertFalse(self.db.txid_used("TX-1"))
        self.db.mark_paid(order["id"], "KEY", "TX-1")
        self.assertTrue(self.db.txid_used("TX-1"))
        self.assertFalse(self.db.txid_used(""))



class IssueTests(unittest.TestCase):
    def test_issue_runs_tool_and_returns_key(self):
        key = "PAYLOAD_" + "A" * 120 + ".SIGNATURE_" + "B" * 80
        completed = mock.Mock(returncode=0, stdout=key + "\n", stderr="")
        with mock.patch("bot.license_issue.subprocess.run",
                        return_value=completed) as run:
            result = license_issue.issue_key("buyer@example.com", 30, 7)
        self.assertEqual(result, key)
        command = run.call_args[0][0]
        self.assertIn("issue", command)
        self.assertIn("--days", command)
        self.assertIn("30", command)

    def test_issue_reports_tool_failure(self):
        completed = mock.Mock(returncode=1, stdout="", stderr="нет ключа")
        with mock.patch("bot.license_issue.subprocess.run",
                        return_value=completed):
            with self.assertRaises(license_issue.IssueError):
                license_issue.issue_key("buyer@example.com", 30, 7)


class TextTests(unittest.TestCase):
    def test_payment_text_contains_amount_and_wallet(self):
        from bot import main

        cfg = {"product_name": "BRUT", "usdt_address": "TWALLET",
               "days": 30, "price_usdt": 5.0}
        order = {"id": 3, "amount_micro": 5_001_300}
        text = main.payment_text(cfg, order)
        self.assertIn("5.0013 USDT", text)
        self.assertIn("TWALLET", text)
        self.assertIn("№3", text)

    def test_product_text_has_price(self):
        from bot import main

        cfg = {"product_name": "BRUT", "price_usdt": 5.0, "days": 30}
        text = main.product_text(cfg)
        self.assertIn("5 USDT", text)
        self.assertIn("30", text)

    def test_product_text_survives_missing_config_keys(self):
        from bot import main

        text = main.product_text({})
        self.assertIn("3", text)
        self.assertIn("30", text)

    def test_free_text_falls_back_to_paid_link(self):
        from bot import main

        text = main.free_text({"download_url": "https://x/file.exe"})
        self.assertIn("https://x/file.exe", text)





class AdminTests(unittest.TestCase):
    def test_admin_by_id_and_username(self):
        from bot.main import is_admin

        cfg = {"admin_ids": [5], "admin_usernames": ["Yxably"]}
        self.assertTrue(is_admin(cfg, {"id": 5}))
        self.assertTrue(is_admin(cfg, {"id": 9, "username": "yxably"}))
        self.assertTrue(is_admin(cfg, {"id": 9, "username": "@Yxably"}))
        self.assertFalse(is_admin(cfg, {"id": 9, "username": "other"}))
        self.assertFalse(is_admin(cfg, {"id": 9, "username": ""}))
        self.assertFalse(is_admin({}, {"id": 9, "username": ""}))

if __name__ == "__main__":
    unittest.main()
