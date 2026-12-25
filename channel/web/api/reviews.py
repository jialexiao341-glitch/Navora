"""Automated Daily & Weekly Review endpoints: /api/reviews/*."""

import json

import web

from agent.review.service import get_review_service, start_review_background_loop
from channel.web.core._common import _require_auth
from common.log import logger


class ReviewsHandler:
    def GET(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            start_review_background_loop()
            params = web.input(period_type="", limit="30")
            period_type = (params.period_type or "").strip() or None
            try:
                limit = max(1, min(100, int(params.limit)))
            except (TypeError, ValueError):
                limit = 30
            svc = get_review_service()
            reviews = svc.list_reviews(period_type=period_type, limit=limit)
            return json.dumps(
                {"status": "success", "reviews": reviews},
                ensure_ascii=False,
            )
        except Exception as e:
            logger.error(f"[WebChannel] Reviews GET error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)


class ReviewGenerateHandler:
    def POST(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            raw = web.data()
            body = json.loads(raw.decode("utf-8")) if raw else {}
            period_type = (body.get("period_type") or "daily").strip()
            svc = get_review_service()
            review = svc.generate_review(period_type=period_type)
            return json.dumps(
                {"status": "success", "review": review},
                ensure_ascii=False,
            )
        except Exception as e:
            logger.error(f"[WebChannel] ReviewGenerate error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)
