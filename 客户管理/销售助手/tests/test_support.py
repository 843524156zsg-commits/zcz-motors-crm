import json
from pathlib import Path
import sqlite3
import time
import unittest

import support


ROOT = Path(__file__).resolve().parents[1]
ADMIN = {"name": "Frank", "role": "admin"}


class LocalImportTest(unittest.TestCase):
    def setUp(self):
        c = self.c = sqlite3.connect(":memory:")
        c.row_factory = sqlite3.Row
        self.addCleanup(c.close)
        c.executescript((ROOT / "schema.sql").read_text())
        support.init(c)
        self.csv = (ROOT / "历史示例.csv").read_text()

    def hist(self, op="import", **params):
        return support.history(self.c, dict({"csv": self.csv, "op": op}, **params), ADMIN)

    def count(self, table):
        return self.c.execute("SELECT count(*) FROM " + table).fetchone()[0]

    def test_stock_template_and_audit(self):
        self.assertEqual(support.inventory(self.c), [])
        body = {"csv": "\ufeff" + (ROOT / "库存模板.csv").read_text()}
        self.assertEqual(support.stock(self.c, body, ADMIN)["success"], 1)
        self.assertEqual(support.stock(self.c, body, ADMIN)["duplicates"], 1)
        item = support.inventory(self.c)[0]
        self.assertEqual(item["km"], 26000)
        item.update(status="预订")
        support.stock(self.c, {"item": item}, ADMIN)
        self.assertEqual(support.inventory(self.c)[0]["status"], "预订")
        self.assertEqual(self.count("support_stock_log"), 2)
        self.c.rollback()
        self.assertEqual(support.inventory(self.c), [])

    def test_stock_csv_validation(self):
        result = support.stock(self.c, {"csv": "sku,brand,model,km\na,X,K,5\na,X,Y,6\n,X,J,7\nb,Y,K,-2"}, ADMIN)
        self.assertEqual((result["success"], result["missing"], result["failed"]), (1, 1, 2))
        for data in [{"csv": "sku,brand,model,cost\na,X,K,1"},
                     {"item": {"sku": "a", "brand": "B", "model": "C", "visible": "condition"}},
                     {"item": {"sku": "a", "brand": "B", "model": "C", "unit": "miles"}}]:
            with self.assertRaises(ValueError):
                support.stock(self.c, data, ADMIN)

    def test_safe_match_excludes_condition_and_other_models(self):
        item = dict(brand="测试", model="小车", km=32, unit="mi", condition="内部记录", status="在售",
                    visible=["model", "km"])
        support.stock(self.c, {"item": dict(item, sku="0")}, ADMIN)
        self.assertEqual(support.matching_stock(self.c, {"model": "小车"}), [])
        for i in range(5):
            support.stock(self.c, {"item": dict(item, sku=str(i), verified="2025-01-01")}, ADMIN)
        self.assertEqual(support.matching_stock(self.c, {}), [])
        self.assertEqual(support.matching_stock(self.c, {"model": "大车"}), [])
        self.assertEqual(support.matching_stock(self.c, {"model": "小车"}),
                         [{"model": "小车", "km": 32, "unit": "mi"}] * 3)

    def test_archive_preview_no_side_effects_and_replay(self):
        before = self.c.total_changes
        report = self.hist("preview")
        self.assertEqual((report["total"], report["success"], report["duplicates"], report["contacts_only"]),
                         (5, 4, 1, 1))
        self.assertEqual(self.c.total_changes, before)
        first = self.hist()
        self.assertTrue(first["batch"])
        self.assertEqual(self.hist()["duplicates"], 5)
        self.assertEqual(self.count("messages"), 3)
        self.assertEqual(self.count("conversations"), 2)
        for table in ("work", "drafts", "outbox", "tasks", "analysis", "usage"):
            self.assertEqual(self.count(table), 0)
        self.assertEqual(len(self.hist("list")["batches"]), 1)
        for row in self.c.execute("SELECT * FROM conversations"):
            self.assertTrue(row["id"].startswith("hist-"))
            self.assertEqual((row["mode"], row["last_in"], row["consent"]), ("translate", 0, 0))
        self.assertEqual([tuple(r) for r in self.c.execute("SELECT side,source FROM messages ORDER BY at")],
                         [("in", "history"), ("out", "history"), ("in", "history")])

    def test_archive_qualification(self):
        self.hist()
        rows = list(self.c.execute("SELECT * FROM messages ORDER BY at"))
        self.assertTrue(support.history_qualified(rows))
        self.assertFalse(support.history_qualified([]))
        self.assertFalse(support.history_qualified(rows[:2]))
        self.assertFalse(support.history_qualified(rows[:2] + [dict(rows[2], at=rows[1]["at"])]))
        self.assertFalse(support.history_qualified([rows[0], dict(rows[1], kind="receipt"), rows[2]]))

    def test_resume_and_rollback_first_batch(self):
        first = self.hist(limit=2)
        self.assertFalse(first["done"])
        second = self.hist(offset=first["next_offset"])
        self.assertEqual((second["done"], second["success"], second["duplicates"]), (True, 2, 1))
        self.hist("rollback", batch=first["batch"])
        self.assertEqual((self.count("messages"), self.count("conversations")), (1, 2))
        self.assertEqual(self.c.execute("SELECT DISTINCT batch FROM conversations").fetchone()[0], second["batch"])
        self.hist("rollback", batch=second["batch"])
        self.assertEqual((self.count("messages"), self.count("conversations")), (0, 0))
        with self.assertRaises(ValueError):
            self.hist("rollback", batch=second["batch"])

    def test_420_synthetic_contacts_in_batches(self):
        rows = ["contact,external_id,direction,text,zh,at,owner,model"]
        for n in range(420):
            for i, side in enumerate(("in", "out", "in")):
                rows.append(f"sample-{n},event-{n}-{i},{side},Example,演示,"
                            f"2024-01-01T13:0{i}:00+08:00,Frank,示例车")
        self.csv = "\n".join(rows)
        offset, batches = 0, []
        while offset < len(rows) - 1:
            preview = self.hist("preview", offset=offset)
            report = self.hist(offset=offset)
            self.assertEqual(preview["success"], report["success"])
            self.assertGreater(report["next_offset"], offset)
            batches.append(report["batch"])
            offset = report["next_offset"]
        self.assertEqual((len(batches), self.count("conversations"), self.count("messages")), (13, 420, 1260))
        for table in ("tasks", "work", "analysis", "outbox", "drafts", "usage"):
            self.assertEqual(self.count(table), 0)
        for key in batches[::2] + batches[1::2]:
            self.hist("rollback", batch=key)
        for table in ("messages", "conversations", "support_archive"):
            self.assertEqual(self.count(table), 0)

    def test_rollback_blocks_human_activity(self):
        first = self.hist()
        self.c.execute("UPDATE conversations SET version=1")
        with self.assertRaises(ValueError):
            self.hist("rollback", batch=first["batch"])
        self.assertEqual(self.count("messages"), 3)

    def test_history_conflict_and_missing_fields(self):
        self.hist()
        edited = self.csv.replace("test-buyer-01", "other").replace("2024-08-20T11:11:00+08:00", "2024-01-01")
        report = self.hist(csv=edited)
        self.assertEqual((report["success"], report["failed"]), (0, 4))
        report = self.hist(csv="contact,direction,text\nX,in,Hi\n,in,x")
        self.assertEqual(report["missing"], 2)
        self.assertEqual(self.count("messages"), 3)


class ReadOnlyTests(unittest.TestCase):
    def setUp(self):
        self.state = dict(user=ADMIN, chats=[], costs={"month": 2, "price": None, "secret": "private"})
        for n, name in enumerate(("Frank", "Henry", "Derek")):
            self.state["chats"].append(dict(
                id=f"raw-{n}", name="Test Buyer", owner=name, channel="demo", lang="en",
                needs={"model": "Example SUV", "steering": "右舵", "cost": "do not share"},
                messages=[{"side": "in", "original": "Test Buyer +1 555 010 3333", "zh": "账户有敏感资料"}],
                task={"priority": "P1", "reason": "待报价", "status": "未认领",
                      "due": time.time() - 1, "shared": n == 2}))

    def request(self, method, **params):
        return support.rpc({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, self.state)

    def call(self, name, **args):
        return self.request("tools/call", name=name, arguments=args)

    def result(self, name, **args):
        return self.call(name, **args)["result"]["structuredContent"]

    def test_readonly_tools_and_permissions(self):
        self.assertEqual(len(self.request("tools/list")["result"]["tools"]), 6)
        self.assertNotIn("secret", self.result("get_ai_costs"))
        self.assertIn("error", self.call("send_message"))
        self.assertIn("error", self.call("search_customers", role="admin"))
        self.assertIn("error", self.call("search_customers", limit=-1))
        self.state["user"] = {"name": "Henry", "role": "sales"}
        self.assertIn("error", self.call("get_ai_costs"))
        self.assertEqual(self.result("get_sales_summary")["customers"], 2)
        self.state["user"] = {}
        self.assertIn("error", self.request("tools/list"))

    def test_mask_search_pagination_and_scope(self):
        result = self.result("search_customers", body_type="SUV", steering="右舵", limit=1)
        self.assertEqual((result["total"], len(result["items"])), (3, 1))
        customer_id = result["items"][0]["customer_id"]
        profile = self.result("get_customer_profile", customer_id=customer_id)
        messages = self.result("get_conversation", customer_id=customer_id)
        payload = json.dumps([profile, messages], ensure_ascii=False)
        for text in ("Test Buyer", "555", "敏感资料", "do not share", "raw-0"):
            self.assertNotIn(text, payload)
        self.state["user"] = {"name": "Henry", "role": "sales"}
        self.assertTrue(self.call("get_conversation", customer_id=customer_id)["result"]["isError"])

    def test_overdue_and_quote(self):
        self.assertEqual(self.result("list_handoffs", priority="P1", overdue=True, q="报价")["total"], 3)
        self.assertEqual(self.result("list_handoffs", priority="P0")["total"], 0)
        self.state["chats"][0]["task"]["status"] = "已解决"
        self.state["chats"][1]["qualified"] = False
        self.assertEqual(self.result("get_sales_summary")["overdue"], 1)

    def test_overdue_shared_and_claimed_scope(self):
        self.state["user"] = {"name": "Henry", "role": "sales"}
        other = self.state["chats"][0]["task"]
        for key, value in (("escalated", 1), ("shared", 1), ("assignee", "Henry")):
            other[key] = value
            self.assertEqual(self.result("get_sales_summary")["customers"], 3)
            del other[key]
        self.assertEqual(self.result("get_sales_summary")["customers"], 2)

    def test_multi_car_search_does_not_combine_two_demands(self):
        self.state["chats"] = self.state["chats"][:1]
        self.state["chats"][0]["demands"] = [{"model": "SUV", "steering": "左舵"},
                                            {"model": "Truck", "steering": "右舵"}]
        self.assertEqual(self.result("search_customers", body_type="SUV", steering="右舵")["total"], 0)
        self.assertEqual(self.result("search_customers", model="Truck", steering="右舵")["total"], 1)
