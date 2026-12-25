"""GitHub passive connector: incrementally pulls issues, PRs & commits via REST API v3."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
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


def _read_git_credential_token() -> str:
    """Read cached github.com token from git credential helper without prompting."""
    if not shutil.which("git"):
        return ""
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "never"
    try:
        proc = subprocess.run(
            ["git", "credential", "fill"],
            input="protocol=https\nhost=github.com\n\n",
            capture_output=True,
            text=True,
            timeout=4,
            env=env,
        )
        if proc.returncode != 0:
            return ""
        for line in proc.stdout.splitlines():
            if line.startswith("password="):
                val = line.split("=", 1)[1].strip()
                if val:
                    return val
    except Exception:
        return ""
    return ""


def _read_gh_cli_token() -> str:
    """Read token from GitHub CLI (`gh auth token`) if installed and logged in."""
    if not shutil.which("gh"):
        return ""
    try:
        proc = subprocess.run(
            ["gh", "auth", "token"],
            capture_output=True,
            text=True,
            timeout=4,
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    except Exception:
        return ""
    return ""


def _resolve_github_token(configured_token: str) -> str:
    """Resolve GitHub token: explicit config -> env -> gh CLI -> git credential."""
    token = (configured_token or "").strip()
    if token:
        return token
    for env_key in ("GITHUB_TOKEN", "GH_TOKEN"):
        val = (os.environ.get(env_key) or "").strip()
        if val:
            return val
    gh_token = _read_gh_cli_token()
    if gh_token:
        return gh_token
    return _read_git_credential_token()


def _format_http_error(err: urllib.error.HTTPError, repo: str, has_token: bool) -> str:
    """Build a human-friendly error message for GitHub HTTP errors."""
    headers = getattr(err, "headers", None) or {}
    remaining = str(headers.get("X-RateLimit-Remaining") or headers.get("x-ratelimit-remaining") or "").strip()
    reset_raw = str(headers.get("X-RateLimit-Reset") or headers.get("x-ratelimit-reset") or "").strip()
    detail_msg = ""
    try:
        body = err.read().decode("utf-8", errors="ignore")
        parsed = json.loads(body) if body else {}
        if isinstance(parsed, dict):
            detail_msg = str(parsed.get("message") or "").strip()
    except Exception:
        detail_msg = ""

    if err.code == 403 and (remaining == "0" or "rate limit" in detail_msg.lower()):
        wait_hint = ""
        if reset_raw.isdigit():
            mins = max(1, int((int(reset_raw) - time.time() + 59) // 60))
            wait_hint = f"，约 {mins} 分钟后重置"
        if not has_token:
            return f"GitHub 匿名限流已用完（60次/小时{wait_hint}），请点击钥匙图标补充 Personal Access Token"
        return f"GitHub API 限流已用完{wait_hint}（{repo}）"
    if err.code == 401:
        return f"GitHub Token 无效或已过期（{repo}），请更新 Personal Access Token"
    if err.code == 404:
        return f"GitHub 仓库不存在或无访问权限（{repo}）"
    suffix = f": {detail_msg}" if detail_msg else ""
    return f"GitHub API HTTP {err.code} for {repo}{suffix}"


class GitHubConnector(BaseConnector):
    """Fetches updated issues, pull requests & commits from configured GitHub repos."""

    connector_type = "github"

    def _request_json(self, url: str, token: str, etag: str = "") -> Any:
        self._last_etag = ""
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "Navora-Connector/1.0",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if etag:
            headers["If-None-Match"] = etag
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                self._last_etag = str(resp.headers.get("ETag") or "").strip()
                return json.loads(resp.read().decode("utf-8", errors="ignore"))
        except urllib.error.HTTPError as e:
            if e.code == 304:
                self._last_etag = etag
                return None
            raise

    def sync(self, cursor: Dict[str, Any]) -> SyncResult:
        token = _resolve_github_token(str(self.config.get("token") or ""))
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
        etags: Dict[str, str] = dict(cursor.get("etags") or {}) if isinstance(cursor.get("etags"), dict) else {}
        include_commits = self.config.get("include_commits", True)
        max_updated = since
        events: List[RawEventDraft] = []
        scanned = 0

        for repo in repos[:10]:
            qs = {"state": "open", "sort": "updated", "direction": "desc", "per_page": "30"}
            if since:
                qs["since"] = since
            url = f"https://api.github.com/repos/{repo}/issues?{urllib.parse.urlencode(qs)}"
            issues_etag_key = f"issues:{repo}"
            self._last_etag = ""
            try:
                prev_etag = etags.get(issues_etag_key, "")
                items = self._request_json(url, token, prev_etag) if prev_etag else self._request_json(url, token)
            except urllib.error.HTTPError as e:
                return SyncResult(error=_format_http_error(e, repo, bool(token)))
            except Exception as e:
                return SyncResult(error=f"GitHub API error for {repo}: {e}")

            if self._last_etag:
                etags[issues_etag_key] = self._last_etag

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
                commits_etag_key = f"commits:{repo}"
                self._last_etag = ""
                try:
                    prev_c_etag = etags.get(commits_etag_key, "")
                    commits = self._request_json(c_url, token, prev_c_etag) if prev_c_etag else self._request_json(c_url, token)
                except Exception:
                    commits = []
                if self._last_etag:
                    etags[commits_etag_key] = self._last_etag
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
        next_cursor: Dict[str, Any] = {"since": next_since}
        if etags:
            next_cursor["etags"] = etags
        return SyncResult(
            events=events,
            next_cursor=next_cursor,
            scanned_count=scanned,
        )
