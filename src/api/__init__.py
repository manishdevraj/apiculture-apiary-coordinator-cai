"""ApiGuard Flask API package (Member 4): app entrypoint, HTTP routes, orchestration, and evaluation."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from flask import Blueprint, Flask

    from src.api.app import app, create_app
    from src.api.evaluator import (
        ApiEvaluator,
        EvaluationReport,
        EvaluationScenario,
        EvaluationTurn,
        build_default_scenarios,
    )
    from src.api.orchestrator import ApiConfig, ApiaryOrchestrator, TurnOutcome
    from src.api.routes import api_bp

__all__ = [
    "ApiConfig",
    "ApiEvaluator",
    "ApiaryOrchestrator",
    "EvaluationReport",
    "EvaluationScenario",
    "EvaluationTurn",
    "TurnOutcome",
    "api_bp",
    "app",
    "build_default_scenarios",
    "create_app",
]


def __getattr__(name: str) -> Any:
    if name in ("app", "create_app"):
        from src.api import app as app_module

        return getattr(app_module, name)
    if name in ("ApiConfig", "ApiaryOrchestrator", "TurnOutcome"):
        from src.api import orchestrator

        return getattr(orchestrator, name)
    if name == "api_bp":
        from src.api import routes

        return routes.api_bp
    if name in (
        "ApiEvaluator",
        "EvaluationReport",
        "EvaluationScenario",
        "EvaluationTurn",
        "build_default_scenarios",
    ):
        from src.api import evaluator

        return getattr(evaluator, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
