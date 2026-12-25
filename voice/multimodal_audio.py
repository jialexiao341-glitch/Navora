"""Hybrid local + cloud native audio understanding & inspiration extraction.

Supports three configurable privacy/quality modes:
1. ``local`` (default, privacy-first & zero-cost):
   - Optional ``Silero VAD`` speech segment detection (when installed)
   - Preferred local ASR: ``FunASR`` (``iic/SenseVoiceSmall``) with native Chinese
     accuracy and built-in emotion/event tags (``<|HAPPY|>``, ``<|SAD|>``, etc.)
   - Fallback local ASR: ``faster-whisper`` (``small`` INT8 on CPU)
   - Optional text-only inspiration & tone refinement via ``deepseek-flash``
2. ``cloud_gemini``:
   - Gemini 2.5 Flash Native Audio REST API (speaker diarization + fine-grained tone),
     falling back to ``local`` when unavailable.
3. ``waveform_only``:
   - Zero-model-dependency archive with WAV waveform peaks + companion sidecar transcript.
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import os
import re
import struct
import threading
import urllib.request
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from common.log import logger

AUDIO_EXTENSIONS = (".wav", ".mp3", ".m4a", ".ogg", ".flac", ".webm")
AUDIO_MODES = ("local", "cloud_gemini", "waveform_only")

_HESITANT_RE = re.compile(r"(诶|嗯|呃|那个|好像|不确定|或者|能不能|试试|maybe|wait|uh|hmm)", re.IGNORECASE)
_EXCITED_RE = re.compile(r"(太好了|绝了|好主意|太棒了|立刻|！|!|awesome|great idea)", re.IGNORECASE)
_IDEA_CUE_RE = re.compile(
    r"(能不能|可以试试|建议|想法|灵感|方案|计划|不如|如果.+就|what if|we should|idea)",
    re.IGNORECASE,
)
_SENSEVOICE_TAG_RE = re.compile(r"<\|([^|>]+)\|>")

_SENSEVOICE_EMOTION_MAP = {
    "HAPPY": "excited",
    "SURPRISED": "excited",
    "ANGRY": "urgent",
    "FEARFUL": "hesitant",
    "SAD": "hesitant",
    "DISGUSTED": "hesitant",
    "NEUTRAL": "neutral",
}

_MODEL_LOCK = threading.Lock()
_CACHED_FUNASR_MODEL: Any = None
_CACHED_WHISPER_MODEL: Any = None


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
    mode: str = "local"


def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


def _resolve_gemini_api_key() -> str:
    key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if key:
        return key
    try:
        from config import conf

        return str(conf().get("gemini_api_key") or "").strip()
    except Exception:
        return ""


def _resolve_deepseek_key_available() -> bool:
    try:
        from agent.work.quota import _resolve_deepseek_credentials

        api_key, _, _ = _resolve_deepseek_credentials()
        return bool(api_key)
    except Exception:
        return False


def detect_audio_engines() -> Dict[str, Any]:
    """Zero-import capability probe for local and cloud audio engines."""
    has_funasr = _has_module("funasr")
    has_whisper = _has_module("faster_whisper")
    has_silero_vad = _has_module("silero_vad")
    has_torch = _has_module("torch")
    has_gemini = bool(_resolve_gemini_api_key())
    has_deepseek = _resolve_deepseek_key_available()

    if has_funasr:
        recommended_local = "funasr"
    elif has_whisper:
        recommended_local = "faster_whisper"
    else:
        recommended_local = "none"

    return {
        "default_mode": "local",
        "modes": list(AUDIO_MODES),
        "recommended_local_engine": recommended_local,
        "engines": {
            "funasr": {
                "installed": has_funasr,
                "label": "FunASR (SenseVoiceSmall)",
                "install_hint": "pip install funasr modelscope",
            },
            "faster_whisper": {
                "installed": has_whisper,
                "label": "faster-whisper (INT8)",
                "install_hint": "pip install faster-whisper",
            },
            "silero_vad": {
                "installed": has_silero_vad,
                "label": "Silero VAD",
                "install_hint": "pip install silero-vad",
            },
            "torch": {
                "installed": has_torch,
                "label": "PyTorch",
                "install_hint": "pip install torch",
            },
            "gemini_native_audio": {
                "installed": has_gemini,
                "label": "Gemini Native Audio",
                "install_hint": "配置 GEMINI_API_KEY 环境变量或 config.json",
            },
            "deepseek_flash_refiner": {
                "installed": has_deepseek,
                "label": "DeepSeek Flash 灵感提炼",
                "install_hint": "配置 DeepSeek API Key",
            },
        },
    }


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


def parse_sensevoice_output(raw_text: str) -> Tuple[str, str, List[str]]:
    """Strip SenseVoice inline tags like ``<|zh|><|HAPPY|><|Speech|>`` and extract tone & events."""
    tags = _SENSEVOICE_TAG_RE.findall(raw_text or "")
    tone = "neutral"
    events: List[str] = []
    for tag in tags:
        upper = tag.strip().upper()
        if upper in _SENSEVOICE_EMOTION_MAP and tone == "neutral":
            tone = _SENSEVOICE_EMOTION_MAP[upper]
        elif upper in ("LAUGHTER", "APPLAUSE", "CRYING", "COUGH", "SNEEZE"):
            events.append(tag.strip())
    clean = _SENSEVOICE_TAG_RE.sub("", raw_text or "").strip()
    if tone == "neutral":
        tone = detect_tone_tag(clean)
    return clean, tone, events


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


def _parse_transcript_lines(
    text: str,
    duration_ms: int,
    *,
    default_tone: str = "neutral",
) -> List[AudioSegment]:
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
        seg_tone = detect_tone_tag(content)
        if seg_tone == "neutral" and default_tone != "neutral":
            seg_tone = default_tone
        segments.append(
            AudioSegment(
                speaker_label=speaker,
                start_ms=start_ms,
                end_ms=end_ms,
                transcript=content[:300],
                tone_tag=seg_tone,
            )
        )
    return segments


def _detect_speech_windows_vad(file_path: Path) -> List[Tuple[int, int]]:
    """Optional Silero VAD speech window detection (returns ``[(start_ms, end_ms), ...]``)."""
    if not file_path.is_file() or not _has_module("silero_vad"):
        return []
    try:
        from silero_vad import get_speech_timestamps, load_silero_vad, read_audio

        model = load_silero_vad()
        wav = read_audio(str(file_path), sampling_rate=16000)
        stamps = get_speech_timestamps(wav, model, sampling_rate=16000, return_seconds=True)
        return [
            (int(float(s["start"]) * 1000), int(float(s["end"]) * 1000))
            for s in (stamps or [])
            if isinstance(s, dict)
        ]
    except Exception:
        return []


def _transcribe_with_funasr(file_path: Path) -> Optional[Dict[str, Any]]:
    """Transcribe locally with FunASR SenseVoiceSmall (fast CPU Chinese + emotion tags)."""
    global _CACHED_FUNASR_MODEL
    if not file_path.is_file() or not _has_module("funasr"):
        return None
    try:
        from funasr import AutoModel

        with _MODEL_LOCK:
            if _CACHED_FUNASR_MODEL is None:
                model_name = os.environ.get("NAVORA_FUNASR_MODEL", "iic/SenseVoiceSmall")
                _CACHED_FUNASR_MODEL = AutoModel(
                    model=model_name,
                    vad_model="fsmn-vad",
                    vad_kwargs={"max_single_segment_time": 30000},
                    device=os.environ.get("NAVORA_ASR_DEVICE", "cpu"),
                    disable_update=True,
                )
            model = _CACHED_FUNASR_MODEL

        res = model.generate(
            input=str(file_path),
            cache={},
            language="auto",
            use_itn=True,
            batch_size_s=60,
            merge_vad=True,
        )
        if not res or not isinstance(res, list):
            return None
        raw_text = str((res[0] or {}).get("text") or "").strip()
        if not raw_text:
            return None
        clean_text, tone, _events = parse_sensevoice_output(raw_text)
        vad_windows = _detect_speech_windows_vad(file_path)
        return {
            "text": clean_text,
            "tone_tag": tone,
            "vad_windows": vad_windows,
            "provider": "local_funasr_sensevoice",
        }
    except Exception:
        return None


def _resolve_whisper_model_size() -> str:
    env_model = (os.environ.get("NAVORA_WHISPER_MODEL") or "").strip()
    if env_model:
        return env_model
    try:
        from config import conf

        cfg_model = (conf().get("voice_to_text_model") or "").strip()
        if cfg_model:
            return cfg_model
    except Exception:
        pass
    return "small"


def _load_whisper_model(model_size: str) -> Any:
    """Load faster-whisper model: prefer CUDA when runtime is available, else CPU INT8."""
    from faster_whisper import WhisperModel

    env_device = (os.environ.get("NAVORA_ASR_DEVICE") or "auto").strip().lower()
    candidates: List[Tuple[str, str]] = []
    if env_device == "cpu":
        candidates = [("cpu", "int8")]
    elif env_device == "cuda":
        candidates = [("cuda", "float16"), ("cpu", "int8")]
    else:
        cuda_available = False
        try:
            import ctranslate2

            cuda_available = ctranslate2.get_cuda_device_count() > 0
        except Exception:
            cuda_available = False
        if cuda_available:
            candidates.append(("cuda", "float16"))
        candidates.append(("cpu", "int8"))

    last_err: Optional[Exception] = None
    for device, compute_type in candidates:
        for local_only in (True, False):
            try:
                model = WhisperModel(
                    model_size,
                    device=device,
                    compute_type=compute_type,
                    local_files_only=local_only,
                )
                logger.info(
                    f"[Audio] Loaded faster-whisper model={model_size} device={device} compute_type={compute_type}"
                )
                return model
            except Exception as e:
                last_err = e
                if not local_only:
                    logger.debug(
                        f"[Audio] faster-whisper init failed on {device}/{compute_type}: {e}"
                    )
    raise last_err or RuntimeError("Failed to load faster-whisper model")


def _transcribe_with_faster_whisper(file_path: Path) -> Optional[Dict[str, Any]]:
    """Transcribe locally with faster-whisper (auto CUDA -> CPU INT8, timestamped segments)."""
    global _CACHED_WHISPER_MODEL
    if not file_path.is_file() or not _has_module("faster_whisper"):
        return None
    try:
        model_size = _resolve_whisper_model_size()
        with _MODEL_LOCK:
            if (
                _CACHED_WHISPER_MODEL is None
                or getattr(_CACHED_WHISPER_MODEL, "_navora_model_size", None) != model_size
            ):
                _CACHED_WHISPER_MODEL = _load_whisper_model(model_size)
                try:
                    setattr(_CACHED_WHISPER_MODEL, "_navora_model_size", model_size)
                except Exception:
                    pass
            model = _CACHED_WHISPER_MODEL

        raw_segments, _info = model.transcribe(
            str(file_path),
            vad_filter=True,
            initial_prompt=(
                "以下是普通话简体中文录音，可能包含待办事项、记忆图谱、复盘、定时任务、"
                "数据源、飞书、Notion、GitHub、DeepSeek、Navora 等词汇。"
            ),
        )
        segs: List[AudioSegment] = []
        texts: List[str] = []
        for s in raw_segments:
            txt = (getattr(s, "text", "") or "").strip()
            if not txt:
                continue
            texts.append(txt)
            segs.append(
                AudioSegment(
                    speaker_label="我",
                    start_ms=int(float(getattr(s, "start", 0.0)) * 1000),
                    end_ms=int(float(getattr(s, "end", 0.0)) * 1000),
                    transcript=txt[:300],
                    tone_tag=detect_tone_tag(txt),
                )
            )
        if not texts:
            return None
        return {
            "text": "\n".join(texts),
            "segments": segs,
            "tone_tag": detect_tone_tag("\n".join(texts)),
            "provider": "local_faster_whisper",
        }
    except Exception as e:
        logger.warning(f"[Audio] faster-whisper transcription failed: {e}")
        return None


def _refine_transcript_with_deepseek_flash(
    transcript: str,
    *,
    fallback_tone: str = "neutral",
    timeout_seconds: int = 18,
) -> Optional[Dict[str, str]]:
    """Use low-cost text-only deepseek-flash to distill an actionable idea & tone from local ASR."""
    text = (transcript or "").strip()
    if len(text) < 10:
        return None
    try:
        from agent.work.quota import _resolve_deepseek_credentials

        api_key, api_base, _ = _resolve_deepseek_credentials()
    except Exception:
        return None
    if not api_key:
        return None

    payload = {
        "model": "deepseek-flash",
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": (
                    "你是个人语音灵感提炼助手。请从语音转写文本中提炼一句核心灵感/行动要点，并判断整体语气。"
                    '严格输出 JSON：{"idea_summary":"一句话总结(不超过80字)","tone_tag":"neutral|hesitant|excited|urgent"}'
                ),
            },
            {"role": "user", "content": text[:2000]},
        ],
    }
    req = urllib.request.Request(
        f"{api_base}/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "Navora-Audio/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
            raw = json.loads(resp.read().decode("utf-8", errors="ignore"))
        content = str((((raw.get("choices") or [{}])[0].get("message") or {}).get("content")) or "").strip()
        start = content.find("{")
        if start == -1:
            return None
        parsed = json.loads(content[start:])
        idea = str(parsed.get("idea_summary") or "").strip()[:160]
        tone = str(parsed.get("tone_tag") or fallback_tone).strip()
        if tone not in ("neutral", "hesitant", "excited", "urgent"):
            tone = fallback_tone
        if idea:
            return {"idea_summary": idea, "tone_tag": tone}
    except Exception:
        return None
    return None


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


def _read_companion_transcript(path: Path) -> str:
    if not path.is_file():
        return ""
    for ext in (".txt", ".md"):
        sidecar = path.with_suffix(ext)
        if sidecar.is_file():
            try:
                return sidecar.read_text(encoding="utf-8", errors="ignore").strip()
            except OSError:
                pass
    return ""


def _run_local_asr_pipeline(
    path: Path,
    duration_ms: int,
    *,
    local_engine: str = "auto",
) -> Optional[Tuple[str, List[AudioSegment], str, str]]:
    """Run FunASR (preferred) or faster-whisper locally, returning (text, segments, tone, provider)."""
    engine = (local_engine or "auto").strip().lower()
    order = (
        ["funasr"]
        if engine == "funasr"
        else ["faster_whisper"]
        if engine == "faster_whisper"
        else ["funasr", "faster_whisper"]
    )
    for candidate in order:
        if candidate == "funasr":
            out = _transcribe_with_funasr(path)
            if out and out.get("text"):
                text = out["text"]
                tone = out.get("tone_tag") or "neutral"
                segs = _parse_transcript_lines(text, duration_ms, default_tone=tone)
                vad_windows = out.get("vad_windows") or []
                if vad_windows and len(segs) == 1:
                    segs[0].start_ms = vad_windows[0][0]
                    segs[0].end_ms = vad_windows[-1][1]
                return text, segs, tone, out["provider"]
        elif candidate == "faster_whisper":
            out = _transcribe_with_faster_whisper(path)
            if out and out.get("text"):
                return (
                    out["text"],
                    out.get("segments") or _parse_transcript_lines(out["text"], duration_ms),
                    out.get("tone_tag") or "neutral",
                    out["provider"],
                )
    return None


def analyze_audio(
    file_path: str | Path,
    *,
    mode: Optional[str] = None,
    transcript_hint: str = "",
    use_remote_api: Optional[bool] = None,
    local_engine: str = "auto",
    refine_with_llm: bool = True,
) -> AudioAnalysisResult:
    """Analyze a local audio file using the selected privacy/quality mode."""
    path = Path(file_path)
    peaks, duration_ms = extract_waveform_peaks(path)

    # Normalize mode while staying backward-compatible with ``use_remote_api``
    resolved_mode = (mode or "").strip().lower()
    if resolved_mode not in AUDIO_MODES:
        resolved_mode = "cloud_gemini" if use_remote_api is True else "local"

    # Mode 3: waveform_only (zero model dependency)
    if resolved_mode == "waveform_only":
        text = (transcript_hint or "").strip() or _read_companion_transcript(path)
        segments = _parse_transcript_lines(text, duration_ms)
        idea = extract_idea_summary(text, fallback_title=f"语音记录：{path.stem}")
        tone = detect_tone_tag(idea or text)
        return AudioAnalysisResult(
            file_path=str(path),
            title=path.stem,
            duration_ms=duration_ms,
            segments=segments,
            idea_summary=idea,
            tone_tag=tone,
            waveform_peaks=peaks,
            provider="waveform_only",
            mode="waveform_only",
        )

    # Mode 2: cloud_gemini (Gemini Native Audio with automatic local fallback)
    if resolved_mode == "cloud_gemini" and path.is_file():
        api_key = _resolve_gemini_api_key()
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
                    mode="cloud_gemini",
                )

    # Mode 1 (and cloud fallback): local hybrid pipeline
    text = (transcript_hint or "").strip()
    segments: List[AudioSegment] = []
    overall_tone = "neutral"
    provider = "local_fallback"

    if not text and path.is_file():
        asr_out = _run_local_asr_pipeline(path, duration_ms, local_engine=local_engine)
        if asr_out is not None:
            text, segments, overall_tone, provider = asr_out
        else:
            text = _read_companion_transcript(path)

    if not segments and text:
        segments = _parse_transcript_lines(text, duration_ms, default_tone=overall_tone)

    idea = extract_idea_summary(text, fallback_title=f"语音记录：{path.stem}")
    if overall_tone == "neutral":
        overall_tone = detect_tone_tag(idea or text)
        if overall_tone == "neutral":
            for seg in segments:
                if seg.tone_tag != "neutral":
                    overall_tone = seg.tone_tag
                    break

    # Optional low-cost text refinement via deepseek-flash (only when ASR actually produced text)
    if refine_with_llm and text and provider.startswith("local_") and provider != "local_fallback":
        refined = _refine_transcript_with_deepseek_flash(text, fallback_tone=overall_tone)
        if refined:
            idea = refined["idea_summary"]
            if overall_tone == "neutral" and refined["tone_tag"] != "neutral":
                overall_tone = refined["tone_tag"]

    return AudioAnalysisResult(
        file_path=str(path),
        title=path.stem,
        duration_ms=duration_ms,
        segments=segments,
        idea_summary=idea,
        tone_tag=overall_tone,
        waveform_peaks=peaks,
        provider=provider,
        mode=resolved_mode,
    )
