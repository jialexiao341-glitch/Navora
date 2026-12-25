"""Rule-based (zero-LLM-cost) todo & deadline extractor from summaries/messages.

Designed to run safely inside memory summarization / Deep Dream loops without
adding extra LLM latency or failing offline. Extracts:
- Explicit todo items (e.g. "待办：...", "TODO: ...", "- [ ] ...")
- Sentences containing action/deadline cues ("今天 17:00 截止", "明天下午前",
  "周五前", "YYYY-MM-DD HH:MM", "by 5pm", "due tomorrow")
- Referenced attachment filenames (e.g. ``场地预订协议.pdf``, ``orders.csv``)
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

_EXPLICIT_TODO_RE = re.compile(
    r"^\s*(?:[-*]\s*)?(?:\[\s\]\s*|(?:待办|TODO|Action\s*Item|提醒|需要(?:完成|处理|确认|提交|签署))[:：]\s*)(.+)$",
    re.IGNORECASE,
)

_DEADLINE_CUE_RE = re.compile(
    r"(截止|之前|前完成|前提交|前确认|前签署|到期|DDL|deadline|due\b|by\s+\d{1,2}(?::\d{2})?\s*(?:am|pm)?)",
    re.IGNORECASE,
)

_ACTION_CUE_RE = re.compile(
    r"(签署|提交|确认|制作|整理|发送|评审|核对|打样|跟进|安排|准备|更新|修复|上线|review|submit|sign|send|prepare|build)",
    re.IGNORECASE,
)

_ATTACHMENT_RE = re.compile(
    r"([\w\u4e00-\u9fff.\-]+\.(?:pdf|docx?|xlsx?|pptx?|csv|md|txt|png|jpe?g|zip))",
    re.IGNORECASE,
)

_ISO_DATE_TIME_RE = re.compile(
    r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})日?(?:\s*(?:T|\s)(\d{1,2}):(\d{2}))?"
)
_MONTH_DAY_RE = re.compile(
    r"(\d{1,2})月(\d{1,2})[日号]?(?:\s*(上午|下午|晚上)?\s*(\d{1,2})(?::(\d{2})|点(?:(\d{1,2})分|半)?)?)?"
)
_REL_DAY_RE = re.compile(
    r"(今天|今日|明天|明日|后天)(?:\s*(上午|早上|中午|下午|晚上)?\s*(\d{1,2})(?::(\d{2})|点(?:(\d{1,2})分|半)?)?)?"
)
_WEEKDAY_RE = re.compile(
    r"(?:这|本|下)?(?:周|星期)([一二三四五六日天])(?:\s*(上午|下午|晚上)?\s*(\d{1,2})(?::(\d{2})|点(?:(\d{1,2})分|半)?)?)?"
)
_EN_TIME_RE = re.compile(
    r"(?:today|tomorrow)?\s*(?:at|by)?\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)",
    re.IGNORECASE,
)

_CN_WEEKDAY_MAP = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}


def _apply_cn_hour(hour: Optional[int], minute: int, period: Optional[str]) -> tuple[int, int]:
    if hour is None:
        if period in ("上午", "早上"):
            return 10, 0
        if period == "中午":
            return 12, 0
        if period == "下午":
            return 17, 0
        if period == "晚上":
            return 21, 0
        return 18, 0
    if period in ("下午", "晚上") and 1 <= hour <= 11:
        hour += 12
    return max(0, min(23, hour)), max(0, min(59, minute))


def parse_deadline_from_text(text: str, ref: Optional[datetime] = None) -> Optional[datetime]:
    """Best-effort extraction of an absolute deadline datetime from text."""
    now = ref or datetime.now()

    m = _ISO_DATE_TIME_RE.search(text)
    if m:
        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        hour = int(m.group(4)) if m.group(4) else 18
        minute = int(m.group(5)) if m.group(5) else 0
        try:
            return datetime(year, month, day, hour, minute)
        except ValueError:
            pass

    m = _REL_DAY_RE.search(text)
    if m:
        day_word, period, h_str, min_colon, min_fen = m.group(1), m.group(2), m.group(3), m.group(4), m.group(5)
        offset = {"今天": 0, "今日": 0, "明天": 1, "明日": 1, "后天": 2}[day_word]
        minute = 0
        if min_colon:
            minute = int(min_colon)
        elif min_fen:
            minute = int(min_fen)
        elif "半" in m.group(0):
            minute = 30
        hour, minute = _apply_cn_hour(int(h_str) if h_str else None, minute, period)
        target_date = (now + timedelta(days=offset)).date()
        return datetime(target_date.year, target_date.month, target_date.day, hour, minute)

    m = _MONTH_DAY_RE.search(text)
    if m:
        month, day = int(m.group(1)), int(m.group(2))
        period, h_str, min_colon, min_fen = m.group(3), m.group(4), m.group(5), m.group(6)
        minute = int(min_colon) if min_colon else (int(min_fen) if min_fen else (30 if "半" in m.group(0) else 0))
        hour, minute = _apply_cn_hour(int(h_str) if h_str else None, minute, period)
        year = now.year
        try:
            dt = datetime(year, month, day, hour, minute)
            if dt < now - timedelta(days=180):
                dt = datetime(year + 1, month, day, hour, minute)
            return dt
        except ValueError:
            pass

    m = _WEEKDAY_RE.search(text)
    if m:
        target_wd = _CN_WEEKDAY_MAP[m.group(1)]
        period, h_str, min_colon, min_fen = m.group(2), m.group(3), m.group(4), m.group(5)
        minute = int(min_colon) if min_colon else (int(min_fen) if min_fen else (30 if "半" in m.group(0) else 0))
        hour, minute = _apply_cn_hour(int(h_str) if h_str else None, minute, period)
        delta = (target_wd - now.weekday()) % 7
        if "下" in m.group(0):
            delta = delta + 7 if delta == 0 else delta + 7
        target_date = (now + timedelta(days=delta)).date()
        return datetime(target_date.year, target_date.month, target_date.day, hour, minute)

    m = _EN_TIME_RE.search(text)
    if m:
        hour = int(m.group(1))
        minute = int(m.group(2) or 0)
        ampm = m.group(3).lower()
        if ampm == "pm" and hour != 12:
            hour += 12
        elif ampm == "am" and hour == 12:
            hour = 0
        offset = 1 if "tomorrow" in m.group(0).lower() else 0
        target_date = (now + timedelta(days=offset)).date()
        return datetime(target_date.year, target_date.month, target_date.day, hour, minute)

    return None


def _clean_title(line: str) -> str:
    text = re.sub(r"^\s*(?:[-*•]\s*|\d+[.)、]\s*)", "", line).strip()
    text = re.sub(r"^(?:\[\s\]\s*)", "", text).strip()
    text = re.sub(r"^(?:待办|TODO|Action\s*Item|提醒)[:：]\s*", "", text, flags=re.IGNORECASE).strip()
    return text[:160]


def extract_todos_from_text(
    text: str,
    *,
    reference_time: Optional[datetime] = None,
    source_type: str = "dreaming",
    source_ref: str = "",
) -> List[Dict[str, Any]]:
    """Extract candidate todo dicts from markdown/text lines."""
    if not text or not text.strip():
        return []

    ref = reference_time or datetime.now()
    candidates: List[Dict[str, Any]] = []
    seen_titles: set[str] = set()

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("```"):
            continue
        # Skip already-completed markdown checkboxes.
        if re.match(r"^[-*]\s*\[[xX]\]", line):
            continue

        explicit = _EXPLICIT_TODO_RE.match(line)
        has_deadline_cue = bool(_DEADLINE_CUE_RE.search(line))
        has_action_cue = bool(_ACTION_CUE_RE.search(line))
        due_dt = parse_deadline_from_text(line, ref)

        if not explicit and not (due_dt and (has_deadline_cue or has_action_cue)):
            continue

        title = _clean_title(explicit.group(1) if explicit else line)
        if len(title) < 3:
            continue
        norm = title.lower()
        if norm in seen_titles:
            continue
        seen_titles.add(norm)

        attachments = list(dict.fromkeys(_ATTACHMENT_RE.findall(line)))

        due_iso = due_dt.isoformat(timespec="minutes") if due_dt else None
        priority = "p1"
        status = "inbox"
        if due_dt is not None:
            hours_left = (due_dt - ref).total_seconds() / 3600.0
            if hours_left <= 24:
                priority = "p0"
                status = "today"
            elif hours_left <= 72:
                priority = "p1"
                status = "today"
            else:
                priority = "p2"
                status = "inbox"
        elif explicit:
            priority = "p1"
            status = "inbox"

        candidates.append(
            {
                "title": title,
                "description": "",
                "status": status,
                "priority": priority,
                "due_at": due_iso,
                "source_type": source_type,
                "source_ref": source_ref,
                "source_excerpt": line[:300],
                "attachments": attachments,
            }
        )

    return candidates
