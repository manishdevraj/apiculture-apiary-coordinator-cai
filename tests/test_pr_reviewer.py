"""Unit tests for scripts/review_pr.py and scripts/agent_team_reviewer.py."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import scripts.agent_team_reviewer as agent_reviewer
from scripts import review_pr


def test_deterministic_checks_detect_leaked_key_and_tracked_env() -> None:
    fake_secret = "AIza" + "AbCdEfGhIjKlMnOpQrStUvWxYz1234"
    diff = (
        "diff --git a/src/app/api.py b/src/app/api.py\n"
        "+++ b/src/app/api.py\n"
        f'+API_KEY = "{fake_secret}"\n'
    )
    audit = review_pr.run_deterministic_checks(
        changed_files=[".env", "src/app/api.py"],
        diff_text=diff,
        branch_name="feat/m4-api-eval",
    )
    assert audit.has_hard_blocker is True
    assert any(".env" in item for item in audit.secret_findings)
    assert any("GOOGLE_API_KEY" in item for item in audit.secret_findings)


def test_deterministic_checks_enforce_member_branch_boundaries() -> None:
    audit_ok = review_pr.run_deterministic_checks(
        changed_files=["src/nlu/extractor.py", "tests/test_nlu.py"],
        diff_text="",
        branch_name="feat/m2-nlu",
    )
    assert audit_ok.boundary_findings == []

    audit_violation = review_pr.run_deterministic_checks(
        changed_files=["src/nlu/extractor.py", "src/domain/rules_engine.py"],
        diff_text="",
        branch_name="feat/m2-nlu",
    )
    assert len(audit_violation.boundary_findings) == 1
    assert "src/domain/rules_engine.py" in audit_violation.boundary_findings[0]


def test_full_mode_runs_planner_worker_verifier_in_order(
    capsys: pytest.CaptureFixture[str],
) -> None:
    called_models: list[str] = []
    fake_key = "AIzaSyReviewerKeyTest5678"

    class StubClient:
        def __init__(self, api_key: str) -> None:
            assert api_key == fake_key
            self.models = SimpleNamespace(generate_content=self._gen)

        @staticmethod
        def _gen(model: str, contents: str) -> SimpleNamespace:
            called_models.append(model)
            if len(called_models) == 1:
                return SimpleNamespace(text="- Check rules\n- Check tests")
            if len(called_models) == 2:
                return SimpleNamespace(text="No critical issues found.")
            return SimpleNamespace(text="All checks look good.\nVERDICT: PASS")

    env = {
        "GEMINI_API_KEY": fake_key,
        "PLANNER_MODEL": "gemini-3.8-flash",
        "WORKER_MODEL": "gemini-4-hydrogen",
        "VERIFIER_MODEL": "gemini-3.8-flash",
    }
    with (
        patch.dict("os.environ", env, clear=True),
        patch.object(review_pr, "load_dotenv"),
        patch.object(review_pr, "get_changed_files", return_value=["tests/test_nlu.py"]),
        patch.object(review_pr, "get_diff_text", return_value="+++ b/tests/test_nlu.py\n+assert True\n"),
        patch.object(review_pr, "get_current_branch", return_value="feat/m2-nlu"),
        patch.object(review_pr.genai, "Client", StubClient),
    ):
        rc = review_pr.main(["--mode", "full", "--pr-title", "feat(nlu): add tests"])

    out = capsys.readouterr().out
    assert rc == 0
    assert called_models == ["gemini-3.8-flash", "gemini-4-hydrogen", "gemini-3.8-flash"]
    assert fake_key not in out
    assert "AIza...5678" in out
    assert "VERDICT: PASS" in out


def test_ci_verify_blocks_on_verdict_block_and_agent_shim_delegates(
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake_key = "AIzaSyReviewerKeyTest9999"

    class StubBlockClient:
        def __init__(self, api_key: str) -> None:
            self.models = SimpleNamespace(
                generate_content=lambda model, contents: SimpleNamespace(
                    text="Critical issue: missing status envelope.\nVERDICT: BLOCK"
                )
            )

    env = {
        "GEMINI_API_KEY": fake_key,
        "VERIFIER_MODEL": "gemini-3.8-flash",
    }
    with (
        patch.dict("os.environ", env, clear=True),
        patch.object(review_pr, "load_dotenv"),
        patch.object(review_pr, "get_changed_files", return_value=["src/nlu/generator.py"]),
        patch.object(review_pr, "get_diff_text", return_value="+++ b/src/nlu/generator.py\n+pass\n"),
        patch.object(review_pr, "get_current_branch", return_value="feat/m2-nlu"),
        patch.object(review_pr.genai, "Client", StubBlockClient),
    ):
        rc = agent_reviewer.main(["--mode", "ci-verify", "--base-ref", "origin/main", "--pr-title", "test"])

    out = capsys.readouterr().out
    assert rc == 1
    assert "VERDICT: BLOCK" in out


def test_dry_run_mode_succeeds_offline() -> None:
    with (
        patch.object(review_pr, "get_changed_files", return_value=["docs/requirements.md"]),
        patch.object(review_pr, "get_diff_text", return_value="+++ b/docs/requirements.md\n+ok\n"),
        patch.object(review_pr, "get_current_branch", return_value="chore/docs"),
    ):
        rc = review_pr.main(["--mode", "ci-verify", "--dry-run"])
    assert rc == 0


def test_ci_verify_falls_back_on_503_high_demand(
    capsys: pytest.CaptureFixture[str],
) -> None:
    attempted_models: list[str] = []
    fake_key = "AIzaSyFallbackTestKey4321"

    class Stub503ThenPassClient:
        def __init__(self, api_key: str) -> None:
            self.models = SimpleNamespace(generate_content=self._gen)

        @staticmethod
        def _gen(model: str, contents: str) -> SimpleNamespace:
            attempted_models.append(model)
            if model == "gemini-3.8-flash":
                raise RuntimeError(
                    "503 UNAVAILABLE. This model is currently experiencing high demand."
                )
            return SimpleNamespace(text="Audit succeeded via fallback.\nVERDICT: PASS")

    env = {
        "GEMINI_API_KEY": fake_key,
        "VERIFIER_MODEL": "gemini-3.8-flash",
        "VERIFIER_FALLBACK_MODEL": "gemini-3.5-flash-lite",
    }
    with (
        patch.dict("os.environ", env, clear=True),
        patch.object(review_pr, "load_dotenv"),
        patch.object(review_pr, "get_changed_files", return_value=["scripts/review_pr.py"]),
        patch.object(review_pr, "get_diff_text", return_value="+++ b/scripts/review_pr.py\n+pass\n"),
        patch.object(review_pr, "get_current_branch", return_value="chore/ai-studio-pr-reviewer"),
        patch.object(review_pr.genai, "Client", Stub503ThenPassClient),
    ):
        rc = review_pr.main(["--mode", "ci-verify", "--pr-title", "fallback test"])

    out = capsys.readouterr().out
    assert rc == 0
    assert attempted_models == ["gemini-3.8-flash", "gemini-3.5-flash-lite"]
    assert "verifier=gemini-3.5-flash-lite" in out
    assert "VERDICT: PASS" in out


def test_ci_verify_does_not_swallow_non_transient_auth_errors() -> None:
    attempted_models: list[str] = []
    fake_key = "AIzaSyBadAuthKeyTest0000"

    class StubAuthFailClient:
        def __init__(self, api_key: str) -> None:
            self.models = SimpleNamespace(generate_content=self._gen)

        @staticmethod
        def _gen(model: str, contents: str) -> SimpleNamespace:
            attempted_models.append(model)
            raise RuntimeError("401 UNAUTHENTICATED: API key not valid")

    env = {
        "GEMINI_API_KEY": fake_key,
        "VERIFIER_MODEL": "gemini-3.8-flash",
        "VERIFIER_FALLBACK_MODEL": "gemini-3.5-flash-lite",
    }
    with (
        patch.dict("os.environ", env, clear=True),
        patch.object(review_pr, "load_dotenv"),
        patch.object(review_pr, "get_changed_files", return_value=["scripts/review_pr.py"]),
        patch.object(review_pr, "get_diff_text", return_value="+++ b/scripts/review_pr.py\n+pass\n"),
        patch.object(review_pr, "get_current_branch", return_value="chore/ai-studio-pr-reviewer"),
        patch.object(review_pr.genai, "Client", StubAuthFailClient),
    ):
        rc = review_pr.main(["--mode", "ci-verify", "--pr-title", "auth fail test"])

    assert rc == 1
    assert attempted_models == ["gemini-3.8-flash"]
