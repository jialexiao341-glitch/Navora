"""Base abstractions for passive ingestion connectors."""

from __future__ import annotations

import hashlib
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class RawEventDraft:
    """Normalized event emitted by any connector before dedup & persistence."""

    source: str
    source_id: str
    event_type: str
    title: str
    content: str
    author: str = ""
    url: str = ""
    attachments: List[str] = field(default_factory=list)
    occurred_at: float = 0.0

    def content_hash(self) -> str:
        payload = f"{self.title}\n{self.content}\n{','.join(self.attachments)}"
        return hashlib.sha1(payload.encode("utf-8", errors="ignore")).hexdigest()[:20]


@dataclass
class SyncResult:
    """Outcome of a single connector sync run."""

    events: List[RawEventDraft] = field(default_factory=list)
    next_cursor: Dict[str, Any] = field(default_factory=dict)
    scanned_count: int = 0
    error: Optional[str] = None


class BaseConnector(ABC):
    """Abstract base class for read-only passive data source connectors."""

    connector_type: str = ""

    def __init__(self, config: Dict[str, Any]):
        self.config = dict(config or {})

    @abstractmethod
    def sync(self, cursor: Dict[str, Any]) -> SyncResult:
        """Fetch incremental events since ``cursor`` and return ``SyncResult``."""
