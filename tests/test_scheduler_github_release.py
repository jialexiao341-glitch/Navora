import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from agent.memory.conversation_store import ConversationStore
from agent.tools.scheduler import integration
from agent.tools.scheduler.github_release import fetch_latest_release
from agent.tools.scheduler.scheduler_service import SchedulerService
from agent.tools.scheduler.scheduler_tool import SchedulerTool
from agent.tools.scheduler.task_store import TaskStore
from bridge.context import Context


class GitHubReleaseWatchTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = str(Path(directory.name) / "tasks.json")
        self.store = TaskStore(self.path)
        self.tool = SchedulerTool({"channel_type": "web"})
        self.tool.task_store = self.store
        self.tool.current_context = Context(kwargs={
            "channel_type": "web", "receiver": "chat", "session_id": "chat",
        })

    def create_watch(self, repo="https://github.com/owner/project"):
        result = self.tool.execute({"action": "create", "github_repo": repo})
        self.assertEqual(result.status, "success", result.result)
        self.assertIn("owner/project", result.display)
        task, = self.store.list_tasks()
        self.assertEqual(task["action"]["repository"], "owner/project")
        self.assertEqual(task["schedule"]["seconds"], 3600)
        return task["id"]

    def test_create_rejects_other_hosts(self):
        result = self.tool.execute({
            "action": "create", "github_repo": "https://example.com/owner/project",
        })
        self.assertEqual(result.status, "error")
        self.assertEqual(self.store.list_tasks(), [])

    def test_catches_up_after_a_long_shutdown(self):
        task = self.store.get_task(self.create_watch())
        now = datetime.now()
        task["next_run_at"] = (now - timedelta(days=1)).isoformat()
        service = SchedulerService(self.store, Mock())
        self.assertTrue(service._is_task_due(task, now))

    def test_release_check_distinguishes_a_missing_release_from_a_missing_repo(self):
        with patch("agent.tools.scheduler.github_release.requests.get") as get:
            get.side_effect = [Mock(status_code=404), Mock(status_code=200)]
            self.assertIsNone(fetch_latest_release("owner/project"))
            self.assertFalse(get.call_args.kwargs["allow_redirects"])
            get.side_effect = [Mock(status_code=404), Mock(status_code=404)]
            with self.assertRaisesRegex(ValueError, "HTTP 404"):
                fetch_latest_release("owner/project")

    def test_notification_query_only_returns_completed_runs(self):
        ledger = ConversationStore(Path(self.path).parent / "runs.db")
        for run_id in ("finished", "running"):
            self.assertTrue(ledger.create_run(run_id, task_source="scheduler"))
        ledger.finish_run("finished", status="done")
        finished = ledger.list_runs(task_source="scheduler", finished_since=0)
        self.assertEqual([r["run_id"] for r in finished], ["finished"])
        self.assertEqual(ledger.list_runs(finished_since=finished[0]["ended_at"]), [])

    def test_baseline_empty_repository_retry_and_restart(self):
        task_id = self.create_watch()
        release = {"id": 42, "tag": "v1.0", "url": "https://github.com/owner/project/releases/tag/v1.0"}
        channel = Mock(request_to_session={})
        channel.send.side_effect = [RuntimeError("channel unavailable"), None]
        bridge = Mock()
        ledger = Mock()
        with (
            patch.object(integration, "_is_channel_ready", return_value=True),
            patch.object(integration, "_record_scheduler_run", return_value=(ledger, "run-id")),
            patch.object(integration, "get_task_store", side_effect=lambda: self.store),
            patch.object(integration, "fetch_latest_release", side_effect=[None, ValueError("offline"), release, release, release]),
            patch.object(integration, "_resolve_delivery_channel", return_value=channel),
        ):
            def run():
                return integration._run_scheduled_task(self.store.get_task(task_id), bridge, "agent")

            self.assertTrue(run())
            self.assertIsNone(self.store.get_task(task_id)["watch_state"]["release"])
            self.assertTrue(run())
            self.assertEqual(ledger.finish_run.call_args.kwargs["error"], "offline")
            channel.send.assert_not_called()
            self.assertFalse(run())
            self.assertIsNone(self.store.get_task(task_id)["watch_state"]["release"])
            self.assertTrue(run())
            notice, context = channel.send.call_args.args
            self.assertIn(release["url"], notice.content)
            self.assertEqual(context["receiver"], "chat")
            self.assertIn(release["tag"], ledger.finish_run.call_args.kwargs["extras"]["output_preview"])
            bridge.remember_scheduled_output.assert_called_once()
            self.assertEqual(bridge.remember_scheduled_output.call_args.args[0], "chat")
            self.store = TaskStore(self.path)
            self.assertTrue(run())
            self.assertEqual(channel.send.call_count, 2)
            self.assertEqual(self.store.get_task(task_id)["watch_state"]["release"], release)
