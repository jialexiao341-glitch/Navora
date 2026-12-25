"""Feishu (Lark) passive connector: incrementally pulls group messages & docx via Open API."""

from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List

from agent.connectors.base import BaseConnector, RawEventDraft, SyncResult

FEISHU_API_BASE = "https://open.feishu.cn/open-apis"


def _parse_feishu_message_content(msg_type: str, raw_content: str) -> str:
    """Extract readable text from Feishu text/post message JSON content."""
    if not raw_content:
        return ""
    try:
        obj = json.loads(raw_content)
    except (TypeError, ValueError):
        return raw_content.strip()
    if not isinstance(obj, dict):
        return ""
    if msg_type == "text":
        return str(obj.get("text") or "").strip()
    if msg_type == "post":
        parts: List[str] = []
        title = str(obj.get("title") or "").strip()
        if title:
            parts.append(title)
        for para in obj.get("content") or []:
            if not isinstance(para, list):
                continue
            line_parts = [
                str(el.get("text") or "")
                for el in para
                if isinstance(el, dict) and el.get("text")
            ]
            if line_parts:
                parts.append("".join(line_parts).strip())
        return "\n".join(parts).strip()
    return ""


class FeishuConnector(BaseConnector):
    """Incrementally pulls messages from whitelisted Feishu chats and optional Docx pages."""

    connector_type = "feishu"

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        token: str = "",
        payload: Dict[str, Any] | None = None,
    ) -> Any:
        headers = {
            "Accept": "application/json",
            "User-Agent": "Navora-Connector/1.0",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = None
        if payload is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
            data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"{FEISHU_API_BASE}{path}",
            data=data,
            headers=headers,
            method=method,
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8", errors="ignore"))

    def _get_tenant_token(self, app_id: str, app_secret: str) -> str:
        resp = self._request_json(
            "POST",
            "/auth/v3/tenant_access_token/internal",
            payload={"app_id": app_id, "app_secret": app_secret},
        )
        if not isinstance(resp, dict) or resp.get("code", 0) != 0:
            msg = resp.get("msg") if isinstance(resp, dict) else "invalid response"
            raise RuntimeError(f"飞书鉴权失败: {msg}")
        token = str(resp.get("tenant_access_token") or "").strip()
        if not token:
            raise RuntimeError("飞书未返回 tenant_access_token")
        return token

    def sync(self, cursor: Dict[str, Any]) -> SyncResult:
        app_id = (self.config.get("app_id") or os.environ.get("FEISHU_APP_ID") or "").strip()
        app_secret = (self.config.get("app_secret") or os.environ.get("FEISHU_APP_SECRET") or "").strip()
        raw_chats = self.config.get("chat_ids") or ""
        raw_docs = self.config.get("doc_tokens") or ""

        chat_ids = [c.strip() for c in str(raw_chats).replace("\n", ",").split(",") if c.strip()]
        doc_tokens = [d.strip() for d in str(raw_docs).replace("\n", ",").split(",") if d.strip()]

        if not app_id or not app_secret:
            return SyncResult(error="飞书 App ID 与 App Secret 不能为空")
        if not chat_ids and not doc_tokens:
            return SyncResult(error="请至少填写一个飞书群聊 ID (chat_ids) 或云文档 Token (doc_tokens)")

        try:
            tenant_token = self._get_tenant_token(app_id, app_secret)
        except urllib.error.HTTPError as e:
            return SyncResult(error=f"飞书鉴权 HTTP {e.code}")
        except Exception as e:
            return SyncResult(error=str(e))

        last_ts = int(cursor.get("last_ts") or 0)
        doc_hashes: Dict[str, str] = (
            dict(cursor.get("doc_hashes") or {})
            if isinstance(cursor.get("doc_hashes"), dict)
            else {}
        )
        max_ts = last_ts
        events: List[RawEventDraft] = []
        scanned = 0

        # 1. Incremental chat messages
        for cid in chat_ids[:10]:
            qs: Dict[str, str] = {
                "container_id_type": "chat",
                "container_id": cid,
                "page_size": "30",
            }
            if last_ts > 0:
                qs["start_time"] = str(last_ts)
            try:
                resp = self._request_json(
                    "GET",
                    f"/im/v1/messages?{urllib.parse.urlencode(qs)}",
                    token=tenant_token,
                )
            except urllib.error.HTTPError as e:
                return SyncResult(error=f"飞书消息拉取 HTTP {e.code} (chat={cid})")
            except Exception as e:
                return SyncResult(error=f"飞书消息拉取失败 ({cid}): {e}")

            if isinstance(resp, dict) and resp.get("code", 0) != 0:
                return SyncResult(error=f"飞书 API 错误 ({cid}): {resp.get('msg') or resp.get('code')}")

            items = ((resp.get("data") or {}).get("items") if isinstance(resp, dict) else []) or []
            for item in items:
                if not isinstance(item, dict):
                    continue
                scanned += 1
                msg_id = str(item.get("message_id") or "").strip()
                msg_type = str(item.get("msg_type") or "")
                sender = item.get("sender") or {}
                if sender.get("sender_type") == "app":
                    continue
                body = item.get("body") or {}
                text = _parse_feishu_message_content(msg_type, str(body.get("content") or ""))
                if not text or not msg_id:
                    continue
                create_ms = int(str(item.get("create_time") or "0") or 0)
                create_sec = create_ms // 1000 if create_ms > 10**11 else create_ms
                if create_sec > max_ts:
                    max_ts = create_sec
                first_line = text.splitlines()[0][:100]
                events.append(
                    RawEventDraft(
                        source=self.connector_type,
                        source_id=f"msg:{msg_id}",
                        event_type="feishu_message",
                        title=f"[飞书] {first_line[:40]}" if "\n" in text else f"[飞书群 {cid[-6:]}]",
                        content=text[:5000],
                        author=str(sender.get("id") or ""),
                        occurred_at=float(create_sec or time.time()),
                    )
                )

        # 2. Optional Feishu Docx raw content
        for doc_id in doc_tokens[:10]:
            try:
                resp = self._request_json(
                    "GET",
                    f"/docx/v1/documents/{urllib.parse.quote(doc_id)}/raw_content",
                    token=tenant_token,
                )
            except Exception:
                continue
            if not isinstance(resp, dict) or resp.get("code", 0) != 0:
                continue
            scanned += 1
            content = str((resp.get("data") or {}).get("content") or "").strip()
            if not content:
                continue
            digest = hashlib.sha256(content.encode("utf-8", errors="ignore")).hexdigest()[:16]
            if doc_hashes.get(doc_id) == digest:
                continue
            doc_hashes[doc_id] = digest
            first_line = content.splitlines()[0][:100]
            events.append(
                RawEventDraft(
                    source=self.connector_type,
                    source_id=f"docx:{doc_id}@{digest}",
                    event_type="feishu_docx",
                    title=f"[飞书文档] {first_line}",
                    content=content[:6000],
                    url=f"https://feishu.cn/docx/{doc_id}",
                    occurred_at=time.time(),
                )
            )

        next_cursor: Dict[str, Any] = {"last_ts": max_ts or int(time.time())}
        if doc_hashes:
            next_cursor["doc_hashes"] = doc_hashes
        return SyncResult(
            events=events,
            next_cursor=next_cursor,
            scanned_count=scanned,
        )
