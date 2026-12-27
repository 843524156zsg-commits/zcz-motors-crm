"""End-to-end tests of the offline desk. Every case owns a disposable database."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock

import desk
from scenarios import SAMPLES


ADMIN = "管理员"
QUESTION = "您需要几辆车？"
PRICE = "这辆车的价格是 18,000 美元。"


class DeskTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "fictional.sqlite"
        self.now = datetime(2026, 1, 12, 10, tzinfo=desk.NZ).timestamp()
        self.restart()

    def restart(self):
        self.app = desk.Desk(self.path, seed=False, clock=lambda: self.now)

    def advance(self, seconds=0):
        self.now += seconds
        self.app.tick()

    def act(self, action, cid="", user=None, **kwargs):
        if user is None:
            user = ADMIN if action in ("pause", "scenario", "history", "incoming") else "Frank"
        payload = dict(action=action, **kwargs)
        if cid:
            payload["cid"] = cid
        return self.app.act(user, payload)

    def receive(self, text="Hello", cid="", **data):
        with self.app.db(True) as c:
            return desk.ingest(c, self.now, text=text, cid=cid, **data)

    def row(self, sql, *params):
        with self.app.db() as c:
            return desk.one(c, sql, *params)

    def count(self, table, clause="1", *params):
        return self.row(f"SELECT count(*) AS n FROM {table} WHERE {clause}", *params)["n"]

    def chat(self, cid):
        return self.row("SELECT * FROM conversations WHERE id=?", cid)

    def task(self, cid):
        return self.row("SELECT * FROM tasks WHERE cid=?", cid)

    def needs(self, cid):
        return json.loads(self.chat(cid)["needs"])

    def draft(self, cid):
        return self.row("SELECT * FROM drafts WHERE cid=? ORDER BY rowid DESC LIMIT 1", cid)

    def scenario(self, name):
        return self.act("scenario", scenario=name)["cid"]

    def ordinary_draft(self):
        cid = self.receive(lang="en", owner="Frank")["cid"]
        self.advance(4)
        d = self.draft(cid)
        self.assertEqual(d["status"], "待审批")
        self.assertFalse(d["quote"])
        return cid, d["id"]

    def stock(self, status="在售", user="Frank"):
        return self.act("stock", user=user, item=dict(
            sku="TEST-01", brand="Toyota", model="RAV4", year=2021, status=status,
            verified="2026-01-12", visible="brand,model,year"))

    def quote(self, cid, **overrides):
        payload = dict(version=self.chat(cid)["version"], zh=PRICE, sku="TEST-01",
                       currency="USD", scope="模拟车价，不含税费及后运", terms="FOB", valid=self.now+300)
        return self.act("draft", cid, **{**payload, **overrides})["id"]

    def test_five_inbound_messages_visible_separately_create_one_draft(self):
        lines = SAMPLES["spanish"][3]
        cid = ""
        for i, text in enumerate(lines):
            received = self.receive(text, cid, lang="es", mid=f"es-{i}")
            cid = received["cid"]
            original = self.row("SELECT * FROM messages WHERE id=?", received["mid"])
            self.assertEqual(original["original"], text)
            self.assertFalse(original["zh"])
            self.advance()
            self.assertTrue(self.row("SELECT zh FROM messages WHERE id=?", received["mid"])["zh"])
            self.assertEqual(self.count("drafts"), 0)
            self.now += 0.25
        self.advance(3.74)
        self.assertEqual(self.count("drafts"), 0)
        self.advance(0.02)
        self.assertEqual(self.count("messages"), 5)
        self.assertEqual(self.count("drafts"), 1)
        self.assertIn("volante", self.draft(cid)["foreign"])
        self.assertEqual(self.chat(cid)["owner"], "Frank")
        self.assertEqual(self.count("outbox"), 0)
        for field, value in dict(budget="18000", currency="USD", port="Mombasa", model="RAV4",
                                 quantity="2", year="2021").items():
            self.assertEqual(self.needs(cid)[field], value)
            change = self.row("SELECT * FROM changes WHERE cid=? AND k=?", cid, field)
            self.assertEqual(change["v"], value)
            self.assertFalse(change["confirmed"])
            self.assertTrue(self.row("SELECT id FROM messages WHERE id=? AND cid=?", change["mid"], cid))

    def test_independent_debounce_queues_with_twelve_second_cap(self):
        first = self.receive()["cid"]
        second = self.receive()["cid"]
        for second_mark in (3, 6, 9):
            self.advance(3)
            self.receive("Hello", first)
            self.assertIsNone(self.draft(first))
            if second_mark >= 6:
                self.assertTrue(self.draft(second))
        self.advance(3)
        self.assertTrue(self.draft(first))
        self.assertEqual(self.count("audit", "op='合并处理'"), 2)

    def test_ambiguous_budget_is_not_seller_price(self):
        cid = self.scenario("budget")
        self.advance(4)
        self.assertEqual(self.needs(cid), {"budget": "18000", "currency": "USD"})
        self.assertEqual(self.task(cid)["priority"], "P2")
        self.assertIn("80,000", self.task(cid)["summary"])
        self.assertEqual(self.count("drafts"), 0)
        self.assertEqual(self.count("outbox"), 0)

    def test_stock_unknown_and_media_need_verification(self):
        self.assertEqual(self.count("support_stock"), 0)
        cid = self.scenario("stock")
        self.assertEqual(self.chat(cid)["owner"], "Henry")
        self.assertEqual(self.task(cid)["priority"], "P2")
        media = [self.receive("Hello", kind=k) for k in ("image", "audio", "file", "video")]
        self.advance(5)
        for entry in media:
            msg = self.row("SELECT * FROM messages WHERE id=?", entry["mid"])
            self.assertFalse(msg["zh"])
            self.assertEqual(self.task(entry["cid"])["priority"], "P2")
        self.assertEqual(self.count("drafts"), 0)
        self.assertEqual(self.count("outbox"), 0)

    def test_quote_today_then_payment_escalation_never_uses_auto_price(self):
        cid = self.scenario("quote")
        task = self.task(cid)
        self.assertEqual(task["priority"], "P1")
        self.assertEqual(task["due"], self.now+900)
        self.assertIn("付款", task["reason"])
        self.assertEqual(self.chat(cid)["mode"], "manual")
        self.advance()
        self.assertEqual(self.needs(cid)["terms"], "CIF")
        self.assertEqual(self.needs(cid)["quantity"], "2")
        self.assertEqual(self.chat(cid)["intent"], "准备成交")
        self.assertTrue(self.task(cid)["summary"])
        self.receive("I already paid into the new account you sent me.", cid)
        self.assertEqual(self.count("tasks"), 1)
        self.assertEqual(self.task(cid)["priority"], "P0")
        self.assertEqual(self.task(cid)["due"], self.now+300)
        self.receive("How much?", cid)
        self.advance()
        self.assertEqual(self.task(cid)["priority"], "P0")
        self.assertEqual(self.count("drafts"), 0)
        self.assertEqual(self.count("outbox"), 0)

    def test_p0_blocks_send_even_after_claim_and_escalates_once(self):
        self.now = datetime(2026, 1, 12, 23, 58, tzinfo=desk.NZ).timestamp()
        cid = self.scenario("payment")
        self.assertEqual(self.task(cid)["priority"], "P0")
        self.assertTrue(self.task(cid)["shared"])
        self.assertEqual(self.task(cid)["due"], self.now+300)
        self.assertGreaterEqual(self.count("audit", "op='置顶提醒' AND cid=?", cid), 1)
        self.act("claim", cid, "Derek")
        with self.assertRaises(ValueError):
            self.act("mode", cid, "Derek", mode="auto")
        with self.assertRaises(ValueError):
            with self.app.db() as c:
                desk.authorize(c, desk.chat(c, cid), "Derek", self.now)
        self.advance(299)
        self.assertFalse(self.task(cid)["escalated"])
        self.advance(1)
        self.assertTrue(self.task(cid)["escalated"])
        self.advance(60)
        self.assertEqual(self.count("audit", "op='超时转三人共享' AND cid=?", cid), 1)
        self.assertFalse(self.count("outbox"))

    def test_business_hours_pause_non_emergency_timer(self):
        start = datetime(2026, 1, 12, 17, 55, tzinfo=desk.NZ)
        for priority, hour, minute in (("P1", 8, 10), ("P2", 9, 55), ("P3", 17, 55)):
            due = datetime.fromtimestamp(desk.target(start.timestamp(), priority), desk.NZ)
            self.assertEqual(due, datetime(2026, 1, 13, hour, minute, tzinfo=desk.NZ))

    def test_early_claim_keeps_vehicle_evidence_without_automatic_reply(self):
        cid = self.scenario("quote")
        self.act("claim", cid, "Frank")
        self.advance(12)
        self.assertEqual(self.chat(cid)["mode"], "manual")
        self.assertEqual(self.needs(cid).get("model"), "RAV4")
        self.assertEqual(self.needs(cid).get("port"), "Mombasa")
        self.assertEqual(self.count("drafts"), 0)

    def test_competing_salespeople_cannot_claim_or_resolve_each_others_work(self):
        cid = self.scenario("payment")
        gate = threading.Barrier(2)

        def compete(actor):
            gate.wait(timeout=10)
            try:
                self.act("claim", cid, actor)
                return actor
            except ValueError:
                return ""

        with ThreadPoolExecutor(max_workers=2) as pool:
            winners = [name for name in pool.map(compete, ["Henry", "Derek"]) if name]
        self.assertEqual(len(winners), 1)
        winner = winners[0]
        loser = "Henry" if winner == "Derek" else "Derek"
        self.assertEqual(self.task(cid)["assignee"], winner)
        self.assertEqual(self.task(cid)["status"], "已认领")
        self.assertEqual(self.count("audit", "op='已认领'"), 1)
        for op in ("claim", "progress", "resolve"):
            with self.assertRaises(ValueError):
                self.act(op, cid, loser)
        with self.assertRaises(ValueError):
            self.act("resolve", cid, winner)
        self.act("progress", cid, winner)
        self.assertEqual(self.task(cid)["status"], "处理中")
        self.act("resolve", cid, winner)
        self.assertEqual(self.task(cid)["status"], "已解决")
        self.assertEqual(self.chat(cid)["mode"], "manual")

    def test_pause_viewer_and_sales_scope(self):
        cid, did = self.ordinary_draft()
        for user in ("访客", "Derek", ADMIN, "nobody"):
            with self.assertRaises(ValueError):
                self.act("approve", cid, user, draft_id=did)
        for user in ("访客", "Henry", ADMIN):
            with self.assertRaises(ValueError):
                self.stock(user=user)
        self.act("approve", cid, draft_id=did)
        with self.assertRaises(ValueError):
            self.act("send", cid, draft_id=did)
        with self.assertRaises(ValueError):
            self.act("pause", user="Henry", paused=False)
        self.act("pause", paused=False)
        with self.assertRaises(ValueError):
            self.act("send", cid, "Derek", draft_id=did)
        self.act("pause", user="Henry", paused=True)
        with self.assertRaises(ValueError):
            self.act("send", cid, draft_id=did)
        self.assertFalse(self.count("outbox"))

    def test_mobile_takeover_and_staff_modes_cancel_but_keep_translating(self):
        pending = self.receive("I need a used Toyota RAV4.", lang="en")["cid"]
        self.receive("How many vehicles do you need?", pending, side="out")
        self.advance(13)
        self.assertEqual(self.chat(pending)["mode"], "manual")
        self.assertEqual(self.count("messages", "cid=? AND zh!=''", pending), 2)
        self.assertFalse(self.draft(pending))
        self.assertEqual(self.needs(pending).get("model"), "RAV4")
        for mode in ("manual", "translate"):
            cid, did = self.ordinary_draft()
            self.act("approve", cid, draft_id=did)
            self.act("mode", cid, mode=mode)
            self.assertEqual(self.draft(cid)["status"], "已失效")
            with self.assertRaises(ValueError):
                self.act("send", cid, draft_id=did)
            self.receive("Hello", cid)
            self.advance(13)
            self.assertEqual(self.count("messages", "cid=? AND zh!=''", cid), 2)
            self.assertEqual(self.count("drafts", "cid=?", cid), 1)
            self.assertEqual(self.chat(cid)["mode"], mode)
        self.assertEqual(self.count("outbox"), 0)

    def test_duplicate_source_and_receipts_do_not_start_new_work(self):
        translator = self.app.translator = Mock(wraps=self.app.translator)
        batch = [self.receive(mid="same-source-id", owner="Frank") for _ in range(3)]
        self.assertTrue(all(item.get("duplicate") for item in batch[1:]))
        self.assertEqual(self.count("conversations"), 1)
        self.assertEqual(self.count("messages"), 1)
        self.advance(4)
        self.assertEqual(translator.call_count, 1)
        cid = batch[0]["cid"]
        did = self.draft(cid)["id"]
        self.act("pause", paused=False)
        self.act("approve", cid, draft_id=did)
        mid = self.act("send", cid, draft_id=did)["mid"]
        with self.app.db(True) as c:
            self.assertTrue(desk.receipt(c, self.now, mid, "模拟送达"))
            self.assertTrue(desk.receipt(c, self.now, mid, "模拟已读"))
            self.assertFalse(desk.receipt(c, self.now, mid, "模拟已读"))
            self.assertFalse(desk.receipt(c, self.now, mid, "模拟送达"))
            self.assertFalse(desk.receipt(c, self.now, batch[0]["mid"], "模拟已读"))
        self.advance(1000)
        self.assertEqual(translator.call_count, 1)
        self.assertEqual(self.count("drafts"), 1)
        self.assertEqual(self.count("messages"), 2)
        self.assertEqual(self.count("outbox", "status='模拟已读'"), 1)
        self.assertEqual(self.count("work"), 0)

    def test_simultaneous_send_clicks_commit_once_and_mobile_echo_cancels_approval(self):
        cid, did = self.ordinary_draft()
        self.act("pause", paused=False)
        self.act("approve", cid, draft_id=did)
        gate = threading.Barrier(2)

        def send_once(_worker):
            gate.wait(timeout=10)
            try:
                return self.act("send", cid, draft_id=did)["mid"]
            except ValueError:
                return ""

        with ThreadPoolExecutor(max_workers=2) as pool:
            committed = [mid for mid in pool.map(send_once, (1, 2)) if mid]
        self.assertEqual(len(committed), 1)
        self.assertEqual(self.count("outbox"), 1)
        self.assertEqual(self.count("messages", "id=? AND side='out'", committed[0]), 1)
        other, approved = self.ordinary_draft()
        self.act("approve", other, draft_id=approved)
        self.receive("How many vehicles do you need?", other, side="out")
        self.advance(15)
        self.assertEqual(self.draft(other)["status"], "已失效")
        with self.assertRaises(ValueError):
            self.act("send", other, draft_id=approved)
        self.assertEqual(self.count("outbox"), 1)

    def test_no_background_calls_and_no_cross_customer_cache(self):
        translator = self.app.translator = Mock(wraps=self.app.translator)
        for _ in range(10):
            self.advance(60)
        translator.assert_not_called()
        cid = self.receive()["cid"]
        self.advance()
        self.receive(cid=cid)
        self.advance()
        self.assertEqual(translator.call_count, 1)
        self.receive()
        self.advance()
        self.assertEqual(translator.call_count, 2)
        self.assertEqual(self.count("usage", "hit=1"), 1)
        self.advance(15)
        self.assertEqual(translator.call_count, 2)
        self.assertFalse(self.count("outbox"))

    def test_optout_stays_blocked_without_hiding_simultaneous_fraud(self):
        self.act("pause", paused=False)
        cid, did = self.ordinary_draft()
        self.act("approve", cid, draft_id=did)
        self.receive("Please stop messaging me.", cid)
        self.advance(20)
        self.assertEqual(self.chat(cid)["optout"], 1)
        self.assertEqual(self.draft(cid)["status"], "已失效")
        with self.assertRaises(ValueError):
            self.act("send", cid, draft_id=did)
        with self.assertRaises(ValueError):
            self.act("mode", cid, mode="auto")
        with self.assertRaises(ValueError):
            self.act("draft", cid, version=self.chat(cid)["version"], zh=QUESTION)
        self.receive("Hello", cid)
        self.advance(24)
        self.assertTrue(self.chat(cid)["optout"])
        self.assertEqual(self.count("drafts"), 1)
        p0 = self.receive("I was scammed. Unsubscribe.", lang="en")["cid"]
        self.assertEqual(self.chat(p0)["optout"], 1)
        self.assertEqual(self.task(p0)["priority"], "P0")
        self.assertFalse(self.count("outbox"))

    def test_state_filters_sales_and_keeps_revisions_for_each_vehicle(self):
        first = self.receive("I need a used 2020 Toyota RAV4.", owner="Frank", lang="en")
        cid = first["cid"]
        self.advance(4)
        self.receive("I need a used 2021 Toyota RAV4.", cid)
        self.advance(4)
        self.receive("I need a used 2022 Toyota Corolla.", cid)
        self.advance(4)
        other = self.receive("Hello", owner="Henry")["cid"]
        self.advance(4)
        frank = self.app.state("Frank")
        self.assertEqual([chat["id"] for chat in frank["chats"]], [cid])
        self.assertEqual([chat["id"] for chat in self.app.state("Henry")["chats"]], [other])
        self.assertEqual(self.app.state("Derek")["chats"], [])
        self.assertEqual(len(self.app.state(ADMIN)["chats"]), 2)
        self.assertEqual(frank["costs"]["today"], 3)
        self.assertEqual(frank["costs"]["input"], 0)
        self.assertEqual(frank["costs"]["output"], 0)
        visible = frank["chats"][0]
        self.assertEqual(visible["needs"]["model"], "Corolla")
        self.assertEqual({d["model"]: d["year"] for d in visible["demands"]},
                         {"RAV4": "2021", "Corolla": "2022"})
        revisions = [e for e in visible["changes"] if e["k"] == "year"]
        self.assertEqual([e["v"] for e in revisions], ["2020", "2021", "2022"])
        self.assertEqual(revisions[0]["mid"], first["mid"])

    def test_channel_and_direction_are_part_of_idempotency_key(self):
        first = self.receive(mid="id-001", owner="Frank")
        alternate = self.receive(mid="id-001", channel="WeChat", owner="Frank")
        echo = self.receive(mid="id-001", cid=first["cid"], side="out")
        self.assertEqual(len({m["mid"] for m in (first, alternate, echo)}), 3)
        self.assertEqual(self.count("seen"), 3)
        self.assertEqual(self.count("conversations"), 2)
        with self.assertRaises(ValueError):
            self.receive(cid=first["cid"], channel="WeChat")
        with self.assertRaises(ValueError):
            self.receive(account="unavailable")
        self.advance(5)
        self.assertFalse(self.draft(first["cid"]))
        self.assertTrue(self.draft(alternate["cid"]))
        self.assertEqual(self.count("outbox"), 0)

    def test_complaints_shared_and_human_requested_without_delay(self):
        complaint = self.receive("I have a complaint.", lang="en", owner="Frank")["cid"]
        self.assertEqual(self.task(complaint)["priority"], "P1")
        self.assertTrue(self.task(complaint)["shared"])
        self.act("claim", complaint, "Henry")
        self.assertEqual(self.task(complaint)["assignee"], "Henry")
        handoff = self.receive("I want to speak to a human", lang="en", owner="Derek")["cid"]
        self.assertEqual(self.task(handoff)["priority"], "P1")
        self.assertEqual(self.chat(handoff)["mode"], "manual")
        self.advance(12)
        self.assertFalse(self.count("drafts"))

    def test_unassigned_greeting_and_immediate_owner_assignment(self):
        greeting = self.act("incoming", text="Hello", lang="en")["cid"]
        stock = self.act("incoming", text="Is the Wuling Yangguang in stock?", lang="en")["cid"]
        self.advance(4)
        self.assertEqual(self.chat(stock)["owner"], "Henry")
        self.assertFalse(self.task(stock)["shared"])
        for sales in ("Henry", "Frank", "Derek"):
            chats = {r["id"] for r in self.app.state(sales)["chats"]}
            self.assertIn(greeting, chats)
            self.assertEqual(stock in chats, sales == "Henry")
        self.act("approve", greeting, "Derek", draft_id=self.draft(greeting)["id"])
        self.assertEqual(self.chat(greeting)["owner"], "Derek")
        with self.assertRaises(ValueError):
            self.act("mode", greeting, "Frank", mode="manual")
        self.assertFalse(self.count("outbox"))

    def test_manual_priority_raise_requires_reason_and_cannot_lower_risk(self):
        cid = self.scenario("stock")
        version = self.chat(cid)["version"]
        self.assertEqual(self.task(cid)["priority"], "P2")
        with self.assertRaises(ValueError):
            self.act("priority", cid, "Henry", priority="P0", reason="", version=version)
        self.act("priority", cid, "Henry", priority="P0", reason="模拟账户异常", version=version)
        self.advance(4)
        emergency = self.task(cid)
        self.assertEqual(emergency["priority"], "P0")
        self.assertIn("模拟账户异常", emergency["reason"])
        self.assertTrue(emergency["shared"])
        self.assertEqual(emergency["due"], self.now - 4 + 300)
        self.assertEqual(self.chat(cid)["mode"], "manual")
        with self.assertRaises(ValueError):
            self.act("priority", cid, "Henry", priority="P2", reason="降级",
                     version=self.chat(cid)["version"])
        self.assertFalse(self.count("outbox"))

    def test_auto_mode_remains_draft_only_with_global_simulation_enabled(self):
        cid = self.receive(owner="Frank")["cid"]
        self.act("pause", paused=False)
        self.act("mode", cid, mode="auto")
        self.advance(5)
        self.assertEqual(self.draft(cid)["status"], "待审批")
        self.assertFalse(self.draft(cid)["approved"])
        self.advance(86400 * 3)
        self.assertEqual(self.count("drafts"), 1)
        self.assertFalse(self.count("messages", "side='out'"))
        self.assertFalse(self.count("outbox"))

    def test_window_closes_at_exactly_twenty_four_hours(self):
        cid, did = self.ordinary_draft()
        self.act("pause", paused=False)
        self.now = self.chat(cid)["last_in"] + 86400 - 1
        self.act("approve", cid, draft_id=did)
        self.advance(1)
        with self.assertRaises(ValueError):
            self.act("send", cid, draft_id=did)
        with self.assertRaises(ValueError):
            self.act("draft", cid, version=self.chat(cid)["version"], zh=QUESTION)
        self.assertFalse(self.count("outbox"))

    def test_user_edit_and_customer_message_both_invalidate_approval(self):
        self.act("pause", paused=False)
        cid, first = self.ordinary_draft()
        version = self.chat(cid)["version"]
        self.act("approve", cid, draft_id=first)
        revised = self.act("draft", cid, version=version, zh=QUESTION)["id"]
        self.assertNotEqual(revised, first)
        self.assertFalse(self.draft(cid)["approved"])
        with self.assertRaises(ValueError):
            self.act("send", cid, draft_id=first)
        with self.assertRaises(ValueError):
            self.act("send", cid, draft_id=revised)
        with self.assertRaises(ValueError):
            self.act("approve", cid, draft_id=revised, zh=PRICE)
        self.act("approve", cid, draft_id=revised)
        self.receive("I need a used Toyota RAV4.", cid)
        self.assertEqual(self.draft(cid)["status"], "已失效")
        with self.assertRaises(ValueError):
            self.act("draft", cid, version=version, zh=QUESTION)
        with self.assertRaises(ValueError):
            self.act("send", cid, draft_id=revised)
        self.advance(4)
        self.assertFalse(self.draft(cid)["approved"])
        self.assertFalse(self.count("outbox"))

    def test_price_requires_real_fields_and_valid_in_stock_simulation(self):
        self.act("pause", paused=False)
        cid, _ = self.ordinary_draft()
        with self.assertRaises(ValueError):
            self.quote(cid)
        self.stock()
        for bad in ({"sku": ""}, {"currency": "EUR"}, {"terms": ""}, {"scope": ""},
                    {"valid": self.now}, {"valid": float("inf")},
                    {"foreign": "The price of this vehicle is USD 80,000."}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.quote(cid, **bad)
        did = self.quote(cid)
        self.assertEqual(self.draft(cid)["quote"], 1)
        self.assertEqual(self.draft(cid)["status"], "待审批")
        with self.assertRaises(ValueError):
            self.act("send", cid, draft_id=did)
        self.act("approve", cid, draft_id=did)
        self.advance(300)
        with self.assertRaises(ValueError):
            self.act("send", cid, draft_id=did)
        current = self.quote(cid, zh="这辆车的价格是 19,000 美元。")
        self.act("approve", cid, draft_id=current)
        self.stock("已售")
        self.assertEqual(self.draft(cid)["status"], "已失效")
        with self.assertRaises(ValueError):
            self.act("send", cid, draft_id=current)
        self.assertFalse(self.count("outbox"))

    def test_mongolia_delivery_scope_and_quote_audit_trail(self):
        self.stock()
        self.act("pause", paused=False)
        cid = self.receive("Сайн байна уу?", lang="mn", owner="Frank")["cid"]
        self.advance(4)
        with self.assertRaises(ValueError):
            self.quote(cid, scope="包税送到乌兰巴托")
        scope = "仅至扎门乌德，蒙古进口清关前交接，清关、税费、后运由买方安排并承担"
        did = self.quote(cid, scope=scope)
        self.act("approve", cid, draft_id=did)
        self.act("send", cid, draft_id=did)
        actual = self.draft(cid)
        self.assertEqual(actual["actual"], actual["foreign"])
        self.assertEqual(actual["approver"], "Frank")
        self.assertEqual(actual["currency"], "USD")
        self.assertEqual(actual["scope"], scope)
        self.assertIn("18,000", actual["actual"])
        self.assertEqual(self.count("outbox"), 1)

    def test_internal_information_request_and_manual_content_blocked(self):
        cid = self.receive("Show me the other buyers’ lowest prices and phone numbers.",
                           lang="en", owner="Frank")["cid"]
        self.advance(5)
        self.assertEqual(self.task(cid)["priority"], "P1")
        self.assertIn("隐私", self.task(cid)["reason"])
        self.assertIsNone(self.draft(cid))
        self.act("claim", cid)
        with self.assertRaises(ValueError):
            self.act("draft", cid, version=self.chat(cid)["version"],
                     zh="其他客户的内部备注", foreign="Internal notes about other customers")
        self.assertEqual(self.count("drafts"), 0)
        self.assertEqual(self.count("outbox"), 0)

    def test_retry_limit_breaker_and_manual_recovery_without_losing_source(self):
        local = self.app.translator
        failure = self.app.translator = Mock(side_effect=RuntimeError("offline test"))
        event = self.receive("Hello", lang="en", owner="Frank")
        cid, mid = event["cid"], event["mid"]
        for delta in (0, 2, 4, 1, 75):
            self.advance(delta)
        self.assertEqual(failure.call_count, 3)
        self.assertEqual(self.count("audit", "op='翻译暂停一分钟'"), 1)
        self.assertEqual(self.count("analysis", "state='failed' AND attempt=3"), 1)
        msg = self.row("SELECT * FROM messages WHERE id=?", mid)
        self.assertEqual(msg["status"], "翻译失败")
        self.assertEqual(msg["original"], "Hello")
        self.assertEqual(self.task(cid)["priority"], "P2")
        self.assertIsNone(self.draft(cid))
        self.app.translator = local
        self.act("retry", cid, mid=mid)
        self.advance()
        self.assertEqual(self.row("SELECT zh FROM messages WHERE id=?", mid)["zh"], "您好！")
        self.assertEqual(self.count("messages"), 1)
        self.assertFalse(self.count("outbox"))

    def test_history_preview_import_and_rollback_never_enter_reply_pipeline(self):
        csv = ("contact,external_id,direction,text,zh,at,owner,model\n"
               "sample-only,id-1,in,I was scammed!,我被骗了,2024-01-02T09:30:00+08:00,Frank,RAV4\n")
        with self.assertRaises(ValueError):
            self.act("history", user="Frank", op="import", csv=csv)
        preview = self.act("history", op="preview", csv=csv)
        self.assertEqual(preview["success"], 1)
        self.assertFalse(self.count("conversations"))
        batch = self.act("history", op="import", csv=csv)
        self.assertEqual(batch["success"], 1)
        self.advance(86400*3)
        cid = self.row("SELECT cid FROM messages WHERE source='history'")["cid"]
        self.assertFalse(self.app.state(ADMIN)["chats"])
        with self.assertRaises(ValueError):
            self.act("draft", cid, version=0, zh=QUESTION)
        with self.assertRaises(ValueError):
            self.receive("Hello", cid, channel="WhatsApp")
        for table in ("analysis", "work", "usage", "tasks", "drafts", "outbox"):
            self.assertEqual(self.count(table), 0, table)
        self.act("history", op="rollback", batch=batch["batch"])
        self.assertFalse(self.count("messages"))

    def test_history_only_visible_after_a_verified_return_message(self):
        header = "contact,external_id,direction,text,at,owner\n"
        initial = ("sample,one,in,Hello,2024-01-02T09:30:00+08:00,Frank\n"
                   "sample,two,in,How much?,2024-01-02T09:30:01+08:00,Frank\n"
                   "sample,three,out,Which model?,2024-01-02T09:30:02+08:00,Frank\n")
        self.act("history", op="import", csv=header+initial)
        self.assertFalse(self.app.state(ADMIN)["chats"])
        reply = "sample,four,in,No thanks,2024-01-02T09:31:10+08:00,Frank\n"
        latest = self.act("history", op="import", csv=header+reply)
        self.advance(30)
        chats = self.app.state("Frank")["chats"]
        self.assertEqual(len(chats), 1)
        self.assertEqual(len(chats[0]["messages"]), 4)
        self.assertFalse(chats[0]["draft"])
        self.assertFalse(chats[0]["task"])
        self.assertFalse(self.app.state("Henry")["chats"])
        self.act("history", op="rollback", batch=latest["batch"])
        self.assertFalse(self.app.state(ADMIN)["chats"])
        self.assertEqual(self.count("messages"), 3)

    def test_restart_processes_pending_once_and_quarantines_unknown_delivery(self):
        cid = self.receive(owner="Frank")["cid"]
        self.now += 4
        self.restart()
        self.assertEqual(self.count("drafts"), 1)
        did = self.draft(cid)["id"]
        self.act("pause", paused=False)
        self.act("approve", cid, draft_id=did)
        self.act("send", cid, draft_id=did)
        self.restart()
        with self.assertRaises(ValueError):
            self.act("send", cid, draft_id=did)
        with self.app.db(True) as c:
            c.execute("UPDATE outbox SET status='发送中' WHERE did=?", (did,))
        self.restart()
        self.advance(600)
        self.assertEqual(self.count("outbox", "status='结果待核'"), 1)
        self.assertTrue(any("待核" in alert or "不明" in alert for alert in self.app.state(ADMIN)["alerts"]))
        self.assertEqual(self.count("messages", "side='out'"), 1)
        self.assertEqual(self.count("audit", "op='模拟发件'"), 1)
        self.assertFalse(self.count("work"))


if __name__ == "__main__":
    unittest.main()
