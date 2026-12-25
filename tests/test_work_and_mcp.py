# encoding:utf-8
"""Tests for P1 Sprint 4: Work Maker+Checker orchestration, HTML artifact
generation, CSV independent verification, Navora Local MCP Server, and Web APIs."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent.mcp_server.local_memory_server import handle_mcp_request
from agent.memory.dream_pipeline import get_graph_store, reset_graph_store
from agent.todo.service import get_todo_store, reset_todo_store
from agent.work.orchestrator import get_work_orchestrator, reset_work


class TestWorkAndLocalMcp(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.workspace = Path(self._tmp.name)
        reset_work()
        reset_todo_store()
        reset_graph_store()

    def tearDown(self):
        reset_work()
        reset_todo_store()
        reset_graph_store()
        self._tmp.cleanup()

    def test_maker_checker_csv_verification_and_todo_completion(self):
        csv_file = self.workspace / "orders.csv"
        csv_file.write_text(
            "order_id,amount,status\n1,120,paid\n2,154,paid\n3,142,paid\n4,208,paid\n5,174,paid\n",
            encoding="utf-8",
        )
        todo = get_todo_store(self.workspace).create_todo(
            "制作本周订单看板",
            priority="p0",
            attachments=[str(csv_file)],
        )

        orch = get_work_orchestrator(self.workspace)
        run = orch.start_run(
            title=todo["title"],
            prompt="制作本周订单看板并独立核对所有订单",
            todo_id=todo["id"],
            mode="maker_checker",
            maker_engine="internal",
            checker_engine="internal",
            attachments=[str(csv_file)],
            background=False,
        )

        self.assertEqual(run["status"], "completed")
        self.assertEqual(len(run["workers"]), 2)
        self.assertEqual(run["workers"][0]["role"], "maker")
        self.assertEqual(run["workers"][0]["status"], "done")
        self.assertEqual(run["workers"][1]["role"], "checker")
        self.assertEqual(run["workers"][1]["status"], "done")
        self.assertIn("5 条记录", run["verification_summary"])
        self.assertEqual(len(run["artifact_paths"]), 1)
        self.assertTrue(Path(run["artifact_paths"][0]).is_file())

        # Linked todo should be marked done
        updated_todo = get_todo_store(self.workspace).get_todo(todo["id"])
        self.assertEqual(updated_todo["status"], "done")

    def test_local_mcp_server_protocol_and_tools(self):
        get_todo_store(self.workspace).create_todo("签署场地合同", priority="p0")
        graph = get_graph_store(self.workspace)
        p, _ = graph.upsert_entity("person", "唐悦")
        proj, _ = graph.upsert_entity("project", "移动端改版")
        graph.upsert_relation(p["id"], proj["id"], "owns", "唐悦负责移动端改版打样")

        init_resp = handle_mcp_request(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            workspace_dir=self.workspace,
        )
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "navora-local-memory")

        list_resp = handle_mcp_request(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            workspace_dir=self.workspace,
        )
        tool_names = {t["name"] for t in list_resp["result"]["tools"]}
        self.assertIn("query_memory_graph", tool_names)
        self.assertIn("list_todos", tool_names)

        call_todos = handle_mcp_request(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "list_todos", "arguments": {"scope": "today"}},
            },
            workspace_dir=self.workspace,
        )
        todos_payload = json.loads(call_todos["result"]["content"][0]["text"])
        self.assertEqual(len(todos_payload["todos"]), 1)

        call_graph = handle_mcp_request(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "query_memory_graph", "arguments": {"query": "唐悦 打样"}},
            },
            workspace_dir=self.workspace,
        )
        graph_payload = json.loads(call_graph["result"]["content"][0]["text"])
        self.assertTrue(any("移动端改版打样" in f["fact"] for f in graph_payload["facts"]))

    def test_work_web_api_roundtrip(self):
        from channel.web.web_channel import build_app

        app = build_app()
        with patch("common.state_dir.shared_root", return_value=self.workspace), \
             patch("channel.web.api.work._require_auth", return_value=None):
            res_eng = app.request("/api/work/engines", method="GET")
            self.assertEqual(res_eng.status.split()[0], "200")
            eng_body = json.loads(res_eng.data.decode("utf-8"))
            self.assertEqual(eng_body["status"], "success")
            self.assertTrue(any(e["id"] == "internal" and e["available"] for e in eng_body["engines"]))

            res_start = app.request(
                "/api/work/start",
                method="POST",
                data=json.dumps({
                    "title": "生成项目周报看板",
                    "mode": "maker_checker",
                    "maker_engine": "internal",
                    "checker_engine": "internal",
                    "background": False,
                }),
                headers={"Content-Type": "application/json"},
            )
            start_body = json.loads(res_start.data.decode("utf-8"))
            self.assertEqual(start_body["status"], "success")
            self.assertEqual(start_body["run"]["status"], "completed")
            self.assertEqual(len(start_body["run"]["artifacts"]), 1)

            res_runs = app.request("/api/work/runs?limit=10", method="GET")
            runs_body = json.loads(res_runs.data.decode("utf-8"))
            self.assertEqual(len(runs_body["runs"]), 1)


if __name__ == "__main__":
    unittest.main()
