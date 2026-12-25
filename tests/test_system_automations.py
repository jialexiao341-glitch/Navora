"""Tests for unified L1/L2 system automations, inbox delivery, and L2 reminder filtering."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from agent.automation.service import SystemAutomationService, reset_automation_service
from agent.connectors.runner import reset_connectors
from agent.memory.dream_pipeline import reset_graph_store
from agent.review.service import reset_review_service
from agent.todo.service import get_todo_store, reset_todo_store


class SystemAutomationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.workspace = Path(self._tmp.name)
        reset_todo_store()
        reset_review_service()
        reset_connectors()
        reset_graph_store()
        reset_automation_service()

    def tearDown(self) -> None:
        reset_todo_store()
        reset_review_service()
        reset_connectors()
        reset_graph_store()
        reset_automation_service()
        self._tmp.cleanup()

    def test_defaults_seeded_and_updatable(self) -> None:
        svc = SystemAutomationService(self.workspace / "assistant.db", workspace_dir=self.workspace)
        items = svc.list_automations()
        ids = [x["id"] for x in items]
        self.assertEqual(
            ids,
            [
                "sys_connectors_sync",
                "sys_full_source_dreaming",
                "sys_auto_review",
                "sys_ddl_reminder_scan",
            ],
        )
        self.assertTrue(all(x["enabled"] for x in items))

        updated = svc.update_automation("sys_full_source_dreaming", enabled=False, interval_minutes=60)
        self.assertIsNotNone(updated)
        self.assertFalse(updated["enabled"])
        self.assertEqual(updated["interval_minutes"], 60)

        rev = svc.update_automation("sys_auto_review", trigger_time="21:30")
        self.assertIsNotNone(rev)
        self.assertEqual(rev["trigger_time"], "21:30")

        with self.assertRaises(ValueError):
            svc.update_automation("sys_auto_review", trigger_time="25:99")
        with self.assertRaises(ValueError):
            svc.update_automation("sys_connectors_sync", interval_minutes=1)

    def test_manual_run_delivers_review_and_dream_to_inbox(self) -> None:
        delivered = []
        svc = SystemAutomationService(
            self.workspace / "assistant.db",
            workspace_dir=self.workspace,
            inbox_deliverer=lambda payload: delivered.append(payload) or True,
        )

        # Create a completed todo so review has meaningful progress
        todo_store = get_todo_store(self.workspace)
        todo_store.create_todo("完成系统自动化接入", status="done")

        res_rev = svc.run_automation("sys_auto_review", trigger="manual")
        self.assertEqual(res_rev["status"], "ok")
        self.assertTrue(res_rev["inbox_delivered"])
        self.assertEqual(delivered[-1]["action_type"], "system_review")
        self.assertIn("完成系统自动化接入", delivered[-1]["full_markdown"])

        res_dream = svc.run_automation("sys_full_source_dreaming", trigger="manual")
        self.assertEqual(res_dream["status"], "ok")
        self.assertTrue(res_dream["inbox_delivered"])
        self.assertEqual(delivered[-1]["action_type"], "system_dreaming")

        # High-frequency DDL scan should stay silent in inbox
        before_count = len(delivered)
        res_scan = svc.run_automation("sys_ddl_reminder_scan", trigger="manual")
        self.assertEqual(res_scan["status"], "ok")
        self.assertFalse(res_scan["inbox_delivered"])
        self.assertEqual(len(delivered), before_count)

    def test_l2_anti_fatigue_reminder_filtering(self) -> None:
        todo_store = get_todo_store(self.workspace)
        now_ts = datetime(2026, 12, 25, 18, 0, 0).timestamp()
        due_iso = "2026-12-25T17:30"

        t_today = todo_store.create_todo(
            "提交正式合同", status="today", priority="p1", due_at=due_iso, now_ts=now_ts - 3600
        )
        t_inbox_p0 = todo_store.create_todo(
            "紧急修复线上故障", status="inbox", priority="p0", due_at=due_iso, now_ts=now_ts - 3600
        )
        t_inbox_low = todo_store.create_todo(
            "随口提到的待确认想法", status="inbox", priority="p2", due_at=due_iso, now_ts=now_ts - 3600
        )

        # Peek high-confidence only -> excludes inbox p2
        high = todo_store.peek_due_reminders(now_ts=now_ts, high_confidence_only=True)
        self.assertEqual({x["id"] for x in high}, {t_today["id"], t_inbox_p0["id"]})

        # Claim high-confidence only -> leaves inbox p2 untouched & unreminded
        claimed = todo_store.claim_due_reminders(now_ts=now_ts, high_confidence_only=True)
        self.assertEqual({x["id"] for x in claimed}, {t_today["id"], t_inbox_p0["id"]})

        still_silent = todo_store.peek_due_reminders(now_ts=now_ts, high_confidence_only=False)
        self.assertEqual([x["id"] for x in still_silent], [t_inbox_low["id"]])

    def test_scheduled_tick_respects_custom_review_time(self) -> None:
        delivered = []
        svc = SystemAutomationService(
            self.workspace / "assistant.db",
            workspace_dir=self.workspace,
            inbox_deliverer=lambda payload: delivered.append(payload) or True,
        )
        # Disable other automations to isolate auto_review
        for aid in ("sys_connectors_sync", "sys_full_source_dreaming", "sys_ddl_reminder_scan"):
            svc.update_automation(aid, enabled=False)

        before_dt = datetime(2026, 12, 25, 21, 0, 0)
        svc.update_automation("sys_auto_review", trigger_time="21:30", now_ts=before_dt.timestamp())

        # Before 21:30 -> not due yet
        self.assertEqual(svc.tick_due_automations(now_ts=datetime(2026, 12, 25, 21, 15, 0).timestamp()), [])

        # At 21:35 -> due and triggers daily review
        outcomes = svc.tick_due_automations(now_ts=datetime(2026, 12, 25, 21, 35, 0).timestamp())
        self.assertEqual(len(outcomes), 1)
        self.assertEqual(outcomes[0]["status"], "ok")
        self.assertTrue(outcomes[0]["inbox_delivered"])


if __name__ == "__main__":
    unittest.main()
