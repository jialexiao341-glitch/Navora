# encoding:utf-8
"""Tests for P0 Sprint 2: Passive Connectors (Local Folder, GitHub, IMAP),
noise pre-filtering, incremental cursors, todo extraction, and Web APIs."""

from __future__ import annotations

import json
import tempfile
import unittest
from email.message import EmailMessage
from pathlib import Path
from unittest.mock import patch

from agent.connectors.github_connector import GitHubConnector
from agent.connectors.imap_connector import ImapEmailConnector
from agent.connectors.runner import (
    ConnectorRunner,
    get_connector_runner,
    get_connector_store,
    reset_connectors,
)
from agent.connectors.store import ConnectorStore
from agent.todo.service import get_todo_store, reset_todo_store


class _FakeImapClient:
    def __init__(self, messages_by_uid: dict[int, bytes]):
        self._msgs = messages_by_uid

    def login(self, user, pwd):
        return "OK", [b"logged in"]

    def select(self, mailbox, readonly=True):
        return "OK", [b"1"]

    def uid(self, cmd, *args):
        if cmd == "SEARCH":
            uids = " ".join(str(u) for u in sorted(self._msgs.keys())).encode("ascii")
            return "OK", [uids]
        if cmd == "FETCH":
            uid = int(args[0])
            raw = self._msgs[uid]
            return "OK", [(b"1 (RFC822)", raw)]
        return "NO", []

    def logout(self):
        return "BYE", []


class TestConnectors(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.workspace = Path(self._tmp.name)
        reset_connectors()
        reset_todo_store()

    def tearDown(self):
        reset_connectors()
        reset_todo_store()
        self._tmp.cleanup()

    def test_local_folder_incremental_sync_and_todo_extraction(self):
        notes_dir = self.workspace / "notes"
        notes_dir.mkdir()
        note = notes_dir / "q4-plan.md"
        note.write_text(
            "# 移动端改版\n- 待办：确认交互稿并签署场地合同，2026-12-26 17:00 截止，见 场地预订协议.pdf\n",
            encoding="utf-8",
        )

        store = get_connector_store(self.workspace)
        runner = get_connector_runner(self.workspace)
        conn = store.create_connector(
            "local_folder", "项目笔记", {"path": str(notes_dir)}
        )

        # First sync ingests the note and extracts the todo
        res1 = runner.sync_connector(conn["id"])
        self.assertEqual(res1["status"], "ok")
        self.assertEqual(res1["ingested"], 1)
        self.assertEqual(res1["todos_created"], 1)

        todos = get_todo_store(self.workspace).list_todos(scope="all")
        self.assertEqual(len(todos), 1)
        self.assertEqual(todos[0]["source_type"], "local_folder")
        self.assertIn("场地预订协议.pdf", todos[0]["attachments"])

        # Second sync with unchanged file ingests 0 events
        res2 = runner.sync_connector(conn["id"])
        self.assertEqual(res2["status"], "ok")
        self.assertEqual(res2["ingested"], 0)

    def test_github_connector_noise_filter_and_cursor(self):
        fake_issues = [
            {
                "number": 12,
                "title": "Bump deps",
                "body": "Automated dependency update by dependabot",
                "updated_at": "2026-12-25T08:00:00Z",
                "user": {"login": "dependabot[bot]"},
                "html_url": "https://github.com/acme/demo/pull/12",
                "pull_request": {},
            },
            {
                "number": 15,
                "title": "修复支付回调超时",
                "body": "TODO: 2026-12-26 15:00 前完成修复并合并",
                "updated_at": "2026-12-25T09:00:00Z",
                "user": {"login": "alice"},
                "html_url": "https://github.com/acme/demo/issues/15",
            },
        ]

        store = get_connector_store(self.workspace)
        runner = get_connector_runner(self.workspace)
        conn = store.create_connector(
            "github", "Acme Demo", {"repos": "acme/demo", "token": "ghp_secret"}
        )
        # Masked view must not leak token
        masked = store.get_connector(conn["id"], mask_secrets=True)
        self.assertEqual(masked["config"]["token"], "••••••")

        with patch.object(GitHubConnector, "_request_json", return_value=fake_issues):
            res = runner.sync_connector(conn["id"])

        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["ingested"], 2)
        self.assertEqual(res["todos_created"], 1)

        events = store.list_events(connector_id=conn["id"])
        by_src = {e["source_id"]: e for e in events}
        self.assertEqual(by_src["acme/demo#12"]["dream_status"], "ignored")
        self.assertEqual(by_src["acme/demo#12"]["filter_reason"], "automated_sender")
        self.assertEqual(by_src["acme/demo#15"]["dream_status"], "pending")

        updated_conn = store.get_connector(conn["id"])
        self.assertEqual(updated_conn["cursor"]["since"], "2026-12-25T09:00:00Z")

    def test_github_connector_rate_limit_error_and_token_fallback(self):
        import io
        import urllib.error
        from email.message import Message
        from agent.connectors.github_connector import _resolve_github_token

        # Env token fallback when config token is empty
        with patch.dict("os.environ", {"GITHUB_TOKEN": "ghp_from_env"}, clear=False):
            self.assertEqual(_resolve_github_token(""), "ghp_from_env")
        self.assertEqual(_resolve_github_token("ghp_explicit"), "ghp_explicit")

        # Friendly 403 rate-limit error message
        hdrs = Message()
        hdrs["X-RateLimit-Remaining"] = "0"
        hdrs["X-RateLimit-Reset"] = "4102444800"
        err = urllib.error.HTTPError(
            "https://api.github.com/repos/acme/demo/issues",
            403,
            "rate limit exceeded",
            hdrs,
            io.BytesIO(b'{"message":"API rate limit exceeded for 1.2.3.4"}'),
        )
        conn = GitHubConnector({"repos": "acme/demo"})
        with patch("agent.connectors.github_connector._resolve_github_token", return_value=""), \
             patch.object(GitHubConnector, "_request_json", side_effect=err):
            res = conn.sync({})
        self.assertIn("匿名限流已用完", res.error)
        self.assertIn("Personal Access Token", res.error)

    def test_imap_connector_uid_cursor_and_otp_filter(self):
        otp_msg = EmailMessage()
        otp_msg["Subject"] = "您的登录验证码"
        otp_msg["From"] = "noreply@example.com"
        otp_msg.set_content("您的验证码是 123456，5分钟内有效。")

        real_msg = EmailMessage()
        real_msg["Subject"] = "场地合同签署提醒"
        real_msg["From"] = "nina@company.com"
        real_msg.set_content("待办：今天 17:00 截止签署场地合同，请查收附件。")
        real_msg.add_attachment(b"pdfbytes", maintype="application", subtype="pdf", filename="场地预订协议.pdf")

        fake_client = _FakeImapClient({101: otp_msg.as_bytes(), 102: real_msg.as_bytes()})

        store = get_connector_store(self.workspace)
        runner = get_connector_runner(self.workspace)
        conn = store.create_connector(
            "imap_email",
            "工作邮箱",
            {"host": "imap.example.com", "username": "me@example.com", "password": "secret"},
        )

        with patch.object(ImapEmailConnector, "_open_imap", return_value=fake_client):
            res = runner.sync_connector(conn["id"])

        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["ingested"], 2)
        self.assertEqual(res["todos_created"], 1)

        events = store.list_events(connector_id=conn["id"])
        by_title = {e["title"]: e for e in events}
        self.assertEqual(by_title["您的登录验证码"]["dream_status"], "ignored")
        self.assertEqual(by_title["场地合同签署提醒"]["dream_status"], "pending")
        self.assertIn("场地预订协议.pdf", by_title["场地合同签署提醒"]["attachments"])

        updated_conn = store.get_connector(conn["id"])
        self.assertEqual(updated_conn["cursor"]["last_uid"], 102)

    def test_connectors_web_api_roundtrip(self):
        from channel.web.web_channel import build_app

        notes_dir = self.workspace / "docs_in"
        notes_dir.mkdir()
        (notes_dir / "memo.md").write_text("TODO: 2026-12-28 10:00 提交采购预算\n", encoding="utf-8")

        app = build_app()
        with patch("common.state_dir.shared_root", return_value=self.workspace), \
             patch("channel.web.api.connectors._require_auth", return_value=None), \
             patch("agent.connectors.runner.start_connector_background_loop", return_value=None):
            res = app.request(
                "/api/connectors",
                method="POST",
                data=json.dumps({
                    "connector_type": "local_folder",
                    "name": "本地目录",
                    "config": {"path": str(notes_dir)},
                }),
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(res.status.split()[0], "200")
            body = json.loads(res.data.decode("utf-8"))
            self.assertEqual(body["status"], "success")
            cid = body["connector"]["id"]

            res_sync = app.request(
                "/api/connectors/sync",
                method="POST",
                data=json.dumps({"id": cid}),
                headers={"Content-Type": "application/json"},
            )
            sync_body = json.loads(res_sync.data.decode("utf-8"))
            self.assertEqual(sync_body["status"], "success")
            self.assertEqual(sync_body["result"]["ingested"], 1)
            self.assertEqual(sync_body["result"]["todos_created"], 1)

            res_ev = app.request("/api/connectors/events?limit=10", method="GET")
            ev_body = json.loads(res_ev.data.decode("utf-8"))
            self.assertEqual(len(ev_body["events"]), 1)

    def test_notion_connector_incremental_sync_and_blocks(self):
        from agent.connectors.notion_connector import NotionConnector

        search_resp = {
            "results": [
                {
                    "id": "page-1",
                    "url": "https://notion.so/page-1",
                    "last_edited_time": "2026-12-25T12:00:00.000Z",
                    "last_edited_by": {"name": "Nina"},
                    "properties": {
                        "Name": {
                            "type": "title",
                            "title": [{"plain_text": "移动端改版评审纪要"}],
                        }
                    },
                }
            ]
        }
        blocks_resp = {
            "results": [
                {
                    "type": "to_do",
                    "to_do": {
                        "checked": False,
                        "rich_text": [{"plain_text": "待办：2026-12-27 18:00 前提交交互终稿"}],
                    },
                }
            ]
        }

        def fake_req(method, path, token, payload=None):
            if path == "/search":
                return search_resp
            return blocks_resp

        store = get_connector_store(self.workspace)
        runner = get_connector_runner(self.workspace)
        conn = store.create_connector("notion", "工作区 Notion", {"token": "ntn_secret_123"})
        self.assertEqual(store.get_connector(conn["id"], mask_secrets=True)["config"]["token"], "••••••")

        with patch.object(NotionConnector, "_request_json", side_effect=fake_req):
            res1 = runner.sync_connector(conn["id"])
            res2 = runner.sync_connector(conn["id"])

        self.assertEqual(res1["status"], "ok")
        self.assertEqual(res1["ingested"], 1)
        self.assertEqual(res1["todos_created"], 1)
        # Second sync skips unchanged last_edited_time
        self.assertEqual(res2["ingested"], 0)

    def test_feishu_connector_chats_and_docx_sync(self):
        from agent.connectors.feishu_connector import FeishuConnector

        def fake_req(method, path, *, token="", payload=None):
            if "tenant_access_token" in path:
                return {"code": 0, "tenant_access_token": "t-feishu-token"}
            if path.startswith("/im/v1/messages"):
                return {
                    "code": 0,
                    "data": {
                        "items": [
                            {
                                "message_id": "om_1001",
                                "msg_type": "text",
                                "create_time": "1766654400000",
                                "sender": {"id": "ou_nina", "sender_type": "user"},
                                "body": {"content": json.dumps({"text": "待办：2026-12-28 17:00 截止签署场地合同"})},
                            },
                            {
                                "message_id": "om_bot",
                                "msg_type": "text",
                                "create_time": "1766654410000",
                                "sender": {"id": "cli_bot", "sender_type": "app"},
                                "body": {"content": json.dumps({"text": "机器人通知"})},
                            },
                        ]
                    },
                }
            if "/docx/v1/documents/" in path:
                return {"code": 0, "data": {"content": "项目周会纪要\n本周完成全源采集闭环与图谱检索。"}}
            return {"code": 0, "data": {}}

        store = get_connector_store(self.workspace)
        runner = get_connector_runner(self.workspace)
        conn = store.create_connector(
            "feishu",
            "核心研发群",
            {
                "app_id": "cli_demo",
                "app_secret": "sec_demo",
                "chat_ids": "oc_group1",
                "doc_tokens": "doxcn123",
            },
        )
        masked = store.get_connector(conn["id"], mask_secrets=True)
        self.assertEqual(masked["config"]["app_secret"], "••••••")

        with patch.object(FeishuConnector, "_request_json", side_effect=fake_req):
            res = runner.sync_connector(conn["id"])

        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["ingested"], 2)
        self.assertEqual(res["todos_created"], 1)


if __name__ == "__main__":
    unittest.main()
