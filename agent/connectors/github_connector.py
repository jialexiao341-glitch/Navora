"""GitHub passive connector: incrementally pulls issues & PRs via REST API v3."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, List

from agent.connectors.base import BaseConnector, RawEventDraft, SyncResult


def _parse_iso_ts(value: str) -> float:
    if not value:
        return 0.0
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


class GitHubConnector(BaseConnector):
    """Fetches updated issues & pull requests from configured GitHub repos."""

    connector_type = "github"

    def _request_json(self, url: str, token: str) -> Any:
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "Navora-Connector/1.0",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8", errors="ignore"))

    def sync(self, cursor: Dict[str, Any]) -> SyncResult:
        token = (self.config.get("token") or "").strip()
        raw_repos = self.config.get("repos") or ""
        if isinstance(raw_repos, str):
            repos = [r.strip() for r in raw_repos.replace("\n", ",").split(",") if "/" in r.strip()]
        elif isinstance(raw_repos, list):
            repos = [str(r).strip() for r in raw_repos if "/" in str(r).strip()]
        else:
            repos = []

        if not repos:
            return SyncResult(error="repos is required (e.g. owner/repo)")

        since = (cursor.get("since") or "").strip()
        include_commits = self.config.get("include_commits", True)
        max_updated = since
        events: List[RawEventDraft] = []
        scanned = 0

        for repo in repos[:10]:
            qs = {"state": "open", "sort": "updated", "direction": "desc", "per_page": "30"}
            if since:
                qs["since"] = since
            url = f"https://api.github.com/repos/{repo}/issues?{urllib.parse.urlencode(qs)}"
            try:
                items = self._request_json(url, token)
            except urllib.error.HTTPError as e:
                return SyncResult(error=f"GitHub API HTTP {e.code} for {repo}")
            except Exception as e:
                return SyncResult(error=f"GitHub API error for {repo}: {e}")

            if isinstance(items, list):
                for item in items:
                    scanned += 1
                    num = item.get("number")
                    title = str(item.get("title") or "").strip()
                    body = str(item.get("body") or "").strip()
                    updated_at = str(item.get("updated_at") or "")
                    if updated_at and updated_at > max_updated:
                        max_updated = updated_at
                    user_obj = item.get("user") or {}
                    author = str(user_obj.get("login") or "")
                    is_pr = "pull_request" in item
                    kind = "pr" if is_pr else "issue"
                    events.append(
                        RawEventDraft(
                            source=self.connector_type,
                            source_id=f"{repo}#{num}",
                            event_type=f"github_{kind}",
                            title=f"[{repo} #{num}] {title}",
                            content=body[:6000] or title,
                            author=author,
                            url=str(item.get("html_url") or ""),
                            occurred_at=_parse_iso_ts(updated_at),
                        )
                    )

            if include_commits:
                c_qs = {"per_page": "15"}
                if since:
                    c_qs["since"] = since
                c_url = f"https://api.github.com/repos/{repo}/commits?{urllib.parse.urlencode(c_qs)}"
                try:
                    commits = self._request_json(c_url, token)
                except Exception:
                    commits = []
                if isinstance(commits, list):
                    for cm in commits:
                        sha = str(cm.get("sha") or "")[:10]
                        if not sha:
                            continue
                        scanned += 1
                        commit_obj = cm.get("commit") or {}
                        msg = str(commit_obj.get("message") or "").strip()
                        first_line = msg.splitlines()[0] if msg else sha
                        author_meta = commit_obj.get("author") or {}
                        gh_author = (cm.get("author") or {}).get("login") or author_meta.get("name") or ""
                        c_date = str(author_meta.get("date") or "")
                        if c_date and c_date > max_updated:
                            max_updated = c_date
                        events.append(
                            RawEventDraft(
                                source=self.connector_type,
                                source_id=f"{repo}@{sha}",
                                event_type="github_commit",
                                title=f"[{repo}] {first_line[:120]}",
                                content=msg[:4000] or first_line,
                                author=str(gh_author),
                                url=str(cm.get("html_url") or ""),
                                occurred_at=_parse_iso_ts(c_date),
                            )
                        )

        next_since = max_updated or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return SyncResult(
            events=events,
            next_cursor={"since": next_since},
            scanned_count=scanned,
        )
