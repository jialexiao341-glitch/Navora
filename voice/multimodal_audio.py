"""Native audio multimodal understanding & inspiration extraction (P2 Sprint 5).

Supports:
1. Gemini Native Audio REST API when ``gemini_api_key`` / ``GEMINI_API_KEY`` is configured.
2. Offline / zero-key graceful fallback: reads companion transcript or runs lightweight
   WAV/PCM waveform peak extraction + tone (hesitant / excited / urgent / neutral) &
   inspiration cue detection so local audio memos always work reliably.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import struct
import urllib.request
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

AUDIO_EXTENSIONS = (".wav", ".mp3", ".m4a", ".ogg", ".flac", ".webm")

_HESITANT_RE = re.compile(r"(诶|嗯|呃|那个|好像|不确定|或者|能不能|试试|maybe|wait|uh|hmm)", re.IGNORECASE)
_EXCITED_RE = re.compile(r"(太好了|绝了|好主意|太棒了|立刻|！|!|awesome|great idea)", re.IGNORECASE)
_IDEA_CUE_RE = re.compile(
    r"(能不能|可以试试|建议|想法|灵感|方案|计划|不如|如果.+就|what if|we should|idea)",
    re.IGNORECASE,
)


@dataclass
class AudioSegment:
    speaker_label: str
    start_ms: int
    end_ms: int
    transcript: str
    tone_tag: str = "neutral"  # neutral | hesitant | excited | urgent


@dataclass
class AudioAnalysisResult:
    file_path: str
    title: str
    duration_ms: int
    segments: List[AudioSegment] = field(default_factory=list)
    idea_summary: str = ""
    tone_tag: str = "neutral"
    waveform_peaks: List[int] = field(default_factory=list)
    provider: str = "local_fallback"


def extract_waveform_peaks(file_path: Path, bars: int = 32) -> tuple[List[int], int]:
    """Return ``(normalized_peaks_0_to_100, duration_ms)`` from WAV or deterministic fallback."""
    if file_path.is_file() and file_path.suffix.lower() == ".wav":
        try:
            with wave.open(str(file_path), "rb") as wf:
                n_frames = wf.getnframes()
                rate = wf.getframerate() or 16000
                sampwidth = wf.getsampwidth()
                n_channels = wf.getnchannels() or 1
                duration_ms = int((n_frames / float(rate)) * 1000)
                raw = wf.readframes(min(n_frames, rate * 180))
                if sampwidth == 2 and raw:
                    total_samples = len(raw) // 2
                    samples = struct.unpack(f"<{total_samples}h", raw[: total_samples * 2])
                    step = max(1, len(samples) // (bars * n_channels))
                    peaks: List[int] = []
                    for i in range(bars):
                        chunk = samples[i * step * n_channels : (i + 1) * step * n_channels]
                        if not chunk:
                            peaks.append(12)
                        else:
                            m = max(abs(x) for x in chunk)
                            peaks.append(max(10, min(100, int((m / 32768.0) * 100))))
                    return peaks, duration_ms
        except Exception:
            pass

    # Deterministic pleasant waveform for non-WAV formats when ffmpeg/decoder is absent
    seed = hashlib.sha1(str(file_path.name).encode("utf-8", errors="ignore")).digest()
    peaks = [18 + (seed[i % len(seed)] * ((i % 5) + 2)) % 76 for i in range(bars)]
    return peaks, 0


def detect_tone_tag(text: str) -> str:
    if not text:
        return "neutral"
    if _EXCITED_RE.search(text):
        return "excited"
    if _HESITANT_RE.search(text):
        return "hesitant"
    return "neutral"


def extract_idea_summary(text: str, fallback_title: str = "") -> str:
    if not text:
        return fallback_title
    for raw in re.split(r"[\n。！？!?]+", text):
        line = raw.strip()
        if len(line) >= 5 and _IDEA_CUE_RE.search(line):
            return line[:160]
    first = text.strip().splitlines()[0] if text.strip() else fallback_title
    return first[:160]


def _parse_transcript_lines(text: str, duration_ms: int) -> List[AudioSegment]:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    if not lines:
        return []
    total_ms = duration_ms if duration_ms > 0 else len(lines) * 8000
    step = max(1000, total_ms // len(lines))
    segments: List[AudioSegment] = []
    for idx, line in enumerate(lines[:20]):
        speaker = "我"
        content = line
        m = re.match(r"^([^:：]{1,16})[:：]\s*(.+)$", line)
        if m:
            speaker = m.group(1).strip()
            content = m.group(2).strip()
        start_ms = idx * step
        end_ms = min(total_ms, (idx + 1) * step)
        segments.append(
            AudioSegment(
                speaker_label=speaker,
                start_ms=start_ms,
                end_ms=end_ms,
                transcript=content[:300],
                tone_tag=detect_tone_tag(content),
            )
        )
    return segments


def _try_gemini_native_audio(file_path: Path, api_key: str) -> Optional[Dict[str, Any]]:
    """Call Gemini Native Audio API for speaker/tone/idea extraction when key is available."""
    if not api_key or not file_path.is_file() or file_path.stat().st_size > 8 * 1024 * 1024:
        return None
    mime_map = {
        ".wav": "audio/wav",
        ".mp3": "audio/mp3",
        ".m4a": "audio/mp4",
        ".ogg": "audio/ogg",
        ".flac": "audio/flac",
        ".webm": "audio/webm",
    }
    mime = mime_map.get(file_path.suffix.lower(), "audio/mpeg")
    b64 = base64.b64encode(file_path.read_bytes()).decode("ascii")
    prompt = (
        "请听这段原始录音，识别说话人、语气（hesitant/excited/neutral）以及关键灵感。"
        "仅返回 JSON：{\"idea_summary\": \"...\", \"tone_tag\": \"hesitant|excited|neutral\", "
        "\"segments\": [{\"speaker_label\": \"我/同事\", \"start_ms\": 0, \"end_ms\": 5000, "
        "\"transcript\": \"...\", \"tone_tag\": \"neutral\"}]}"
    )
    body = {
        "contents": [
            {
                "parts": [
                    {"text": prompt},
                    {"inline_data": {"mime_type": mime, "data": b64}},
                ]
            }
        ],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        text = (
            data.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "")
        )
        if text:
            return json.loads(text)
    except Exception:
        return None
    return None


def analyze_audio(
    file_path: str | Path,
    *,
    transcript_hint: str = "",
    use_remote_api: bool = True,
) -> AudioAnalysisResult:
    """Analyze a local audio file (or transcript hint) for speaker segments, tone & ideas."""
    path = Path(file_path)
    peaks, duration_ms = extract_waveform_peaks(path)

    # 1. Try Gemini Native Audio API if configured and file exists
    if use_remote_api and path.is_file():
        api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
        if not api_key:
            try:
                from config import conf
                api_key = str(conf().get("gemini_api_key") or "").strip()
            except Exception:
                api_key = ""
        if api_key:
            remote = _try_gemini_native_audio(path, api_key)
            if isinstance(remote, dict):
                segs = [
                    AudioSegment(
                        speaker_label=str(s.get("speaker_label") or "说话人"),
                        start_ms=int(s.get("start_ms") or 0),
                        end_ms=int(s.get("end_ms") or 0),
                        transcript=str(s.get("transcript") or ""),
                        tone_tag=str(s.get("tone_tag") or "neutral"),
                    )
                    for s in (remote.get("segments") or [])
                    if isinstance(s, dict)
                ]
                return AudioAnalysisResult(
                    file_path=str(path),
                    title=path.stem,
                    duration_ms=duration_ms,
                    segments=segs,
                    idea_summary=str(remote.get("idea_summary") or path.stem)[:200],
                    tone_tag=str(remote.get("tone_tag") or "neutral"),
                    waveform_peaks=peaks,
                    provider="gemini_native_audio",
                )

    # 2. Companion sidecar transcript (<stem>.txt / <stem>.md) or provided hint
    text = (transcript_hint or "").strip()
    if not text and path.is_file():
        for ext in (".txt", ".md"):
            sidecar = path.with_suffix(ext)
            if sidecar.is_file():
                try:
                    text = sidecar.read_text(encoding="utf-8", errors="ignore").strip()
                    break
                except OSError:
                    pass

    segments = _parse_transcript_lines(text, duration_ms)
    idea = extract_idea_summary(text, fallback_title=f"语音记录：{path.stem}")
    overall_tone = detect_tone_tag(idea or text)
    if overall_tone == "neutral":
        for seg in segments:
            if seg.tone_tag != "neutral":
                overall_tone = seg.tone_tag
                break

    return AudioAnalysisResult(
        file_path=str(path),
        title=path.stem,
        duration_ms=duration_ms,
        segments=segments,
        idea_summary=idea,
        tone_tag=overall_tone,
        waveform_peaks=peaks,
        provider="local_fallback",
    )
