"""Account quota fetcher (Antigravity `agy usage --json`) and local token summary."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from agent.work.workers import _find_agy_cli, build_cli_env

_quota_lock = threading.Lock()
_quota_cache: Optional[Dict[str, Any]] = None
_quota_cache_ts: float = 0.0
_deepseek_cache: Optional[Dict[str, Any]] = None
_deepseek_cache_ts: float = 0.0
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


def parse_deepseek_balance_json(raw_text: str, model_name: str = "") -> Dict[str, Any]:
    """Parse DeepSeek GET /user/balance response."""
    obj = json.loads(raw_text)
    infos = obj.get("balance_infos") or []
    balances: List[Dict[str, Any]] = []
    for info in infos:
        currency = str(info.get("currency") or "CNY")
        symbol = "¥" if currency.upper() == "CNY" else "$" if currency.upper() == "USD" else f"{currency} "
        balances.append(
            {
                "currency": currency,
                "symbol": symbol,
                "total_balance": str(info.get("total_balance") or "0.00"),
                "granted_balance": str(info.get("granted_balance") or "0.00"),
                "topped_up_balance": str(info.get("topped_up_balance") or "0.00"),
            }
        )
    return {
        "available": bool(obj.get("is_available", False)),
        "configured": True,
        "model": model_name or "deepseek",
        "balances": balances,
        "updated_at": time.time(),
        "error": "",
    }


def _resolve_deepseek_credentials() -> tuple[str, str, str]:
    """Read DeepSeek API key, base URL, and configured model from Navora config/env."""
    api_key = ""
    api_base = "https://api.deepseek.com"
    model_name = "deepseek"
    try:
        from config import conf
        c = conf()
        api_key = str(c.get("deepseek_api_key") or "").strip()
        raw_base = str(c.get("deepseek_api_base") or "").strip()
        if raw_base:
            api_base = raw_base.rstrip("/")
            if api_base.endswith("/v1"):
                api_base = api_base[:-3]
        model_name = str(c.get("model") or "deepseek").strip()
    except Exception:
        pass
    if not api_key:
        api_key = (os.environ.get("DEEPSEEK_API_KEY") or "").strip()
    return api_key, api_base, model_name


def fetch_deepseek_balance(*, force_refresh: bool = False, timeout_seconds: int = 12) -> Dict[str, Any]:
    """Query DeepSeek official /user/balance endpoint using Navora's configured key."""
    global _deepseek_cache, _deepseek_cache_ts
    now = time.time()
    with _quota_lock:
        if not force_refresh and _deepseek_cache is not None and (now - _deepseek_cache_ts) < _CACHE_TTL_SECONDS:
            return dict(_deepseek_cache)

    api_key, api_base, model_name = _resolve_deepseek_credentials()
    if not api_key:
        return {
            "available": False,
            "configured": False,
            "model": model_name,
            "balances": [],
            "updated_at": now,
            "error": "未配置 deepseek_api_key",
        }

    url = f"{api_base}/user/balance"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "Navora/1.0",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
        parsed = parse_deepseek_balance_json(raw, model_name=model_name)
        with _quota_lock:
            _deepseek_cache = parsed
            _deepseek_cache_ts = time.time()
        return dict(parsed)
    except urllib.error.HTTPError as e:
        return {
            "available": False,
            "configured": True,
            "model": model_name,
            "balances": [],
            "updated_at": time.time(),
            "error": f"HTTP {e.code}",
        }
    except Exception as e:
        return {
            "available": False,
            "configured": True,
            "model": model_name,
            "balances": [],
            "updated_at": time.time(),
            "error": str(e)[:180],
        }


def get_gemini_cli_quota_info() -> Dict[str, Any]:
    """Return Gemini CLI installation status & independent quota pool info."""
    gem_bin = shutil.which("gemini")
    has_api_key = bool(os.environ.get("GEMINI_API_KEY"))
    try:
        from config import conf
        if conf().get("gemini_api_key"):
            has_api_key = True
    except Exception:
        pass
    return {
        "available": bool(gem_bin),
        "path": gem_bin or "",
        "auth_mode": "API Key" if has_api_key else "Google 个人独立日配额",
        "note": "独立配额池（与 Antigravity 互不共用）",
    }


def reset_quota_cache() -> None:
    global _quota_cache, _quota_cache_ts, _deepseek_cache, _deepseek_cache_ts
    with _quota_lock:
        _quota_cache = None
        _quota_cache_ts = 0.0
        _deepseek_cache = None
        _deepseek_cache_ts = 0.0
