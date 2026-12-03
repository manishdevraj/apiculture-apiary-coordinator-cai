"""Unit tests for scripts/review_pr.py and scripts/agent_team_reviewer.py."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts import agent_team_reviewer as atr
from scripts import review_pr

# ---------------------------------------------------------------------------
# Tests for scripts/review_pr.py
# ---------------------------------------------------------------------------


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


def test_ci_verify_blocks_on_verdict_block(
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
        rc = review_pr.main(["--mode", "ci-verify", "--base-ref", "origin/main", "--pr-title", "test"])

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


# ---------------------------------------------------------------------------
# Tests for scripts/agent_team_reviewer.py (Pydantic structured pipeline)
# ---------------------------------------------------------------------------


def test_agent_team_path_safety_and_allowlists() -> None:
    assert atr.is_path_safe_and_allowed("M1", "src/dialogue/state_schema.py") is True
    assert atr.is_path_safe_and_allowed("M1", "evidence/m1/step1.log") is True
    assert atr.is_path_safe_and_allowed("M2", "src/nlu/extractor.py") is True
    assert atr.is_path_safe_and_allowed("M2", "tests/test_nlu.py") is True
    assert atr.is_path_safe_and_allowed("M2", "evidence/m2/step1_preprocess.log") is True
    assert atr.is_path_safe_and_allowed("M3", "data/seed_apiary_hives.json") is True
    assert atr.is_path_safe_and_allowed("M3", "evidence/m3/step1.log") is True
    assert atr.is_path_safe_and_allowed("M4", "requirements.txt") is True
    assert atr.is_path_safe_and_allowed("M4", ".env.example") is True
    assert atr.is_path_safe_and_allowed("M4", "evidence/m4/eval.log") is True

    # Reject traversal, absolute paths, and cross-member writes
    assert atr.is_path_safe_and_allowed("M2", "../etc/passwd") is False
    assert atr.is_path_safe_and_allowed("M2", "src/nlu/../../data/state.json") is False
    assert atr.is_path_safe_and_allowed("M2", "/tmp/evil.py") is False
    assert atr.is_path_safe_and_allowed("M2", "src/domain/rules_engine.py") is False
    assert atr.is_path_safe_and_allowed("M2", "evidence/m1/step1.log") is False
    assert atr.is_path_safe_and_allowed("M4", ".env") is False

    # Worker mode keeps shared D5 docs out of code-write scope, while PR verification allows them
    assert atr.is_path_safe_and_allowed("M2", "docs/AI_USAGE_LOG.md") is False
    assert (
        atr.check_ownership_violations(
            "M2",
            [
                "CONTRIBUTIONS.md",
                "docs/AI_USAGE_LOG.md",
                "report/.gitkeep",
                "report/technical_report.md",
                "src/nlu/extractor.py",
                "evidence/m2/step1_preprocess.log",
            ],
        )
        == []
    )
    # Non-D5 docs and other members' code/evidence remain strictly blocked
    blocked_violations = atr.check_ownership_violations(
        "M2",
        ["docs/requirements.md", "src/domain/rules_engine.py", "evidence/m1/step1.log"],
    )
    assert len(blocked_violations) == 3


def test_agent_team_member_inference() -> None:
    assert atr.infer_member(member_arg="m1") == "M1"
    assert atr.infer_member(pr_title="[M2] Implement NLU extractor") == "M2"
    assert atr.infer_member(branch_name="feat/m3-domain") == "M3"
    assert atr.infer_member(pr_title="chore: update docs", branch_name="chore/docs") is None


def test_agent_team_worker_blocks_unsafe_paths_and_verifier_forces_fail(tmp_path: Path) -> None:
    (tmp_path / "src" / "nlu").mkdir(parents=True)
    plan = atr.ExecutionPlan(
        member="M2",
        target_files=["src/nlu/helper.py"],
        implementation_steps=["Add helper"],
        edge_cases_to_cover=["Empty string"],
    )
    patch_payload = atr.CodePatch(
        files=[
            atr.FilePatch(path="src/nlu/helper.py", content="VALUE = 42\n"),
            atr.FilePatch(path="../escape.py", content="BAD\n"),
            atr.FilePatch(path="src/domain/rules_engine.py", content="BAD\n"),
        ],
        summary="Worker patch with unsafe paths",
    )
    pass_report = atr.VerificationReport(
        verdict="PASS",
        ownership_violations=[],
        rubric_issues=[],
        test_summary="all passed",
        actionable_fixes=[],
    )

    def fake_generate(model: str, contents: str, config: object) -> SimpleNamespace:
        schema = getattr(config, "response_schema", None)
        if schema is atr.CodePatch:
            return SimpleNamespace(parsed=patch_payload)
        return SimpleNamespace(parsed=pass_report)

    stub_client = SimpleNamespace(models=SimpleNamespace(generate_content=fake_generate))

    with patch.object(atr, "REPO_ROOT", tmp_path):
        blocked = atr.run_worker(stub_client, "M2", plan)
        assert blocked == ["../escape.py", "src/domain/rules_engine.py"]
        assert (tmp_path / "src" / "nlu" / "helper.py").read_text(encoding="utf-8") == "VALUE = 42\n"
        assert not (tmp_path / "src" / "domain" / "rules_engine.py").exists()

        # Deterministic ownership violation must override LLM PASS to FAIL
        with patch.object(
            atr.subprocess,
            "run",
            return_value=SimpleNamespace(returncode=0, stdout="ok", stderr=""),
        ):
            rep_own = atr.run_verifier(
                stub_client, "M2", "diff", ["src/domain/rules_engine.py"], plan=plan
            )
        assert rep_own.verdict == "FAIL"
        assert len(rep_own.ownership_violations) == 1

        # Deterministic pytest failure must override LLM PASS to FAIL
        with patch.object(
            atr.subprocess,
            "run",
            return_value=SimpleNamespace(returncode=1, stdout="1 failed", stderr=""),
        ):
            rep_test = atr.run_verifier(stub_client, "M2", "diff", ["src/nlu/helper.py"], plan=plan)
        assert rep_test.verdict == "FAIL"


def test_agent_team_ci_verify_writes_summary_and_fails_on_unknown_member(tmp_path: Path) -> None:
    summary_file = tmp_path / "verifier_summary.md"
    pass_rep = atr.VerificationReport(
        verdict="PASS",
        ownership_violations=[],
        rubric_issues=[],
        test_summary="34 passed",
        actionable_fixes=[],
    )
    stub_client = SimpleNamespace(
        models=SimpleNamespace(generate_content=lambda model, contents, config: SimpleNamespace(parsed=pass_rep))
    )

    with (
        patch.dict(os.environ, {"GEMINI_API_KEY": "AIzaSyTeamKeyTest1234"}, clear=True),
        patch.object(atr, "load_dotenv"),
        patch.object(atr.genai, "Client", return_value=stub_client),
        patch.object(atr, "get_git_diff_and_files", return_value=(["src/nlu/extractor.py"], "+ok")),
        patch.object(
            atr.subprocess,
            "run",
            return_value=SimpleNamespace(returncode=0, stdout="ok", stderr=""),
        ),
    ):
        rc = atr.main(
            [
                "--mode",
                "ci-verify",
                "--pr-title",
                "[M2] NLU update",
                "--summary-file",
                str(summary_file),
            ]
        )
        assert rc == 0
        assert summary_file.is_file()
        assert "`PASS`" in summary_file.read_text(encoding="utf-8")

        with patch.object(atr, "get_current_branch", return_value="chore/misc"):
            assert atr.main(["--mode", "ci-verify", "--pr-title", "misc update"]) == 1
