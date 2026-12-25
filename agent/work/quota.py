"""Account quota fetcher (Antigravity `agy usage --json`) and local token summary."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from agent.work.workers import _find_agy_cli, build_cli_env

_quota_lock = threading.Lock()
_quota_cache: Optional[Dict[str, Any]] = None
_quota_cache_ts: float = 0.0
_CACHE_TTL_SECONDS = 60.0


def format_reset_countdown(reset_iso: str, now_utc: Optional[datetime] = None) -> str:
    """Format ISO-8601 UTC reset timestamp as 'Resets in 2d 3h' or 'Resets in 3h 21m'."""
    if not reset_iso:
        return ""
    try:
        dt = datetime.fromisoformat(reset_iso.replace("Z", "+00:00"))
        now = now_utc or datetime.now(timezone.utc)
        delta_sec = int((dt - now).total_seconds())
        if delta_sec <= 0:
            return "Resets soon"
        days, rem = divmod(delta_sec, 86400)
        hours, rem = divmod(rem, 3600)
        minutes = rem // 60
        if days > 0:
            return f"Resets in {days}d {hours}h"
        if hours > 0:
            return f"Resets in {hours}h {minutes}m"
        return f"Resets in {max(1, minutes)}m"
    except Exception:
        return ""


def parse_agy_usage_json(raw_stdout: str, now_utc: Optional[datetime] = None) -> Dict[str, Any]:
    """Parse stdout from `agy usage --json` into normalized quota groups."""
    text = (raw_stdout or "").strip()
    start = text.find("{")
    if start == -1:
        raise ValueError("no JSON object found in agy usage output")
    payload = json.loads(text[start:])
    cmd_data = ((payload.get("command") or {}).get("data")) or {}
    raw_groups = cmd_data.get("groups") or []

    groups: List[Dict[str, Any]] = []
    for g in raw_groups:
        buckets: List[Dict[str, Any]] = []
        for b in g.get("buckets") or []:
            frac = float(b.get("remaining_fraction", 1.0))
            frac = max(0.0, min(1.0, frac))
            pct = int(round(frac * 100))
            window = str(b.get("window") or "")
            label = "Weekly limit" if window == "weekly" else "5h limit" if window == "5h" else str(b.get("name") or window)
            reset_time = str(b.get("reset_time") or "")
            buckets.append(
                {
                    "id": str(b.get("id") or ""),
                    "label": label,
                    "window": window,
                    "remaining_pct": pct,
                    "remaining_fraction": frac,
                    "reset_time": reset_time,
                    "reset_label": format_reset_countdown(reset_time, now_utc=now_utc),
                }
            )
        groups.append(
            {
                "name": str(g.get("name") or ""),
                "description": str(g.get("description") or ""),
                "buckets": buckets,
            }
        )
    return {
        "available": True,
        "source": "antigravity_cli",
        "groups": groups,
        "updated_at": time.time(),
        "error": "",
    }


def fetch_antigravity_quota(*, force_refresh: bool = False, timeout_seconds: int = 25) -> Dict[str, Any]:
    """Fetch live account quota via `agy usage --json` with short TTL caching."""
    global _quota_cache, _quota_cache_ts
    now = time.time()
    with _quota_lock:
        if not force_refresh and _quota_cache is not None and (now - _quota_cache_ts) < _CACHE_TTL_SECONDS:
            return dict(_quota_cache)

    agy_bin = _find_agy_cli()
    if not agy_bin:
        return {
            "available": False,
            "source": "antigravity_cli",
            "groups": [],
            "updated_at": now,
            "error": "未检测到 agy CLI",
        }

    try:
        proc = subprocess.run(
            [agy_bin, "usage", "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
            env=build_cli_env(),
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()[:240]
            return {
                "available": False,
                "source": "antigravity_cli",
                "groups": [],
                "updated_at": time.time(),
                "error": err,
            }
        parsed = parse_agy_usage_json(proc.stdout)
        with _quota_lock:
            _quota_cache = parsed
            _quota_cache_ts = time.time()
        return dict(parsed)
    except Exception as e:
        return {
            "available": False,
            "source": "antigravity_cli",
            "groups": [],
            "updated_at": time.time(),
            "error": str(e),
        }


def reset_quota_cache() -> None:
    global _quota_cache, _quota_cache_ts
    with _quota_lock:
        _quota_cache = None
        _quota_cache_ts = 0.0
