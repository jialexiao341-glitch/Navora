"""Generic IMAP email passive connector (supports Gmail, QQ, 163, Outlook, etc.)."""

from __future__ import annotations

import email
import imaplib
from email.header import decode_header
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Tuple

from agent.connectors.base import BaseConnector, RawEventDraft, SyncResult


def _decode_mime_header(raw: str) -> str:
    if not raw:
        return ""
    parts: List[str] = []
    for chunk, enc in decode_header(raw):
        if isinstance(chunk, bytes):
            parts.append(chunk.decode(enc or "utf-8", errors="ignore"))
        else:
            parts.append(str(chunk))
    return "".join(parts).strip()


def _extract_email_body_and_attachments(msg: email.message.Message) -> Tuple[str, List[str]]:
    body_parts: List[str] = []
    attachments: List[str] = []
    if msg.is_multipart():
        for part in msg.walk():
            disp = str(part.get("Content-Disposition") or "").lower()
            fname = part.get_filename()
            if fname or "attachment" in disp:
                clean_name = _decode_mime_header(fname or "")
                if clean_name and clean_name not in attachments:
                    attachments.append(clean_name)
                continue
            if part.get_content_type() == "text/plain":
                payload = part.get_payload(decode=True)
                if payload:
                    charset = part.get_content_charset() or "utf-8"
                    body_parts.append(payload.decode(charset, errors="ignore").strip())
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            charset = msg.get_content_charset() or "utf-8"
            body_parts.append(payload.decode(charset, errors="ignore").strip())
    return "\n".join(p for p in body_parts if p)[:6000], attachments


class ImapEmailConnector(BaseConnector):
    """Incrementally fetches emails by UID from an IMAP mailbox over SSL."""

    connector_type = "imap_email"

    def _open_imap(self, host: str, port: int) -> imaplib.IMAP4_SSL:
        return imaplib.IMAP4_SSL(host, port, timeout=20)

    def sync(self, cursor: Dict[str, Any]) -> SyncResult:
        host = (self.config.get("host") or "").strip()
        username = (self.config.get("username") or "").strip()
        password = (self.config.get("password") or "").strip()
        port = int(self.config.get("port") or 993)
        mailbox = (self.config.get("mailbox") or "INBOX").strip()
        max_fetch = max(1, min(100, int(self.config.get("max_fetch") or 30)))

        if not host or not username or not password:
            return SyncResult(error="host, username, and password are required")

        last_uid = int(cursor.get("last_uid") or 0)
        events: List[RawEventDraft] = []
        max_uid = last_uid
        scanned = 0

        try:
            client = self._open_imap(host, port)
            try:
                client.login(username, password)
                client.select(mailbox, readonly=True)
                criteria = f"UID {last_uid + 1}:*" if last_uid > 0 else "ALL"
                status, data = client.uid("SEARCH", None, criteria)
                if status != "OK" or not data or not data[0]:
                    return SyncResult(next_cursor={"last_uid": last_uid}, scanned_count=0)

                raw_uids = [int(x) for x in data[0].split() if x.isdigit()]
                target_uids = [u for u in raw_uids if u > last_uid][-max_fetch:]
                for uid in target_uids:
                    scanned += 1
                    st, msg_data = client.uid("FETCH", str(uid), "(RFC822)")
                    if st != "OK" or not msg_data:
                        continue
                    raw_bytes = None
                    for item in msg_data:
                        if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], (bytes, bytearray)):
                            raw_bytes = item[1]
                            break
                    if not raw_bytes:
                        continue
                    msg = email.message_from_bytes(raw_bytes)
                    subject = _decode_mime_header(msg.get("Subject") or "") or "(无主题)"
                    sender = _decode_mime_header(msg.get("From") or "")
                    body, attachments = _extract_email_body_and_attachments(msg)
                    occurred_ts = 0.0
                    date_hdr = msg.get("Date")
                    if date_hdr:
                        try:
                            occurred_ts = parsedate_to_datetime(date_hdr).timestamp()
                        except Exception:
                            occurred_ts = 0.0
                    if uid > max_uid:
                        max_uid = uid
                    events.append(
                        RawEventDraft(
                            source=self.connector_type,
                            source_id=f"{username}:{mailbox}:{uid}",
                            event_type="email",
                            title=subject,
                            content=body or subject,
                            author=sender,
                            attachments=attachments,
                            occurred_at=occurred_ts,
                        )
                    )
            finally:
                try:
                    client.logout()
                except Exception:
                    pass
        except Exception as e:
            return SyncResult(error=f"IMAP sync failed: {e}", next_cursor={"last_uid": last_uid})

        return SyncResult(
            events=events,
            next_cursor={"last_uid": max_uid},
            scanned_count=scanned,
        )
