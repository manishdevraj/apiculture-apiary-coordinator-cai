"""HTTP route definitions for ApiGuard Flask API.

Routes only handle HTTP request parsing, status codes, and JSON serialization.
All conversational orchestration lives in `src.api.orchestrator`.
"""

from __future__ import annotations

import time
import uuid
from typing import Any

from flask import Blueprint, Response, current_app, jsonify, request

from src.api.evaluator import ApiEvaluator
from src.api.orchestrator import _VALIDATION_ERROR_CODES, ApiaryOrchestrator

api_bp = Blueprint("api", __name__)


def _get_orchestrator() -> ApiaryOrchestrator:
    return current_app.extensions["orchestrator"]


@api_bp.get("/api")
def api_index() -> tuple[Response, int]:
    """Return service metadata and available API endpoints."""
    return (
        jsonify(
            {
                "service": "ApiGuard Apiculture Coordinator API",
                "status": "ok",
                "endpoints": {
                    "ui": "GET /",
                    "api_index": "GET /api",
                    "health": "GET /health",
                    "chat": "POST /api/chat",
                    "session_get": "GET /api/sessions/<session_id>",
                    "session_delete": "DELETE /api/sessions/<session_id>",
                    "hives_list": "GET /api/hives",
                    "hive_get": "GET /api/hives/<hive_id>",
                    "evaluate": "POST /api/evaluate",
                },
            }
        ),
        200,
    )


@api_bp.post("/api/chat")
def chat() -> tuple[Response, int]:
    """Handle one conversational turn via `ApiaryOrchestrator`."""
    request_start = time.perf_counter()
    payload: Any = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return (
            jsonify(
                {
                    "status": "FAILED",
                    "code": "INVALID_JSON",
                    "message": "Request body must be a valid JSON object.",
                }
            ),
            400,
        )

    message = payload.get("message")
    if not isinstance(message, str):
        return (
            jsonify(
                {
                    "status": "FAILED",
                    "code": "MISSING_MESSAGE",
                    "message": "Field 'message' is required and must be a string.",
                }
            ),
            400,
        )

    raw_session_id = payload.get("session_id")
    if raw_session_id is None:
        session_id = f"sess-{uuid.uuid4().hex[:12]}"
    elif isinstance(raw_session_id, str) and raw_session_id.strip():
        session_id = raw_session_id.strip()
    else:
        return (
            jsonify(
                {
                    "status": "FAILED",
                    "code": "INVALID_SESSION_ID",
                    "message": "Field 'session_id' must be a non-empty string when provided.",
                }
            ),
            400,
        )

    dry_run = bool(payload.get("dry_run", False))
    outcome = _get_orchestrator().handle_turn(
        session_id=session_id,
        message=message,
        dry_run=dry_run,
    )
    body = outcome.to_dict()
    body["latency_ms"] = round((time.perf_counter() - request_start) * 1000.0, 3)
    http_status = (
        400
        if (
            outcome.intent == "BLOCKED_INPUT"
            or (
                outcome.tool_result is not None
                and outcome.tool_result.code in _VALIDATION_ERROR_CODES
            )
        )
        else 200
    )
    return jsonify(body), http_status


@api_bp.get("/api/sessions/<session_id>")
def get_session(session_id: str) -> tuple[Response, int]:
    """Retrieve stored multi-turn dialogue state for a session."""
    session = _get_orchestrator().get_session(session_id)
    if session is None:
        return (
            jsonify(
                {
                    "status": "FAILED",
                    "code": "SESSION_NOT_FOUND",
                    "message": f"Session '{session_id}' was not found.",
                }
            ),
            404,
        )
    return jsonify({"status": "SUCCESS", "session": session}), 200


@api_bp.delete("/api/sessions/<session_id>")
def delete_session(session_id: str) -> tuple[Response, int]:
    """Delete stored dialogue state for a session."""
    deleted = _get_orchestrator().reset_session(session_id)
    if not deleted:
        return (
            jsonify(
                {
                    "status": "FAILED",
                    "code": "SESSION_NOT_FOUND",
                    "message": f"Session '{session_id}' was not found.",
                }
            ),
            404,
        )
    return jsonify({"status": "SUCCESS", "session_id": session_id, "deleted": True}), 200


@api_bp.get("/api/hives")
def list_hives() -> tuple[Response, int]:
    """List hive records, optionally filtered by `apiary_id` query parameter."""
    apiary_id = request.args.get("apiary_id")
    hives = _get_orchestrator().list_hives(apiary_id=apiary_id)
    return jsonify({"status": "SUCCESS", "count": len(hives), "hives": hives}), 200


@api_bp.get("/api/hives/<hive_id>")
def get_hive(hive_id: str) -> tuple[Response, int]:
    """Fetch a single hive status envelope by `hive_id`."""
    result = _get_orchestrator().get_hive(hive_id)
    http_status = 200 if result.status == "SUCCESS" else 404
    return jsonify(result.model_dump()), http_status


@api_bp.post("/api/evaluate")
def run_evaluation() -> tuple[Response, int]:
    """Execute automated multi-turn evaluation scenarios in an isolated temporary store."""
    payload: Any = request.get_json(silent=True) or {}
    strict_domain = bool(payload.get("strict_domain", False)) if isinstance(payload, dict) else False
    evaluator = ApiEvaluator(
        orchestrator=_get_orchestrator(),
        strict_domain=strict_domain,
    )
    report = evaluator.evaluate()
    return jsonify({"status": "SUCCESS", "report": report.to_dict()}), 200
