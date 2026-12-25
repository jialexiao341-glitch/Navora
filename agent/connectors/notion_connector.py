"""Notion passive connector: incrementally pulls updated pages via Notion REST API v1."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, List

from agent.connectors.base import BaseConnector, RawEventDraft, SyncResult

NOTION_API_BASE = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"


def _parse_iso_ts(value: str) -> float:
    if not value:
        return 0.0
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _extract_rich_text(items: Any) -> str:
    if not isinstance(items, list):
        return ""
    parts: List[str] = []
    for item in items:
        if isinstance(item, dict):
            txt = item.get("plain_text") or (item.get("text") or {}).get("content") or ""
            if txt:
                parts.append(str(txt))
    return "".join(parts).strip()


def _extract_page_title(page: Dict[str, Any]) -> str:
    props = page.get("properties")
    if isinstance(props, dict):
        for prop in props.values():
            if isinstance(prop, dict) and prop.get("type") == "title":
                title = _extract_rich_text(prop.get("title"))
                if title:
                    return title
    title_arr = page.get("title")
    if isinstance(title_arr, list):
        title = _extract_rich_text(title_arr)
        if title:
            return title
    return str(page.get("id") or "Untitled Notion Page")


def _extract_block_text(block: Dict[str, Any]) -> str:
    btype = str(block.get("type") or "")
    body = block.get(btype)
    if not isinstance(body, dict):
        return ""
    text = _extract_rich_text(body.get("rich_text"))
    if not text:
        return ""
    if btype == "to_do":
        mark = "[x]" if body.get("checked") else "[ ]"
        return f"- {mark} {text}"
    if btype in ("bulleted_list_item", "numbered_list_item"):
        return f"- {text}"
    return text


class NotionConnector(BaseConnector):
    """Incrementally fetches edited Notion pages and their top text blocks."""

    connector_type = "notion"

    def _request_json(
        self,
        method: str,
        path: str,
        token: str,
        payload: Dict[str, Any] | None = None,
    ) -> Any:
        headers = {
            "Authorization": f"Bearer {token}",
            "Notion-Version": NOTION_VERSION,
            "Accept": "application/json",
            "User-Agent": "Navora-Connector/1.0",
        }
        data = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"{NOTION_API_BASE}{path}",
            data=data,
            headers=headers,
            method=method,
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8", errors="ignore"))

    def sync(self, cursor: Dict[str, Any]) -> SyncResult:
        token = (self.config.get("token") or os.environ.get("NOTION_TOKEN") or "").strip()
        if not token:
            return SyncResult(error="Notion Integration Token 不能为空（可在 notion.so/my-integrations 创建）")

        query = (self.config.get("query") or "").strip()
        last_edited_cursor = (cursor.get("last_edited_time") or "").strip()
        search_body: Dict[str, Any] = {
            "filter": {"value": "page", "property": "object"},
            "sort": {"direction": "descending", "timestamp": "last_edited_time"},
            "page_size": 25,
        }
        if query:
            search_body["query"] = query

        try:
            resp = self._request_json("POST", "/search", token, search_body)
        except urllib.error.HTTPError as e:
            if e.code == 401:
                return SyncResult(error="Notion Token 无效或已失效，请检查 Integration Secret")
            if e.code == 403:
                return SyncResult(error="Notion 无访问权限，请确认已在页面右上角 Connections 授权该 Integration")
            return SyncResult(error=f"Notion API HTTP {e.code}")
        except Exception as e:
            return SyncResult(error=f"Notion API error: {e}")

        results = resp.get("results") if isinstance(resp, dict) else []
        if not isinstance(results, list):
            results = []

        max_edited = last_edited_cursor
        events: List[RawEventDraft] = []
        scanned = 0

        for page in results:
            if not isinstance(page, dict):
                continue
            scanned += 1
            edited_time = str(page.get("last_edited_time") or "").strip()
            if last_edited_cursor and edited_time and edited_time <= last_edited_cursor:
                continue
            if edited_time and edited_time > max_edited:
                max_edited = edited_time

            page_id = str(page.get("id") or "").strip()
            if not page_id:
                continue
            title = _extract_page_title(page)
            url = str(page.get("url") or "")
            author_obj = page.get("last_edited_by") or {}
            author = str(author_obj.get("name") or author_obj.get("id") or "")

            block_lines: List[str] = []
            try:
                blk_resp = self._request_json("GET", f"/blocks/{page_id}/children?page_size=25", token)
                for blk in (blk_resp.get("results") if isinstance(blk_resp, dict) else []) or []:
                    if isinstance(blk, dict):
                        line = _extract_block_text(blk)
                        if line:
                            block_lines.append(line)
            except Exception:
                pass

            content = "\n".join(block_lines)[:6000] or title
            events.append(
                RawEventDraft(
                    source=self.connector_type,
                    source_id=f"{page_id}@{edited_time or '0'}",
                    event_type="notion_page",
                    title=title[:120],
                    content=content,
                    author=author,
                    url=url,
                    occurred_at=_parse_iso_ts(edited_time),
                )
            )

        next_edited = max_edited or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return SyncResult(
            events=events,
            next_cursor={"last_edited_time": next_edited},
            scanned_count=scanned,
        )
