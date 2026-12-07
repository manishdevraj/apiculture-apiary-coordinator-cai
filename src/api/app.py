"""Flask application factory, pipeline orchestration, and entrypoint (`src.api.app:app`)."""

from __future__ import annotations

import importlib
import os
import time
from pathlib import Path
from typing import Any

from flask import Flask, Response, current_app, jsonify, render_template, request

from src.api.orchestrator import (
    _VALIDATION_ERROR_CODES,
    ApiaryOrchestrator,
    ApiConfig,
    _state_to_dict,
)
from src.api.routes import api_bp
from src.dialogue import DialogueSessionManager

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


def _resolve_dialogue_manager(
    orchestrator: ApiaryOrchestrator,
) -> DialogueSessionManager:
    """Return M1's `DialogueSessionManager` bound to the orchestrator's state path."""
    existing = getattr(orchestrator, "dialogue_manager", None)
    if existing is not None:
        return existing
    return DialogueSessionManager(state_path=orchestrator.config.state_json_path)


def _resolve_rules_engine(orchestrator: ApiaryOrchestrator) -> Any:
    """Resolve Member 3's RulesEngine when available, otherwise use the attached executor."""
    if getattr(orchestrator, "_domain_attached", False):
        return orchestrator.domain_executor

    for module_name in ("src.domain", "src.domain.rules_engine"):
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        engine_cls = getattr(module, "RulesEngine", None)
        if engine_cls is not None:
            try:
                return engine_cls(state_path=orchestrator.config.state_json_path)
            except TypeError:
                return engine_cls()

    return orchestrator.domain_executor


def _elapsed_ms(start_time: float) -> float:
    """Return elapsed wall-clock milliseconds since `start_time` (`time.perf_counter()`)."""
    return round((time.perf_counter() - start_time) * 1000.0, 3)


def run_chat_pipeline(
    flask_app: Flask,
    *,
    session_id: str,
    message: str,
    dry_run: bool = False,
    start_time: float | None = None,
) -> tuple[dict[str, Any], int]:
    """Delegate turn orchestration to `ApiaryOrchestrator.handle_turn()`."""
    pipeline_start = start_time if start_time is not None else time.perf_counter()
    orchestrator: ApiaryOrchestrator = flask_app.extensions["orchestrator"]

    outcome = orchestrator.handle_turn(
        session_id=session_id,
        message=message,
        dry_run=dry_run,
    )
    body = outcome.to_dict()
    body["latency_ms"] = _elapsed_ms(pipeline_start)
    is_blocked = outcome.intent == "BLOCKED_INPUT" or (
        outcome.tool_result is not None
        and outcome.tool_result.code in _VALIDATION_ERROR_CODES
    )
    return body, (400 if is_blocked else 200)


def _get_existing_session_state(dialogue_manager: Any, session_id: str) -> dict[str, Any] | None:
    """Read an existing session's state without creating a new session on miss."""
    cleaned_id = session_id.strip() if isinstance(session_id, str) else ""
    if not cleaned_id:
        return None

    if hasattr(dialogue_manager, "get_session"):
        found = dialogue_manager.get_session(cleaned_id)
        return _state_to_dict(found) if found is not None else None

    if hasattr(dialogue_manager, "_load_store"):
        store = dialogue_manager._load_store()
        sessions = store.get("sessions", {}) if isinstance(store, dict) else {}
        raw = sessions.get(cleaned_id) if isinstance(sessions, dict) else None
        return _state_to_dict(raw) if isinstance(raw, dict) else None

    session_store = getattr(dialogue_manager, "session_store", None)
    if session_store is not None and hasattr(session_store, "get_session"):
        found = session_store.get_session(cleaned_id)
        return _state_to_dict(found) if found is not None else None

    return None


def create_app(
    *,
    config: ApiConfig | None = None,
    orchestrator: ApiaryOrchestrator | None = None,
    dialogue_manager: Any | None = None,
    rules_engine: Any | None = None,
    testing: bool = False,
) -> Flask:
    """Create and configure the ApiGuard Flask application."""
    resolved_config = config or ApiConfig.from_env()
    resolved_orchestrator = orchestrator or ApiaryOrchestrator(config=resolved_config)

    if dialogue_manager is not None:
        resolved_orchestrator.dialogue_manager = dialogue_manager
    else:
        resolved_orchestrator.dialogue_manager = _resolve_dialogue_manager(
            resolved_orchestrator
        )

    if rules_engine is not None:
        resolved_orchestrator.domain_executor = rules_engine
        resolved_orchestrator._domain_attached = True
    elif not getattr(resolved_orchestrator, "_domain_attached", False):
        resolved_rules = _resolve_rules_engine(resolved_orchestrator)
        if resolved_rules is not resolved_orchestrator.domain_executor:
            resolved_orchestrator.domain_executor = resolved_rules
            resolved_orchestrator._domain_attached = True

    flask_app = Flask(__name__, template_folder=str(TEMPLATES_DIR))
    flask_app.config["TESTING"] = testing
    flask_app.json.sort_keys = False
    flask_app.extensions["api_config"] = resolved_config
    flask_app.extensions["orchestrator"] = resolved_orchestrator
    flask_app.extensions["dialogue_manager"] = resolved_orchestrator.dialogue_manager
    flask_app.extensions["rules_engine"] = resolved_orchestrator.domain_executor

    @flask_app.get("/")
    def index() -> str:
        """Serve the ApiGuard chat and apiary inspection dashboard."""
        return render_template("index.html")

    @flask_app.get("/health")
    def health() -> tuple[Response, int]:
        """Return server status, LLM mode/model ID, and live repository dataset counts."""
        active_orchestrator: ApiaryOrchestrator = current_app.extensions["orchestrator"]
        return jsonify(active_orchestrator.health_status()), 200

    @flask_app.get("/state/<session_id>")
    def get_state(session_id: str) -> tuple[Response, int]:
        """Read-only inspection endpoint for a session's current dialogue state."""
        active_dm = current_app.extensions["dialogue_manager"]
        state = _get_existing_session_state(active_dm, session_id)
        if state is None:
            return (
                jsonify(
                    {
                        "status": "FAILED",
                        "code": "SESSION_NOT_FOUND",
                        "message": f"Session '{session_id}' was not found.",
                        "session_id": session_id,
                        "state": None,
                    }
                ),
                404,
            )
        return (
            jsonify(
                {
                    "status": "SUCCESS",
                    "session_id": session_id,
                    "state": state,
                }
            ),
            200,
        )

    @flask_app.post("/chat")
    def chat() -> tuple[Response, int]:
        """Handle HTTP validation and delegate turn orchestration to `run_chat_pipeline`."""
        request_start = time.perf_counter()

        def _error_response(reply_text: str, status_code: int) -> tuple[Response, int]:
            return (
                jsonify(
                    {
                        "reply": reply_text,
                        "status": "FAILED",
                        "state": {},
                        "latency_ms": _elapsed_ms(request_start),
                    }
                ),
                status_code,
            )

        if not request.is_json:
            return _error_response(
                "[STATUS: FAILED] Unsupported Media Type: Content-Type must be application/json.",
                415,
            )

        payload: Any = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return _error_response(
                "[STATUS: FAILED] Request body must be a valid JSON object.",
                400,
            )

        for field_name in ("session_id", "message"):
            value = payload.get(field_name)
            if not isinstance(value, str) or not value.strip():
                return _error_response(
                    f"[STATUS: FAILED] Field '{field_name}' is required and must be a non-empty string.",
                    400,
                )

        body, http_status = run_chat_pipeline(
            current_app,
            session_id=payload["session_id"].strip(),
            message=payload["message"].strip(),
            dry_run=bool(payload.get("dry_run", False)),
            start_time=request_start,
        )
        body["latency_ms"] = _elapsed_ms(request_start)
        return jsonify(body), http_status

    flask_app.register_blueprint(api_bp)
    _register_error_handlers(flask_app)
    return flask_app


def _register_error_handlers(flask_app: Flask) -> None:
    """Return consistent JSON error envelopes for HTTP errors."""

    @flask_app.errorhandler(404)
    def handle_not_found(_err: Exception) -> tuple[Response, int]:
        return (
            jsonify(
                {
                    "status": "FAILED",
                    "code": "NOT_FOUND",
                    "message": "Requested endpoint was not found.",
                }
            ),
            404,
        )

    @flask_app.errorhandler(405)
    def handle_method_not_allowed(_err: Exception) -> tuple[Response, int]:
        return (
            jsonify(
                {
                    "status": "FAILED",
                    "code": "METHOD_NOT_ALLOWED",
                    "message": "HTTP method is not allowed for this endpoint.",
                }
            ),
            405,
        )

    @flask_app.errorhandler(500)
    def handle_internal_error(_err: Exception) -> tuple[Response, int]:
        return (
            jsonify(
                {
                    "status": "FAILED",
                    "code": "INTERNAL_SERVER_ERROR",
                    "message": "An unexpected internal server error occurred.",
                }
            ),
            500,
        )


app = create_app()

if __name__ == "__main__":
    runtime_config = app.extensions["api_config"]
    app.run(
        host=os.getenv("FLASK_HOST", "127.0.0.1"),
        port=runtime_config.flask_port,
        debug=(runtime_config.app_env == "development"),
    )
