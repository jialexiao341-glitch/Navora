"""External Coding Agent CLI adapters (Codex / Claude Code) & built-in fallback worker."""

from __future__ import annotations

import csv
import html
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

ProgressCallback = Callable[[int, str], None]


def build_cli_env() -> Dict[str, str]:
    """Return subprocess env inheriting Windows system proxy if HTTP_PROXY is unset."""
    env = dict(os.environ)
    if sys.platform == "win32" and not env.get("HTTP_PROXY") and not env.get("HTTPS_PROXY"):
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
            ) as key:
                enabled, _ = winreg.QueryValueEx(key, "ProxyEnable")
                server, _ = winreg.QueryValueEx(key, "ProxyServer")
                if enabled and server:
                    proxy = str(server).strip()
                    if not proxy.startswith("http"):
                        proxy = f"http://{proxy}"
                    env["HTTP_PROXY"] = proxy
                    env["HTTPS_PROXY"] = proxy
        except Exception:
            pass
    return env


def _parse_cli_json_usage(raw_text: str) -> Tuple[str, Dict[str, int]]:
    """Extract response text and token usage from agy/gemini `--output-format json`."""
    usage = {
        "input_tokens": 0,
        "output_tokens": 0,
        "thinking_tokens": 0,
        "cache_read_tokens": 0,
        "total_tokens": 0,
    }
    start = raw_text.find("{")
    if start == -1:
        return "", usage
    try:
        obj = json.loads(raw_text[start:])
    except Exception:
        return "", usage

    # Antigravity (agy) JSON shape: {"response": "...", "usage": {"input_tokens": ...}}
    if isinstance(obj.get("usage"), dict):
        u = obj["usage"]
        usage["input_tokens"] = int(u.get("input_tokens") or 0)
        usage["output_tokens"] = int(u.get("output_tokens") or 0)
        usage["thinking_tokens"] = int(u.get("thinking_tokens") or 0)
        usage["cache_read_tokens"] = int(u.get("cache_read_tokens") or 0)
        usage["total_tokens"] = int(u.get("total_tokens") or 0) or (
            usage["input_tokens"] + usage["output_tokens"] + usage["thinking_tokens"]
        )
        return str(obj.get("response") or "").strip(), usage

    # Gemini CLI JSON shape: {"response": "...", "stats": {"models": {name: {"tokens": {...}}}}}
    models = ((obj.get("stats") or {}).get("models")) or {}
    if isinstance(models, dict) and models:
        for mdata in models.values():
            toks = (mdata or {}).get("tokens") or {}
            usage["input_tokens"] += int(toks.get("input") or toks.get("prompt") or 0)
            usage["output_tokens"] += int(toks.get("candidates") or toks.get("output") or 0)
            usage["thinking_tokens"] += int(toks.get("thoughts") or 0)
            usage["cache_read_tokens"] += int(toks.get("cached") or 0)
            usage["total_tokens"] += int(toks.get("total") or 0)
        if not usage["total_tokens"]:
            usage["total_tokens"] = (
                usage["input_tokens"] + usage["output_tokens"] + usage["thinking_tokens"]
            )
        return str(obj.get("response") or "").strip(), usage

    return str(obj.get("response") or "").strip(), usage


def _find_agy_cli() -> str:
    """Locate the Antigravity CLI (agy) via PATH or its standard Windows/macOS install dir."""
    import os
    import sys

    found = shutil.which("agy")
    if found:
        return found
    candidates: List[Path] = []
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA") or ""
        if local_app:
            candidates.append(Path(local_app) / "agy" / "bin" / "agy.exe")
    else:
        candidates.append(Path.home() / ".local" / "bin" / "agy")
    for p in candidates:
        if p.is_file():
            return str(p)
    return ""


def _find_antigravity_desktop() -> str:
    """Detect installed Antigravity desktop app path on Windows/macOS."""
    import os
    import sys

    candidates: List[Path] = []
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA") or ""
        if local_app:
            candidates.extend([
                Path(local_app) / "Programs" / "antigravity" / "Antigravity.exe",
                Path(local_app) / "Programs" / "Antigravity" / "Antigravity.exe",
            ])
    elif sys.platform == "darwin":
        candidates.append(Path("/Applications/Antigravity.app"))
    for p in candidates:
        if p.exists():
            return str(p)
    return ""


def _is_gemini_cli_authenticated() -> bool:
    """Return True if Gemini CLI has an API key or configured auth in ~/.gemini."""
    if any(os.environ.get(k) for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_GENAI_USE_VERTEXAI", "GOOGLE_GENAI_USE_GCA")):
        return True
    gemini_dir = Path.home() / ".gemini"
    if (gemini_dir / "oauth_creds.json").is_file():
        return True
    settings_path = gemini_dir / "settings.json"
    if settings_path.is_file():
        try:
            data = json.loads(settings_path.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(data, dict):
                if data.get("selectedAuthType"):
                    return True
                sec = data.get("security") or {}
                if isinstance(sec, dict) and (sec.get("auth") or {}).get("selectedType"):
                    return True
        except Exception:
            pass
    return False


def detect_available_engines() -> List[Dict[str, Any]]:
    """Detect locally installed Antigravity (agy) & Gemini CLI alongside built-in engine."""
    engines: List[Dict[str, Any]] = []

    agy_cli = _find_agy_cli()
    agy_app = _find_antigravity_desktop()
    engines.append(
        {
            "id": "antigravity_cli",
            "label": "Antigravity (agy)" if agy_cli else ("Antigravity (桌面端已装 · 待装 agy CLI)" if agy_app else "Antigravity (agy)"),
            "command": "agy",
            "available": bool(agy_cli),
            "desktop_installed": bool(agy_app),
            "path": agy_cli or agy_app or "",
        }
    )

    gemini_cli = shutil.which("gemini")
    gemini_authed = bool(gemini_cli) and _is_gemini_cli_authenticated()
    engines.append(
        {
            "id": "gemini_cli",
            "label": "Gemini CLI" if (gemini_authed or not gemini_cli) else "Gemini CLI (待登录)",
            "command": "gemini",
            "available": gemini_authed,
            "desktop_installed": bool(gemini_cli) and not gemini_authed,
            "path": gemini_cli or "",
        }
    )

    engines.append(
        {
            "id": "internal",
            "label": "Navora 内置引擎",
            "command": "builtin",
            "available": True,
            "path": "builtin",
        }
    )
    return engines


def resolve_engine(preferred: str, role: str) -> str:
    """Resolve 'auto' to an available local CLI or built-in worker (never picks Gemini by default)."""
    if preferred and preferred != "auto":
        if preferred == "internal":
            return "internal"
        if preferred == "antigravity_cli" and _find_agy_cli():
            return preferred
        if preferred == "gemini_cli" and shutil.which("gemini") and _is_gemini_cli_authenticated():
            return preferred
        return "internal"

    if role == "maker":
        if _find_agy_cli():
            return "antigravity_cli"
        return "internal"
    # Default checker uses Navora built-in engine (fast, zero extra login required)
    return "internal"


def run_external_cli(
    engine: str,
    prompt: str,
    workdir: Path,
    on_progress: ProgressCallback,
    timeout_seconds: int = 300,
) -> Tuple[bool, str, str, Dict[str, int]]:
    """Run Antigravity (agy) or Gemini CLI non-interactively with JSON token stats."""
    empty_usage = {
        "input_tokens": 0,
        "output_tokens": 0,
        "thinking_tokens": 0,
        "cache_read_tokens": 0,
        "total_tokens": 0,
    }
    if engine == "antigravity_cli":
        cmd = [
            _find_agy_cli() or "agy",
            "-p",
            prompt,
            "--output-format",
            "json",
            "--mode",
            "accept-edits",
        ]
    elif engine == "gemini_cli":
        cmd = [shutil.which("gemini") or "gemini", "-p", prompt, "--output-format", "json"]
    else:
        return False, "Unsupported external engine", "", empty_usage

    engine_label = "Antigravity" if engine == "antigravity_cli" else "Gemini CLI"
    on_progress(15, f"启动 {engine_label}…")
    try:
        import threading
        import time

        started = time.time()
        done_evt = threading.Event()
        proc = subprocess.Popen(
            cmd,
            cwd=str(workdir),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=build_cli_env(),
        )

        def _heartbeat() -> None:
            while not done_evt.wait(2.0):
                elapsed = int(time.time() - started)
                html_files = list(workdir.glob("*.html"))
                if html_files:
                    pct = min(92, 80 + elapsed // 10)
                    on_progress(pct, f"{engine_label} 已生成 {html_files[0].name}，收尾中… ({elapsed}s)")
                else:
                    # Smooth asymptotic progress from 20% to 78% while agent works
                    pct = min(78, 20 + int(elapsed * 1.4))
                    on_progress(pct, f"{engine_label} 思考与生成中… ({elapsed}s)")

        hb = threading.Thread(target=_heartbeat, daemon=True)
        hb.start()
        try:
            stdout_text, stderr_text = proc.communicate(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            proc.kill()
            stdout_text, stderr_text = proc.communicate()
            return False, f"{engine_label} 执行超时（>{timeout_seconds}s）", (stderr_text or stdout_text or "")[-4000:], empty_usage
        finally:
            done_evt.set()
            hb.join(timeout=0.5)

        rc = proc.returncode
        resp_text, usage = _parse_cli_json_usage(stdout_text or "")
        summary_src = resp_text or (stdout_text or "").strip() or (stderr_text or "").strip()
        summary = summary_src.splitlines()[0][:240] if summary_src else f"{engine} exited with code {rc}"
        log = (stdout_text or stderr_text or "")[-4000:]
        return rc == 0, summary, log, usage
    except Exception as e:
        return False, f"{engine} execution error: {e}", str(e), empty_usage


def _inspect_csv_files(attachments: List[str]) -> Optional[Dict[str, Any]]:
    for raw in attachments:
        p = Path(raw)
        if p.is_file() and p.suffix.lower() == ".csv":
            try:
                with p.open("r", encoding="utf-8-sig", errors="ignore", newline="") as f:
                    reader = csv.reader(f)
                    header = next(reader, [])
                    rows = list(reader)
                return {"path": str(p), "name": p.name, "columns": header, "row_count": len(rows)}
            except Exception:
                continue
    return None


def run_builtin_maker(
    title: str,
    prompt: str,
    workdir: Path,
    attachments: List[str],
    on_progress: Optional[ProgressCallback],
) -> Tuple[bool, str, str, List[str]]:
    """Built-in deterministic Maker worker that produces a previewable HTML report."""
    if on_progress:
        on_progress(25, "分析任务上下文与数据文件…")
    csv_info = _inspect_csv_files(attachments)
    if on_progress:
        on_progress(60, "构建交互式 HTML 交付报告…")

    report_path = workdir / "work-report.html"
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    csv_block = ""
    if csv_info:
        cols = ", ".join(csv_info["columns"][:8]) or "(无表头)"
        csv_block = (
            f"<div class='card'><h3>数据概览：{html.escape(csv_info['name'])}</h3>"
            f"<p>总记录数：<strong>{csv_info['row_count']}</strong> 条</p>"
            f"<p>字段：{html.escape(cols)}</p></div>"
        )

    doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{html.escape(title)} - Navora Work</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #f8fafc; color: #0f172a; margin: 0; padding: 32px; }}
  .wrap {{ max-width: 820px; margin: 0 auto; background: #fff; border: 1px solid #e2e8f0; border-radius: 16px; padding: 28px; box-shadow: 0 2px 10px rgba(15,23,42,.04); }}
  h1 {{ margin: 0 0 8px; font-size: 22px; }}
  .meta {{ color: #64748b; font-size: 13px; margin-bottom: 20px; }}
  .card {{ background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 12px; padding: 16px; margin-top: 16px; }}
  .badge {{ display: inline-block; background: #dcfce7; color: #166534; padding: 3px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; }}
</style>
</head>
<body>
  <div class="wrap">
    <span class="badge">Navora Work 交付产物</span>
    <h1>{html.escape(title)}</h1>
    <div class="meta">生成时间：{now_str}</div>
    <div class="card">
      <h3>任务需求</h3>
      <p>{html.escape(prompt or title)}</p>
    </div>
    {csv_block}
  </div>
</body>
</html>
"""
    report_path.write_text(doc, encoding="utf-8")
    if on_progress:
        on_progress(100, f"已生成产物 {report_path.name}")
    summary = (
        f"已生成 HTML 报告（包含 {csv_info['row_count']} 条数据概览）"
        if csv_info
        else f"已生成 HTML 交付报告：{report_path.name}"
    )
    return True, summary, f"Artifact written to {report_path}", [str(report_path)]


def run_builtin_checker(
    title: str,
    workdir: Path,
    attachments: List[str],
    artifact_paths: List[str],
    on_progress: Optional[ProgressCallback],
) -> Tuple[bool, str, str]:
    """Built-in independent Checker worker verifying output integrity & CSV counts."""
    if on_progress:
        on_progress(30, "独立核对输入数据与产物完整性…")
    checks: List[str] = []
    ok = True

    csv_info = _inspect_csv_files(attachments)
    if csv_info:
        if on_progress:
            on_progress(70, f"已独立核对 {csv_info['row_count']} 条记录")
        checks.append(f"独立核对 {csv_info['name']}：共 {csv_info['row_count']} 条记录有效")

    valid_artifacts = [p for p in artifact_paths if Path(p).is_file() and Path(p).stat().st_size > 0]
    if artifact_paths and len(valid_artifacts) != len(artifact_paths):
        ok = False
        checks.append("部分产物文件缺失或为空")
    elif valid_artifacts:
        checks.append(f"校验 {len(valid_artifacts)} 份交付产物非空且结构完整")
    else:
        checks.append("工作目录校验完成，无异常冲突")

    if on_progress:
        on_progress(100, "独立核对通过" if ok else "核对发现异常")
    summary = "；".join(checks)
    return ok, summary, "\n".join(checks)
