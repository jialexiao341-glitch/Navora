"""Local folder passive connector: incrementally watches notes & documents."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List

from agent.connectors.base import BaseConnector, RawEventDraft, SyncResult

DEFAULT_EXTENSIONS = (".md", ".txt", ".csv", ".pdf", ".docx")
_IGNORED_DIRS = {".git", ".venv", "node_modules", "__pycache__", ".idea", ".vscode", "dist", "build"}
_MAX_TEXT_BYTES = 128 * 1024
_MAX_FILES_PER_SYNC = 200


def _read_file_preview(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in (".md", ".txt", ".csv"):
        try:
            raw = path.read_bytes()[:_MAX_TEXT_BYTES]
            return raw.decode("utf-8", errors="ignore").strip()
        except OSError:
            return ""
    if ext == ".pdf":
        try:
            from pypdf import PdfReader  # type: ignore
            reader = PdfReader(str(path))
            chunks = [page.extract_text() or "" for page in reader.pages[:6]]
            return "\n".join(c.strip() for c in chunks if c.strip())[:8000]
        except Exception:
            return f"本地 PDF 文档：{path.name}"
    if ext == ".docx":
        try:
            import docx  # type: ignore
            doc = docx.Document(str(path))
            return "\n".join(p.text.strip() for p in doc.paragraphs if p.text.strip())[:8000]
        except Exception:
            return f"本地 Word 文档：{path.name}"
    return f"本地文件：{path.name}"


class LocalFolderConnector(BaseConnector):
    """Incrementally scans a local directory for changed documents."""

    connector_type = "local_folder"

    def sync(self, cursor: Dict[str, Any]) -> SyncResult:
        root_str = (self.config.get("path") or "").strip()
        if not root_str:
            return SyncResult(error="path is required")
        root = Path(root_str).expanduser()
        if not root.exists() or not root.is_dir():
            return SyncResult(error=f"directory not found: {root}")

        raw_exts = self.config.get("extensions")
        if isinstance(raw_exts, list) and raw_exts:
            allowed_exts = {
                (e if str(e).startswith(".") else f".{e}").lower()
                for e in raw_exts
                if str(e).strip()
            }
        else:
            allowed_exts = set(DEFAULT_EXTENSIONS)

        prev_mtimes = dict(cursor.get("file_mtimes") or {})
        next_mtimes = dict(prev_mtimes)
        events: List[RawEventDraft] = []
        scanned = 0

        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in _IGNORED_DIRS and not d.startswith(".")]
            for fname in filenames:
                if fname.startswith("."):
                    continue
                fpath = Path(dirpath) / fname
                if fpath.suffix.lower() not in allowed_exts:
                    continue
                scanned += 1
                try:
                    st = fpath.stat()
                except OSError:
                    continue
                rel = str(fpath.relative_to(root)).replace("\\", "/")
                sig = f"{int(st.st_mtime)}:{st.st_size}"
                if prev_mtimes.get(rel) == sig:
                    continue
                next_mtimes[rel] = sig
                preview = _read_file_preview(fpath)
                events.append(
                    RawEventDraft(
                        source=self.connector_type,
                        source_id=f"{root.resolve()}::{rel}",
                        event_type="file_updated",
                        title=fpath.name,
                        content=preview or f"更新本地文件：{rel}",
                        author="local",
                        url=str(fpath.resolve()),
                        attachments=[str(fpath.resolve())],
                        occurred_at=st.st_mtime,
                    )
                )
                if len(events) >= _MAX_FILES_PER_SYNC:
                    break
            if len(events) >= _MAX_FILES_PER_SYNC:
                break

        return SyncResult(
            events=events,
            next_cursor={"file_mtimes": next_mtimes},
            scanned_count=scanned,
        )
