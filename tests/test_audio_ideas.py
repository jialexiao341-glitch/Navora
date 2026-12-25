# encoding:utf-8
"""Tests for P2 Sprint 5: Native audio analyzer, WAV waveform extraction,
local audio folder connector, project matching, and Audio Ideas Web APIs."""

from __future__ import annotations

import json
import math
import struct
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from agent.connectors.local_audio import (
    get_audio_idea_store,
    reset_audio_idea_store,
)
from agent.connectors.runner import (
    get_connector_runner,
    get_connector_store,
    reset_connectors,
)
from agent.memory.dream_pipeline import get_graph_store, reset_graph_store
from agent.todo.service import reset_todo_store
from voice.multimodal_audio import (
    analyze_audio,
    detect_audio_engines,
    parse_sensevoice_output,
)


def _write_test_wav(path: Path, seconds: float = 1.0, rate: int = 8000) -> None:
    n_frames = int(seconds * rate)
    samples = [
        int(12000 * math.sin(2.0 * math.pi * 440.0 * i / rate))
        for i in range(n_frames)
    ]
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(struct.pack(f"<{n_frames}h", *samples))


class TestAudioIdeas(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.workspace = Path(self._tmp.name)
        reset_audio_idea_store()
        reset_connectors()
        reset_graph_store()
        reset_todo_store()

    def tearDown(self):
        reset_audio_idea_store()
        reset_connectors()
        reset_graph_store()
        reset_todo_store()
        self._tmp.cleanup()

    def test_wav_waveform_speaker_tone_and_idea_extraction(self):
        wav_path = self.workspace / "午休录音.wav"
        _write_test_wav(wav_path, seconds=1.5)
        wav_path.with_suffix(".txt").write_text(
            "同事：每次一下雨，热汤不到中午就卖空了。\n"
            "我：诶……那备货单能不能直接跟着天气走？\n",
            encoding="utf-8",
        )

        res = analyze_audio(wav_path, use_remote_api=False)
        self.assertGreaterEqual(res.duration_ms, 1400)
        self.assertEqual(len(res.waveform_peaks), 32)
        self.assertEqual(len(res.segments), 2)
        self.assertEqual(res.segments[0].speaker_label, "同事")
        self.assertEqual(res.segments[1].speaker_label, "我")
        self.assertEqual(res.tone_tag, "hesitant")
        self.assertIn("备货单", res.idea_summary)

    def test_local_audio_connector_links_existing_project(self):
        # Seed an existing project node in the memory graph
        graph = get_graph_store(self.workspace)
        graph.upsert_entity("project", "门店备货", summary="门店日常备货计划")

        audio_dir = self.workspace / "recordings"
        audio_dir.mkdir()
        wav_path = audio_dir / "lunch_memo.wav"
        _write_test_wav(wav_path, seconds=1.0)
        wav_path.with_suffix(".txt").write_text(
            "我：建议预报有雨时，门店备货单提前多备热汤！",
            encoding="utf-8",
        )

        store = get_connector_store(self.workspace)
        runner = get_connector_runner(self.workspace)
        conn = store.create_connector(
            "local_audio",
            "午休录音目录",
            {"path": str(audio_dir), "use_remote_api": False},
        )

        res1 = runner.sync_connector(conn["id"])
        self.assertEqual(res1["status"], "ok")
        self.assertEqual(res1["ingested"], 1)

        ideas = get_audio_idea_store(self.workspace).list_ideas()
        self.assertEqual(len(ideas), 1)
        self.assertEqual(ideas[0]["matched_project_name"], "门店备货")
        self.assertEqual(ideas[0]["tone_tag"], "excited")

        # Second sync should skip unchanged file
        res2 = runner.sync_connector(conn["id"])
        self.assertEqual(res2["ingested"], 0)

    def test_audio_ideas_web_api_roundtrip(self):
        from channel.web.web_channel import build_app

        app = build_app()
        with patch("common.state_dir.shared_root", return_value=self.workspace), \
             patch("channel.web.api.audio_ideas._require_auth", return_value=None):
            res = app.request(
                "/api/audio/analyze",
                method="POST",
                data=json.dumps({
                    "title": "灵感速记.wav",
                    "transcript": "我：太好了，可以把日报自动推送到桌面通知！",
                    "use_remote_api": False,
                }),
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(res.status.split()[0], "200")
            body = json.loads(res.data.decode("utf-8"))
            self.assertEqual(body["status"], "success")
            self.assertEqual(body["idea"]["tone_tag"], "excited")

            res_list = app.request("/api/audio/ideas?limit=10", method="GET")
            list_body = json.loads(res_list.data.decode("utf-8"))
            self.assertEqual(len(list_body["ideas"]), 1)

            res_eng = app.request("/api/audio/engines", method="GET")
            eng_body = json.loads(res_eng.data.decode("utf-8"))
            self.assertEqual(eng_body["status"], "success")
            self.assertIn("funasr", eng_body["engines"])
            self.assertIn("faster_whisper", eng_body["engines"])
            self.assertIn("silero_vad", eng_body["engines"])

    def test_hybrid_local_modes_sensevoice_and_waveform_only(self):
        # 1. SenseVoice inline emotion/event tag parsing
        clean, tone, events = parse_sensevoice_output(
            "<|zh|><|HAPPY|><|Speech|><|Laughter|>明天把备货单接入天气预报"
        )
        self.assertEqual(clean, "明天把备货单接入天气预报")
        self.assertEqual(tone, "excited")
        self.assertIn("Laughter", events)

        # 2. Waveform-only mode skips local ASR & remote API
        wav_path = self.workspace / "quick_note.wav"
        _write_test_wav(wav_path, seconds=0.8)
        wf_res = analyze_audio(wav_path, mode="waveform_only")
        self.assertEqual(wf_res.provider, "waveform_only")
        self.assertEqual(wf_res.mode, "waveform_only")
        self.assertEqual(len(wf_res.waveform_peaks), 32)

        # 3. Local hybrid pipeline: FunASR + DeepSeek Flash refiner
        fake_asr = {
            "text": "我们下周把备货单和天气接口打通",
            "tone_tag": "excited",
            "vad_windows": [(200, 750)],
            "provider": "local_funasr_sensevoice",
        }
        fake_refined = {
            "idea_summary": "下周将门店备货单接入天气接口",
            "tone_tag": "excited",
        }
        with patch("voice.multimodal_audio._transcribe_with_funasr", return_value=fake_asr), \
             patch("voice.multimodal_audio._refine_transcript_with_deepseek_flash", return_value=fake_refined):
            loc_res = analyze_audio(wav_path, mode="local", local_engine="funasr")
        self.assertEqual(loc_res.provider, "local_funasr_sensevoice")
        self.assertEqual(loc_res.idea_summary, "下周将门店备货单接入天气接口")
        self.assertEqual(loc_res.tone_tag, "excited")
        self.assertEqual(loc_res.segments[0].start_ms, 200)

        # 4. Capability probe returns all expected engines
        probe = detect_audio_engines()
        self.assertEqual(probe["default_mode"], "local")
        self.assertEqual(set(probe["modes"]), {"local", "cloud_gemini", "waveform_only"})


if __name__ == "__main__":
    unittest.main()
