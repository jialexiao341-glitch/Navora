"""Zero-LLM-cost local rule pre-filter for noisy passive events.

Keeps raw events auditable in SQLite while marking obvious noise (automated
newsletters, OTP verification codes, bot bumps, empty stubs) as ``ignored`` so
downstream Dreaming and Todo extraction do not waste tokens or alert the user.
"""

from __future__ import annotations

import re
from typing import Tuple

from agent.connectors.base import RawEventDraft

_NOISY_AUTHOR_RE = re.compile(
    r"(no-?reply|noreply|mailer-daemon|postmaster|notifications?@|"
    r"dependabot\[bot\]|renovate\[bot\]|github-actions\[bot\])",
    re.IGNORECASE,
)

_OTP_OR_PROMO_RE = re.compile(
    r"(验证码|verification\s+code|one-time\s+password|otp\b|security\s+code|"
    r"退订|unsubscribe|manage\s+preferences|newsletter|marketing\s+email)",
    re.IGNORECASE,
)


def evaluate_noise(draft: RawEventDraft) -> Tuple[bool, str]:
    """Return ``(is_noise, reason)`` for a candidate raw event."""
    text = f"{draft.title or ''} {draft.content or ''}".strip()
    if len(text) < 8 and not draft.attachments:
        return True, "too_short"

    if draft.author and _NOISY_AUTHOR_RE.search(draft.author):
        # Allow through if it explicitly mentions a deadline/action or carries attachments
        if not draft.attachments and not re.search(r"(截止|deadline|due\b|review|审批|签署)", text, re.IGNORECASE):
            return True, "automated_sender"

    if draft.source == "imap_email" and _OTP_OR_PROMO_RE.search(text):
        return True, "otp_or_newsletter"

    return False, ""
