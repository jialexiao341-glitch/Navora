import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from agent.tools.scheduler import integration
from agent.tools.scheduler.feed_watch import parse_feed
from agent.tools.scheduler.scheduler_tool import SchedulerTool
from agent.tools.scheduler.task_store import TaskStore
from bridge.context import Context


class FeedWatchTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = str(Path(directory.name) / "tasks.json")
        self.store = TaskStore(self.path)
        self.tool = SchedulerTool({"channel_type": "web"})
        self.tool.task_store = self.store
        self.tool.current_context = Context(kwargs={"receiver": "chat", "session_id": "chat"})

    def create_watch(self):
        result = self.tool.execute({
            "action": "create",
            "feed_url": "https://example.org/news.xml",
        })
        self.assertEqual(result.status, "success", result.result)
        task, = self.store.list_tasks()
        return task

    def test_feed_watch_created_via_chat_tool(self):
        task = self.create_watch()
        self.assertEqual(task["action"]["type"], "feed_watch")
        self.assertEqual(task["action"]["feed_url"], "https://example.org/news.xml")
        self.assertEqual(task["schedule"]["seconds"], 3600)

    def test_update_filters_preserves_baseline_and_only_matches_new_entries(self):
        task = self.create_watch()
        task_id = task["id"]
        old = {"id": "old", "title": "Artemis archive", "url": ""}
        state, _ = integration._feed_observation([old], None)
        self.store.save_watch_state(task_id, task["action"], state)
        result = self.tool.execute({
            "action": "set_feed_filters",
            "task_id": task_id,
            "include_keywords": [" Artemis ", "ARTEMIS"],
            "exclude_keywords": ["APOD", "/image-article/"],
        })
        self.assertEqual(result.status, "success", result.result)
        task = self.store.get_task(task_id)
        self.assertEqual(task["watch_state"], state)
        self.assertEqual(task["action"]["include_keywords"], ["Artemis"])
        entries = [
            old,
            {"id": "ok", "title": "Mission brief", "summary": "The ARTEMIS program", "url": ""},
            {"id": "noise", "title": "Astronomy update", "url": ""},
            {"id": "photo", "title": "Artemis photo", "url": "https://example.org/image-article/pic"},
        ]
        after, message = integration._feed_observation(entries, state, task["action"])
        self.assertIn("Mission brief", message)
        self.assertNotIn("Artemis archive", message)
        self.assertNotIn("Astronomy update", message)
        self.assertNotIn("Artemis photo", message)
        self.assertEqual(set(after["seen_entry_ids"]), {"old", "ok", "noise", "photo"})
        self.assertEqual(integration._feed_observation(entries, after, {})[1], "")

    def test_read_only_session_cannot_change_filters(self):
        from agent.permission.policy import READ_ONLY, check_tool_call

        self.assertFalse(check_tool_call(READ_ONLY, "scheduler", {"action": "set_feed_filters"}))

    def test_first_check_is_quiet_and_updates_are_grouped_once_across_restart(self):
        task_id = self.create_watch()["id"]
        old = {"id": "old", "title": "Old", "url": ""}
        updated = [
            {"id": "two", "title": "Second [article]", "url": "https://example.org/two"},
            {"id": "one", "title": "First article", "url": "https://example.org/one"},
            old,
        ]
        with (
            patch.object(integration, "_is_channel_ready", return_value=True),
            patch.object(integration, "_record_scheduler_run", return_value=None),
            patch.object(integration, "get_task_store", side_effect=lambda: self.store),
            patch.object(integration, "fetch_feed", side_effect=[[old], ValueError("offline"), updated, updated]),
            patch.object(integration, "_execute_send_message", return_value=True) as send,
        ):
            def run():
                return integration._run_scheduled_task(self.store.get_task(task_id), Mock(), "agent")

            self.assertTrue(run())
            self.assertTrue(run())
            self.assertEqual(self.store.get_task(task_id)["watch_state"]["latest_entry"], old)
            send.assert_not_called()
            self.assertTrue(run())
            message = send.call_args.args[0]["action"]["content"]
            self.assertIn("2 条更新", message)
            self.assertIn(r"Second \[article\]", message)
            self.assertIn("https://example.org/one", message)
            self.store = TaskStore(self.path)
            self.assertTrue(run())
            send.assert_called_once()

    def test_parses_rss_and_atom_identifiers_and_relative_links(self):
        rss = b"""<rss version="2.0"><channel>
          <item><title>Example</title><guid>stable</guid><link>/article</link></item>
          <item><title>Duplicate</title><guid>stable</guid></item>
        </channel></rss>"""
        atom = b"""<feed xmlns="http://www.w3.org/2005/Atom" xml:base="https://example.org/blog/">
          <entry><title>Example</title><id>stable</id><link href="item(1)"/></entry>
        </feed>"""
        rss_entry, = parse_feed(rss, "https://example.org/rss.xml")
        atom_entry, = parse_feed(atom, "https://example.org/atom.xml")
        self.assertEqual(rss_entry["id"], atom_entry["id"])
        self.assertEqual(rss_entry["url"], "https://example.org/article")
        self.assertEqual(atom_entry["url"], "https://example.org/blog/item%281%29")

    def test_rejects_dtds_even_in_utf16(self):
        data = '<!DOCTYPE rss [<!ENTITY item "expanded">]><rss><channel>&item;</channel></rss>'
        with self.assertRaisesRegex(ValueError, "DTD"):
            parse_feed(data.encode("utf-16"), "https://example.org/rss.xml")

    def test_does_not_connect_to_local_sources(self):
        from config import conf

        with patch("agent.tools.scheduler.feed_watch.safe_get") as get:
            with patch.dict(conf(), {"scheduler_trusted_feed_domains": ["127.0.0.1"]}):
                with self.assertRaisesRegex(ValueError, "non-public"):
                    integration.fetch_feed("http://127.0.0.1/feed.xml")
            get.assert_not_called()
