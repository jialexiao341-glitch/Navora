"""Voice Memo & Native Audio Ideas endpoints: /api/audio/*."""

import json
from urllib.parse import quote

import web

from agent.connectors.local_audio import get_audio_idea_store
from channel.web.core._common import _require_auth
from common.log import logger
from voice.multimodal_audio import analyze_audio


def _decorate_idea(item: dict) -> dict:
    out = dict(item)
    fp = out.get("file_path") or ""
    out["audio_url"] = f"/api/file?path={quote(fp, safe='')}" if fp else ""
    return out


class AudioIdeasHandler:
    def GET(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            params = web.input(limit="20")
            try:
                limit = max(1, min(50, int(params.limit)))
            except (TypeError, ValueError):
                limit = 20
            items = [_decorate_idea(i) for i in get_audio_idea_store().list_ideas(limit=limit)]
            return json.dumps({"status": "success", "ideas": items}, ensure_ascii=False)
        except Exception as e:
            logger.error(f"[WebChannel] AudioIdeas GET error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)


class AudioAnalyzeHandler:
    def POST(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            raw = web.data()
            body = json.loads(raw.decode("utf-8")) if raw else {}
            file_path = (body.get("file_path") or "").strip()
            transcript = (body.get("transcript") or "").strip()
            if not file_path and not transcript:
                return json.dumps(
                    {"status": "error", "message": "file_path or transcript is required"},
                    ensure_ascii=False,
                )
            target = file_path or (body.get("title") or "语音灵感.wav")
            res = analyze_audio(
                target,
                transcript_hint=transcript,
                use_remote_api=bool(body.get("use_remote_api", True)),
            )
            saved = get_audio_idea_store().save_analysis(res)
            return json.dumps(
                {"status": "success", "idea": _decorate_idea(saved)},
                ensure_ascii=False,
            )
        except Exception as e:
            logger.error(f"[WebChannel] AudioAnalyze POST error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)
