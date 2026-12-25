"""Navora Local MCP Server (JSON-RPC 2.0 over stdio).

Allows external coding agents (Claude Code, Codex CLI, Cursor, etc.) to query
Navora's local SQLite entity graph, todos, passive raw events, and reviews
without stuffing everything into a huge prompt.

Run:
    python -m agent.mcp_server.local_memory_server
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from agent.connectors.runner import get_connector_store
from agent.memory.dream_pipeline import get_graph_store
from agent.review.service import get_review_service
from agent.todo.service import get_todo_store

SERVER_INFO = {"name": "navora-local-memory", "version": "1.0.0"}

TOOLS_SPEC: List[Dict[str, Any]] = [
    {
        "name": "query_memory_graph",
        "description": "Search Navora's local bi-temporal entity & relation memory graph (people, projects, commitments).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Keywords, person or project name"},
                "limit": {"type": "integer", "default": 10},
            },
            "required": ["query"],
        },
    },
    {
        "name": "list_todos",
        "description": "List Navora personal todos filtered by scope (today, inbox, open, done).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "scope": {"type": "string", "default": "today"},
                "limit": {"type": "integer", "default": 30},
            },
        },
    },
    {
        "name": "search_raw_events",
        "description": "List recent passively ingested events from local folders, GitHub, and IMAP emails.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "default": 20},
            },
        },
    },
    {
        "name": "get_latest_review",
        "description": "Get Navora's latest automated daily or weekly review summary.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "period_type": {"type": "string", "enum": ["daily", "weekly"], "default": "daily"},
            },
        },
    },
]


def _call_tool(name: str, args: Dict[str, Any], workspace_dir: Optional[Path] = None) -> Dict[str, Any]:
    if name == "query_memory_graph":
        q = str(args.get("query") or "")
        limit = int(args.get("limit") or 10)
        facts = get_graph_store(workspace_dir).query_facts(q, limit=limit)
        return {"facts": facts}
    if name == "list_todos":
        scope = str(args.get("scope") or "today")
        limit = int(args.get("limit") or 30)
        return {"todos": get_todo_store(workspace_dir).list_todos(scope=scope, limit=limit)}
    if name == "search_raw_events":
        limit = int(args.get("limit") or 20)
        return {"events": get_connector_store(workspace_dir).list_events(limit=limit)}
    if name == "get_latest_review":
        ptype = str(args.get("period_type") or "daily")
        revs = get_review_service(workspace_dir).list_reviews(period_type=ptype, limit=1)
        return {"review": revs[0] if revs else None}
    raise ValueError(f"unknown tool: {name}")


def handle_mcp_request(
    req: Dict[str, Any], *, workspace_dir: Optional[Path] = None
) -> Optional[Dict[str, Any]]:
    """Process one JSON-RPC 2.0 MCP message and return a response dict (or None for notifications)."""
    req_id = req.get("id")
    method = req.get("method") or ""
    params = req.get("params") or {}

    if method == "notifications/initialized":
        return None

    try:
        if method == "initialize":
            result = {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            }
        elif method == "tools/list":
            result = {"tools": TOOLS_SPEC}
        elif method == "tools/call":
            tool_name = str(params.get("name") or "")
            tool_args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
            payload = _call_tool(tool_name, tool_args, workspace_dir=workspace_dir)
            result = {
                "content": [
                    {"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}
                ]
            }
        elif method == "ping":
            result = {}
        else:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }
        return {"jsonrpc": "2.0", "id": req_id, "result": result}
    except Exception as e:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32000, "message": str(e)},
        }


def main() -> None:
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = handle_mcp_request(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
