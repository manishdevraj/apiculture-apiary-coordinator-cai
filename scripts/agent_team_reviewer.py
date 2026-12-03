#!/usr/bin/env python3
"""Google AI Studio Planner-Worker-Verifier agent team reviewer for Group 58 (ApiGuard).

Implements a structured 3-agent loop using the official `google-genai` SDK and Pydantic v2:
- Planner (`PLANNER_MODEL`): produces an `ExecutionPlan` scoped to a member's allowlist.
- Worker (`WORKER_MODEL`): produces a `CodePatch` and writes only allowlisted, traversal-safe paths.
- Verifier (`VERIFIER_MODEL`): enforces deterministic ownership allowlists + `pytest -v`
  (`LLM_MODE=mock`) and outputs a `VerificationReport`.

CLI Modes:
- `--mode build --member {M1,M2,M3,M4} --task "..." --max-retries 2`
- `--mode ci-verify --base-ref origin/main --pr-title "" --member "" --summary-file ""`
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Literal, TypeVar

from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

REPO_ROOT = Path(__file__).resolve().parents[1]

DEFAULT_PLANNER_MODEL = "gemini-3.8-flash"
DEFAULT_WORKER_MODEL = "gemini-4-hydrogen"
DEFAULT_VERIFIER_MODEL = "gemini-3.8-flash"

MAX_DIFF_CHARS = 20_000
MAX_PYTEST_OUTPUT_CHARS = 8_000

MEMBER_OWNERSHIP: dict[str, list[str]] = {
    "M1": ["src/dialogue/", "tests/test_dialogue.py", "evidence/m1/"],
    "M2": ["src/nlu/", "tests/test_nlu.py", "evidence/m2/"],
    "M3": ["src/domain/", "data/", "tests/test_domain.py", "evidence/m3/"],
    "M4": ["src/api/", "tests/test_scenarios.py", "requirements.txt", ".env.example", "evidence/m4/"],
}

# Shared Deliverable D5 academic-integrity & reporting paths editable by any member in PRs.
SHARED_D5_DOCS_ALLOWLIST: tuple[str, ...] = (
    "CONTRIBUTIONS.md",
    "docs/AI_USAGE_LOG.md",
    "report/",
)

SHARED_RULES = """Group 58 (ApiGuard: Apiculture Apiary Inspection & Colony-Intervention Coordinator) Non-Negotiable Rules:
1. Every backend/domain operation must return a structured `ToolResult` with status strictly in `{"SUCCESS", "SIMULATED", "FAILED", "PENDING_APPROVAL"}`.
2. Never report `SUCCESS` when an action is blocked or only simulated.
3. Treatment cooldown intervals and honey-super compatibility checks must run in deterministic Python code, never LLM prompts.
4. Zero hardcoded API keys, tokens, or real PII.
5. Only create or modify code/test/evidence files inside the assigned member's `MEMBER_OWNERSHIP` allowlist (shared D5 documentation paths in `SHARED_D5_DOCS_ALLOWLIST` — `CONTRIBUTIONS.md`, `docs/AI_USAGE_LOG.md`, `report/` — are permitted for all members during PR verification)."""

_TRANSIENT_ERROR_RE = re.compile(
    r"\b(?:503|429|UNAVAILABLE|RESOURCE_EXHAUSTED)\b|high demand|overloaded",
    flags=re.IGNORECASE,
)
_MEMBER_TITLE_RE = re.compile(r"\[\s*(M[1-4])\s*\]|\b(M[1-4])\b|\bmember\s*([1-4])\b", flags=re.IGNORECASE)
_MEMBER_BRANCH_RE = re.compile(r"(?:^|/)(?:feat/)?(m[1-4])(?:[-_/]|$)|\b(m[1-4])\b", flags=re.IGNORECASE)

SchemaT = TypeVar("SchemaT", bound=BaseModel)


# ---------------------------------------------------------------------------
# Pydantic Structured Output Schemas
# ---------------------------------------------------------------------------


class ExecutionPlan(BaseModel):
    """Structured implementation plan returned by the Planner agent."""

    member: str
    target_files: list[str] = Field(default_factory=list)
    implementation_steps: list[str] = Field(default_factory=list)
    edge_cases_to_cover: list[str] = Field(default_factory=list)


class FilePatch(BaseModel):
    """Single file content update emitted by the Worker agent."""

    path: str
    content: str


class CodePatch(BaseModel):
    """Collection of file updates returned by the Worker agent."""

    files: list[FilePatch] = Field(default_factory=list)
    summary: str


class VerificationReport(BaseModel):
    """Structured audit report returned by the Verifier agent."""

    verdict: Literal["PASS", "FAIL"]
    ownership_violations: list[str] = Field(default_factory=list)
    rubric_issues: list[str] = Field(default_factory=list)
    test_summary: str
    actionable_fixes: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Configuration, Path Safety, and Git Helpers
# ---------------------------------------------------------------------------


def load_api_key() -> str:
    """Load `.env` and validate `GEMINI_API_KEY`, exiting with code 1 if unset/placeholder."""
    load_dotenv(dotenv_path=REPO_ROOT / ".env", override=False)
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or api_key.lower().startswith("your_"):
        print(
            "[ERROR] GEMINI_API_KEY is missing or still set to a placeholder ('your_...').\n"
            "Set a valid Google AI Studio key in `.env` (Section 1: DEV / QA AGENT REVIEWER) "
            "or via GitHub Actions secret `GEMINI_API_KEY_FOR_CONV_AI_REVIEW`.",
            file=sys.stderr,
        )
        sys.exit(1)
    return api_key


def get_model_names() -> tuple[str, str, str, str]:
    """Read Planner, Worker, Verifier, and optional fallback model IDs from environment."""
    planner = os.getenv("PLANNER_MODEL", DEFAULT_PLANNER_MODEL).strip() or DEFAULT_PLANNER_MODEL
    worker = os.getenv("WORKER_MODEL", DEFAULT_WORKER_MODEL).strip() or DEFAULT_WORKER_MODEL
    verifier = os.getenv("VERIFIER_MODEL", DEFAULT_VERIFIER_MODEL).strip() or DEFAULT_VERIFIER_MODEL
    fallback = os.getenv("VERIFIER_FALLBACK_MODEL", "").strip()
    return planner, worker, verifier, fallback


def mask_api_key(api_key: str) -> str:
    """Return a masked key preview (`AIza...XXXX`) safe for logs."""
    cleaned = api_key.strip()
    if len(cleaned) < 8:
        return "***"
    return f"{cleaned[:4]}...{cleaned[-4:]}"


def normalize_rel_path(raw_path: str) -> str:
    """Normalize a relative path to POSIX separators without leading `./`."""
    cleaned = raw_path.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned


def is_path_safe_and_allowed(
    member: str,
    raw_path: str,
    *,
    repo_root: Path = REPO_ROOT,
    include_shared_d5_docs: bool = False,
) -> bool:
    """Return True iff `raw_path` has no traversal, stays inside repo, and matches allowlist."""
    if member not in MEMBER_OWNERSHIP:
        return False

    normalized = normalize_rel_path(raw_path)
    if not normalized or normalized.startswith("/"):
        return False
    if re.match(r"^[A-Za-z]:", normalized):
        return False

    rel = Path(normalized)
    if ".." in rel.parts:
        return False

    resolved_root = repo_root.resolve()
    resolved_target = (resolved_root / rel).resolve()
    try:
        resolved_target.relative_to(resolved_root)
    except ValueError:
        return False

    allowed_entries = list(MEMBER_OWNERSHIP[member])
    if include_shared_d5_docs:
        allowed_entries.extend(SHARED_D5_DOCS_ALLOWLIST)

    for allowed in allowed_entries:
        if allowed.endswith("/"):
            if normalized.startswith(allowed) and len(normalized) > len(allowed):
                return True
        elif normalized == allowed:
            return True
    return False


def check_ownership_violations(member: str, changed_files: list[str]) -> list[str]:
    """Deterministically check changed paths against `MEMBER_OWNERSHIP[member]` + `SHARED_D5_DOCS_ALLOWLIST`."""
    violations: list[str] = []
    allowed_desc = ", ".join([*MEMBER_OWNERSHIP.get(member, []), *SHARED_D5_DOCS_ALLOWLIST])
    for file_path in changed_files:
        if not is_path_safe_and_allowed(member, file_path, include_shared_d5_docs=True):
            violations.append(
                f"Unauthorized path `{file_path}` for {member} (allowed: {allowed_desc})."
            )
    return violations


def list_existing_member_files(member: str, *, repo_root: Path = REPO_ROOT) -> list[str]:
    """List existing files inside `MEMBER_OWNERSHIP[member]` relative to `repo_root`."""
    discovered: list[str] = []
    for entry in MEMBER_OWNERSHIP.get(member, []):
        target = repo_root / entry
        if entry.endswith("/"):
            if target.is_dir():
                for child in sorted(target.rglob("*")):
                    if child.is_file() and "__pycache__" not in child.parts:
                        discovered.append(child.relative_to(repo_root).as_posix())
        elif target.is_file():
            discovered.append(target.relative_to(repo_root).as_posix())
    return discovered


def _run_git(args: list[str], *, cwd: Path = REPO_ROOT) -> tuple[int, str]:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=False,
        capture_output=True,
        text=True,
    )
    return proc.returncode, proc.stdout


def get_current_branch(*, repo_root: Path = REPO_ROOT) -> str:
    """Resolve active branch from `GITHUB_HEAD_REF` or local `git rev-parse`."""
    env_branch = os.getenv("GITHUB_HEAD_REF", "").strip()
    if env_branch:
        return env_branch
    rc, out = _run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_root)
    return out.strip() if rc == 0 else ""


def infer_member(
    member_arg: str = "",
    pr_title: str = "",
    branch_name: str = "",
) -> str | None:
    """Infer member ID (`M1`-`M4`) from `--member`, `--pr-title`, or branch name."""
    if member_arg.strip():
        candidate = member_arg.strip().upper()
        if candidate in MEMBER_OWNERSHIP:
            return candidate
        return None

    if pr_title.strip():
        title_match = _MEMBER_TITLE_RE.search(pr_title)
        if title_match:
            g1, g2, g3 = title_match.groups()
            if g1:
                return g1.upper()
            if g2:
                return g2.upper()
            if g3:
                return f"M{g3}"

    if branch_name.strip():
        branch_match = _MEMBER_BRANCH_RE.search(branch_name)
        if branch_match:
            matched = next((g for g in branch_match.groups() if g), "")
            if matched:
                return matched.upper()

    return None


def get_git_diff_and_files(
    base_ref: str,
    *,
    repo_root: Path = REPO_ROOT,
    include_untracked: bool = False,
) -> tuple[list[str], str]:
    """Compute changed files and unified diff against `base_ref...HEAD` (fallback `HEAD`)."""
    rc_names, out_names = _run_git(["diff", "--name-only", f"{base_ref}...HEAD"], cwd=repo_root)
    rc_diff, out_diff = _run_git(["diff", "--unified=3", f"{base_ref}...HEAD"], cwd=repo_root)

    if rc_names != 0 or rc_diff != 0:
        _, out_names = _run_git(["diff", "--name-only", "HEAD"], cwd=repo_root)
        _, out_diff = _run_git(["diff", "--unified=3", "HEAD"], cwd=repo_root)

    changed = [line.strip() for line in out_names.splitlines() if line.strip()]
    diff_chunks = [out_diff] if out_diff.strip() else []

    if include_untracked:
        rc_untracked, out_untracked = _run_git(
            ["ls-files", "--others", "--exclude-standard"],
            cwd=repo_root,
        )
        if rc_untracked == 0:
            for rel_str in out_untracked.splitlines():
                rel_clean = rel_str.strip()
                if not rel_clean:
                    continue
                if rel_clean not in changed:
                    changed.append(rel_clean)
                full_path = repo_root / rel_clean
                if full_path.is_file():
                    content = full_path.read_text(encoding="utf-8", errors="replace")
                    added_lines = "\n".join(f"+{line}" for line in content.splitlines())
                    diff_chunks.append(
                        f"diff --git a/{rel_clean} b/{rel_clean}\n"
                        f"new file\n--- /dev/null\n+++ b/{rel_clean}\n{added_lines}\n"
                    )

    return changed, "\n".join(diff_chunks)


def _generate_structured(
    client: genai.Client,
    model: str,
    prompt: str,
    *,
    temperature: float,
    response_schema: type[SchemaT],
    fallback_model: str = "",
) -> SchemaT:
    """Invoke Gemini with Pydantic structured output, with optional fallback on 503/429."""
    config = types.GenerateContentConfig(
        temperature=temperature,
        response_mime_type="application/json",
        response_schema=response_schema,
    )
    try:
        response = client.models.generate_content(
            model=model,
            contents=prompt,
            config=config,
        )
    except Exception as exc:
        if (
            fallback_model
            and fallback_model != model
            and _TRANSIENT_ERROR_RE.search(str(exc))
        ):
            print(
                f"[WARN] Model `{model}` hit transient capacity error; "
                f"retrying with `{fallback_model}`.",
                file=sys.stderr,
            )
            response = client.models.generate_content(
                model=fallback_model,
                contents=prompt,
                config=config,
            )
        else:
            raise

    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, response_schema):
        return parsed

    raw_text = (getattr(response, "text", None) or "").strip()
    if not raw_text:
        raise RuntimeError(f"Model `{model}` returned empty structured response.")
    return response_schema.model_validate_json(raw_text)


# ---------------------------------------------------------------------------
# Three Agent Functions: Planner, Worker, Verifier
# ---------------------------------------------------------------------------


def run_planner(client: genai.Client, member: str, task: str) -> ExecutionPlan:
    """Generate a scoped `ExecutionPlan` for `member` using `PLANNER_MODEL`."""
    if member not in MEMBER_OWNERSHIP:
        raise ValueError(f"Unknown member '{member}'. Expected one of {list(MEMBER_OWNERSHIP)}.")

    planner_model, _, _, fallback_model = get_model_names()
    rules_path = REPO_ROOT / ".antigravity" / "rules.md"
    rules_md = rules_path.read_text(encoding="utf-8").strip() if rules_path.is_file() else "(not present)"
    existing_files = list_existing_member_files(member)
    allowlist = MEMBER_OWNERSHIP[member]

    prompt = (
        f"You are the PLANNER agent for Group 58 ApiGuard, scoped strictly to member {member}.\n\n"
        f"Shared Rules:\n{SHARED_RULES}\n\n"
        f"Repository `.antigravity/rules.md`:\n{rules_md}\n\n"
        f"Member {member} Ownership Allowlist: {allowlist}\n"
        f"Existing Files in Allowlist: {existing_files or ['(none yet)']}\n\n"
        f"Task:\n{task}\n\n"
        "Return a structured ExecutionPlan JSON strictly targeting files within "
        f"{allowlist}, with clear implementation_steps and edge_cases_to_cover."
    )

    plan = _generate_structured(
        client,
        planner_model,
        prompt,
        temperature=0.1,
        response_schema=ExecutionPlan,
        fallback_model=fallback_model,
    )
    # Enforce canonical member tag and filter out any non-allowlisted planned files.
    safe_targets = [
        normalize_rel_path(path)
        for path in plan.target_files
        if is_path_safe_and_allowed(member, path)
    ]
    return ExecutionPlan(
        member=member,
        target_files=safe_targets,
        implementation_steps=plan.implementation_steps,
        edge_cases_to_cover=plan.edge_cases_to_cover,
    )


def run_worker(
    client: genai.Client,
    member: str,
    plan: ExecutionPlan,
    verifier_feedback: str = "",
) -> list[str]:
    """Generate a `CodePatch` via `WORKER_MODEL`, write safe allowlisted files, return blocked paths."""
    if member not in MEMBER_OWNERSHIP:
        raise ValueError(f"Unknown member '{member}'. Expected one of {list(MEMBER_OWNERSHIP)}.")

    _, worker_model, _, fallback_model = get_model_names()

    file_snapshots: list[str] = []
    for raw_target in plan.target_files:
        if not is_path_safe_and_allowed(member, raw_target):
            continue
        norm = normalize_rel_path(raw_target)
        abs_path = REPO_ROOT / norm
        if abs_path.is_file():
            content = abs_path.read_text(encoding="utf-8", errors="replace")
            file_snapshots.append(f"--- EXISTING FILE: {norm} ---\n{content}")
        else:
            file_snapshots.append(f"--- NEW FILE (does not exist yet): {norm} ---")

    feedback_section = (
        f"\nPrevious Verifier Feedback to Address:\n{verifier_feedback}\n"
        if verifier_feedback.strip()
        else ""
    )

    prompt = (
        f"You are the WORKER coding agent for Group 58 ApiGuard, assigned to member {member}.\n\n"
        f"Shared Rules:\n{SHARED_RULES}\n\n"
        f"Member {member} Ownership Allowlist: {MEMBER_OWNERSHIP[member]}\n"
        f"Execution Plan:\n{plan.model_dump_json(indent=2)}\n\n"
        f"Current File Contents:\n{chr(10).join(file_snapshots) or '(no existing target files)'}\n"
        f"{feedback_section}\n"
        "Return a structured CodePatch JSON with complete file contents for every modified or "
        "created file. Never emit paths outside the member's allowlist or containing `..`."
    )

    patch = _generate_structured(
        client,
        worker_model,
        prompt,
        temperature=0.2,
        response_schema=CodePatch,
        fallback_model=fallback_model,
    )

    blocked_paths: list[str] = []
    for file_patch in patch.files:
        if not is_path_safe_and_allowed(member, file_patch.path):
            blocked_paths.append(file_patch.path)
            continue
        norm = normalize_rel_path(file_patch.path)
        target_path = REPO_ROOT / norm
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(file_patch.content, encoding="utf-8")

    return blocked_paths


def run_verifier(
    client: genai.Client,
    member: str,
    diff_text: str,
    changed_files: list[str],
    plan: ExecutionPlan | None = None,
) -> VerificationReport:
    """Run deterministic ownership + pytest checks and audit via `VERIFIER_MODEL`."""
    if member not in MEMBER_OWNERSHIP:
        raise ValueError(f"Unknown member '{member}'. Expected one of {list(MEMBER_OWNERSHIP)}.")

    _, _, verifier_model, fallback_model = get_model_names()

    # 1. Deterministic ownership allowlist check.
    deterministic_violations = check_ownership_violations(member, changed_files)

    # 2. Deterministic pytest execution under LLM_MODE=mock.
    pytest_env = {**os.environ, "LLM_MODE": "mock"}
    pytest_proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-v"],
        cwd=REPO_ROOT,
        env=pytest_env,
        check=False,
        capture_output=True,
        text=True,
    )
    combined_pytest = (pytest_proc.stdout + "\n" + pytest_proc.stderr).strip()
    if len(combined_pytest) > MAX_PYTEST_OUTPUT_CHARS:
        combined_pytest = combined_pytest[-MAX_PYTEST_OUTPUT_CHARS:]

    # 3. Safe diff truncation to 20,000 characters.
    safe_diff = diff_text
    if len(safe_diff) > MAX_DIFF_CHARS:
        safe_diff = (
            safe_diff[:MAX_DIFF_CHARS]
            + f"\n... [diff truncated at {MAX_DIFF_CHARS} chars; total {len(diff_text)} chars] ..."
        )

    plan_section = (
        f"Execution Plan:\n{plan.model_dump_json(indent=2)}\n\n"
        if plan is not None
        else ""
    )

    prompt = (
        f"You are the VERIFIER agent auditing changes for Group 58 ApiGuard (member {member}).\n\n"
        f"Shared Rules:\n{SHARED_RULES}\n\n"
        f"Member {member} Ownership Allowlist: {MEMBER_OWNERSHIP[member]}\n"
        f"Shared D5 Docs Allowlist (permitted for all members): {list(SHARED_D5_DOCS_ALLOWLIST)}\n"
        f"Changed Files: {changed_files}\n"
        f"Deterministic Ownership Violations: {deterministic_violations}\n"
        f"Pytest Exit Code (LLM_MODE=mock): {pytest_proc.returncode}\n"
        f"Pytest Output:\n```\n{combined_pytest}\n```\n\n"
        f"{plan_section}"
        f"Git Diff:\n```diff\n{safe_diff}\n```\n\n"
        "Audit the diff strictly against Shared Rules, ownership boundaries, and test results. "
        "Return a structured VerificationReport JSON with verdict 'PASS' or 'FAIL'."
    )

    report = _generate_structured(
        client,
        verifier_model,
        prompt,
        temperature=0.0,
        response_schema=VerificationReport,
        fallback_model=fallback_model,
    )

    # Merge deterministic ownership violations without duplicates.
    merged_violations = list(deterministic_violations)
    for item in report.ownership_violations:
        if item not in merged_violations:
            merged_violations.append(item)
    report.ownership_violations = merged_violations

    # Hard deterministic override: ownership violations or pytest failure MUST force FAIL.
    if deterministic_violations or pytest_proc.returncode != 0:
        report.verdict = "FAIL"
        if pytest_proc.returncode != 0 and not any(
            "pytest" in fix.lower() or "test" in fix.lower() for fix in report.actionable_fixes
        ):
            report.actionable_fixes.append(
                f"Fix failing test suite (`pytest -v` exited with code {pytest_proc.returncode})."
            )
        if deterministic_violations and not any(
            "allowlist" in fix.lower() or "ownership" in fix.lower() or "revert" in fix.lower()
            for fix in report.actionable_fixes
        ):
            report.actionable_fixes.append(
                f"Revert files outside {member} ownership allowlist: {MEMBER_OWNERSHIP[member]}."
            )

    return report


# ---------------------------------------------------------------------------
# Markdown Formatting & CLI Entrypoint
# ---------------------------------------------------------------------------


def format_verification_markdown(
    *,
    member: str,
    mode: str,
    pr_title: str,
    changed_files: list[str],
    report: VerificationReport,
) -> str:
    """Render a clean Markdown verification summary table and findings report."""
    lines = [
        f"## Group 58 ApiGuard Verifier Report — `{report.verdict}`",
        "",
        "| Field | Value |",
        "| :--- | :--- |",
        f"| **Mode** | `{mode}` |",
        f"| **Member** | `{member}` (`{', '.join(MEMBER_OWNERSHIP[member])}`) |",
        f"| **PR Title** | {pr_title or 'N/A'} |",
        f"| **Verdict** | **`{report.verdict}`** |",
        f"| **Changed Files ({len(changed_files)})** | "
        + (", ".join(f"`{f}`" for f in changed_files) if changed_files else "None")
        + " |",
        f"| **Test Summary** | {report.test_summary} |",
        "",
    ]

    lines.append("### Ownership Violations")
    if report.ownership_violations:
        lines.extend(f"- {v}" for v in report.ownership_violations)
    else:
        lines.append("- None")

    lines.append("\n### Rubric Issues")
    if report.rubric_issues:
        lines.extend(f"- {issue}" for issue in report.rubric_issues)
    else:
        lines.append("- None")

    lines.append("\n### Actionable Fixes")
    if report.actionable_fixes:
        lines.extend(f"- {fix}" for fix in report.actionable_fixes)
    else:
        lines.append("- None")

    return "\n".join(lines) + "\n"


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="ApiGuard Group 58 Planner-Worker-Verifier Agent Team Reviewer",
    )
    parser.add_argument(
        "--mode",
        choices=("build", "ci-verify"),
        required=True,
        help="Execution mode: `build` (Planner->Worker->Verifier loop) or `ci-verify`.",
    )
    parser.add_argument(
        "--member",
        default="",
        help="Member ID (`M1`, `M2`, `M3`, or `M4`). Required for `--mode build`; auto-inferred in `ci-verify`.",
    )
    parser.add_argument(
        "--task",
        default="",
        help="Task description for `--mode build`.",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=2,
        help="Maximum Worker->Verifier retry attempts after the initial build pass (default: 2).",
    )
    parser.add_argument(
        "--base-ref",
        default="origin/main",
        help="Base git ref for `--mode ci-verify` diff computation (default: origin/main).",
    )
    parser.add_argument(
        "--pr-title",
        default="",
        help="Pull request title used for member inference and audit context in `--mode ci-verify`.",
    )
    parser.add_argument(
        "--summary-file",
        default="",
        help="Optional output path to write the Markdown verification report (for GitHub Actions PR comments).",
    )
    return parser


def _run_build_mode(args: argparse.Namespace, client: genai.Client) -> int:
    member = infer_member(member_arg=args.member)
    if member is None:
        print(
            "[ERROR] `--mode build` requires `--member` to be one of M1, M2, M3, M4.",
            file=sys.stderr,
        )
        return 1
    if not args.task.strip():
        print("[ERROR] `--mode build` requires a non-empty `--task`.", file=sys.stderr)
        return 1
    if args.max_retries < 0:
        print("[ERROR] `--max-retries` must be >= 0.", file=sys.stderr)
        return 1

    print(f"[INFO] Running Planner for {member}...")
    plan = run_planner(client, member, args.task.strip())
    print(f"[INFO] Plan ready: target_files={plan.target_files}")

    feedback = ""
    total_attempts = args.max_retries + 1
    final_report: VerificationReport | None = None

    for attempt in range(1, total_attempts + 1):
        print(f"[INFO] Worker attempt {attempt}/{total_attempts} for {member}...")
        blocked_paths = run_worker(client, member, plan, verifier_feedback=feedback)

        changed_files, diff_text = get_git_diff_and_files("HEAD", include_untracked=True)
        for blocked in blocked_paths:
            if blocked not in changed_files:
                changed_files.append(blocked)

        print(f"[INFO] Verifier audit for attempt {attempt}/{total_attempts}...")
        report = run_verifier(client, member, diff_text, changed_files, plan=plan)
        if blocked_paths:
            for blocked in blocked_paths:
                msg = f"Worker attempted blocked write outside allowlist: `{blocked}`."
                if msg not in report.ownership_violations:
                    report.ownership_violations.append(msg)
            report.verdict = "FAIL"

        final_report = report
        markdown = format_verification_markdown(
            member=member,
            mode="build",
            pr_title=args.task.strip(),
            changed_files=changed_files,
            report=report,
        )
        print(markdown)

        if report.verdict == "PASS":
            return 0

        feedback_parts = [
            *report.ownership_violations,
            *report.rubric_issues,
            *report.actionable_fixes,
        ]
        feedback = "\n".join(f"- {item}" for item in feedback_parts) or "Previous attempt failed verification."

    return 0 if (final_report and final_report.verdict == "PASS") else 1


def _run_ci_verify_mode(args: argparse.Namespace, client: genai.Client) -> int:
    branch_name = get_current_branch()
    member = infer_member(
        member_arg=args.member,
        pr_title=args.pr_title,
        branch_name=branch_name,
    )
    if member is None:
        print(
            "[ERROR] Could not infer member ID (`M1`-`M4`) from `--member`, `--pr-title` "
            f"({args.pr_title!r}), or branch ({branch_name!r}).\n"
            "Pass `--member M1..M4`, include `[M1]`..`[M4]` in the PR title, or use a branch "
            "named `feat/m1-dialogue`, `feat/m2-nlu`, `feat/m3-domain`, or `feat/m4-api-eval`.",
            file=sys.stderr,
        )
        return 1

    changed_files, diff_text = get_git_diff_and_files(args.base_ref, include_untracked=False)
    report = run_verifier(client, member, diff_text, changed_files, plan=None)

    markdown = format_verification_markdown(
        member=member,
        mode="ci-verify",
        pr_title=args.pr_title,
        changed_files=changed_files,
        report=report,
    )
    print(markdown)

    if args.summary_file.strip():
        summary_path = Path(args.summary_file.strip())
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        summary_path.write_text(markdown, encoding="utf-8")

    return 0 if report.verdict == "PASS" else 1


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    api_key = load_api_key()
    planner_m, worker_m, verifier_m, fallback_m = get_model_names()
    print(
        f"[INFO] ApiGuard Agent Team Reviewer | mode={args.mode} | key={mask_api_key(api_key)} | "
        f"planner={planner_m}, worker={worker_m}, verifier={verifier_m}"
        + (f", fallback={fallback_m}" if fallback_m else ""),
        file=sys.stderr,
    )

    client = genai.Client(api_key=api_key)
    if args.mode == "build":
        return _run_build_mode(args, client)
    return _run_ci_verify_mode(args, client)


if __name__ == "__main__":
    sys.exit(main())
