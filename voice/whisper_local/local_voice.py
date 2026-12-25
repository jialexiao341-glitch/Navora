"""Local offline ASR Voice provider backed by faster-whisper / FunASR."""

from __future__ import annotations

import os
from pathlib import Path

from bridge.reply import Reply, ReplyType
from common.log import logger
from config import conf
from voice.multimodal_audio import (
    _transcribe_with_faster_whisper,
    _transcribe_with_funasr,
)
from voice.voice import Voice


class LocalWhisperVoice(Voice):
    """Offline local speech-to-text for chat mic input (no cloud API key required)."""

    def voiceToText(self, voice_file):
        path = Path(voice_file)
        if not path.is_file():
            return Reply(ReplyType.ERROR, f"语音文件不存在: {voice_file}")

        configured_model = (conf().get("voice_to_text_model") or "").strip()
        if configured_model and not os.environ.get("NAVORA_WHISPER_MODEL"):
            os.environ["NAVORA_WHISPER_MODEL"] = configured_model

        logger.debug(f"[LocalWhisperVoice] transcribing {path}")
        result = _transcribe_with_funasr(path) or _transcribe_with_faster_whisper(path)
        if not result or not (result.get("text") or "").strip():
            return Reply(
                ReplyType.ERROR,
                "本地语音识别未检测到清晰语音，请靠近麦克风重试。",
            )

        text = result["text"].strip()
        logger.info(
            f"[LocalWhisperVoice] recognized ({result.get('provider')}): {text[:80]}"
        )
        return Reply(ReplyType.TEXT, text)

    def textToVoice(self, text):
        return Reply(ReplyType.ERROR, "本地 Whisper 仅支持语音转文字（ASR）")
