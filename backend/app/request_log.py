"""Bounded operational request records: allowlisted metadata, never raw inputs."""
import json
import logging
import re
from logging.handlers import RotatingFileHandler
from threading import Lock
from .time import iso, now


ARTICLE_ROUTE = "/api/fire/admin/v1/articles"
DRAFT_WRITES = {("POST", ARTICLE_ROUTE), ("PUT", ARTICLE_ROUTE + "/{article_id}"),
                ("PUT", ARTICLE_ROUTE + "/{article_id}/links")}


class RequestLog:
    def __init__(self, data_dir, max_bytes=5 * 1024 * 1024, backups=4):
        self.path = data_dir.resolve() / "logs" / "requests.jsonl"
        self.handler = RotatingFileHandler(self.path, maxBytes=max_bytes, backupCount=backups, encoding="utf-8", delay=True)
        self.lock = Lock()

    def write(self, request, status, duration_ms):
        if not request.url.path.startswith("/api/fire/"):
            return
        route = request.scope.get("route")
        payload = {"timestamp": iso(now()), "level": "error" if status >= 500 else "warn" if status >= 400 else "info",
                   "event": "http.request", "requestId": request.state.request_id,
                   "method": request.method, "route": getattr(route, "path", "[unmatched]"),
                   "status": status, "durationMs": max(0, round(duration_ms, 1))}
        key = getattr(request.state, "error_key", "")
        # 客户端编号只关联草稿写请求，服务端仍然独立签发 requestId。
        if (request.method, payload["route"]) in DRAFT_WRITES:
            client_id = request.headers.get("X-Client-Request-Id", "")
            if re.fullmatch(r"[0-9a-f]{32}", client_id):
                payload["clientRequestId"] = client_id
        if key:
            payload["errorKey"] = key
        evidence = getattr(request.state, "yiyi_diagnostic", None)
        if isinstance(evidence, dict):
            # 只记录本地生成的协议元数据，关联本地请求号；不记录正文、媒体URL或上游原文。
            payload["upstreamError"] = {key: evidence.get(key) for key in
                ("code", "stage", "httpStatus", "businessCode", "upstreamCode", "upstreamRequestId")}
        # Only allowlisted metadata enters the log, not exception text or URL parameters.
        record = logging.LogRecord("fire.requests", logging.INFO, "", 0, json.dumps(payload, ensure_ascii=False), (), None)
        with self.lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.handler.handle(record)
            except (OSError, ValueError):
                pass  # An unavailable diagnostic file must not change the business response.
            finally:
                self.handler.close()
