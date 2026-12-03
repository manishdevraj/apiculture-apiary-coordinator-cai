#!/usr/bin/env python3
"""Google AI Studio Planner-Worker-Verifier PR reviewer for Group 58 (ApiGuard).

Supports two modes:
- `full`: 3-stage Planner (`PLANNER_MODEL`) -> Worker (`WORKER_MODEL`) -> Verifier (`VERIFIER_MODEL`).
- `ci-verify`: Fast CI audit combining deterministic security/boundary checks with `VERIFIER_MODEL`.

Never prints raw API keys and never relies solely on the LLM for secret/boundary checks.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google import genai

DEFAULT_PLANNER_MODEL = "gemini-3.8-flash"
DEFAULT_WORKER_MODEL = "gemini-4-hydrogen"
DEFAULT_VERIFIER_MODEL = "gemini-3.8-flash"
MAX_DIFF_CHARS = 50_000
COMMENT_MARKER = "<!-- apiguard-pr-verifier -->"

# Member branch -> allowed path prefixes (plus shared test file pattern).
BRANCH_ALLOWED_PREFIXES: dict[str, tuple[str, ...]] = {
    "feat/m1-dialogue": ("src/dialogue/", "tests/", "evidence/m1/"),
    "feat/m2-nlu": ("src/nlu/", "src/nlu_llm/", "tests/", "evidence/m2/"),
    "feat/m3-domain": ("src/domain/", "data/", "tests/", "evidence/m3/"),
    "feat/m4-api-eval": ("src/app/", "src/api/", "tests/", "evidence/m4/"),
}

# Patterns for accidentally committed credentials in added diff lines.
_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("GOOGLE_API_KEY", re.compile(r"AIza[0-9A-Za-z\-_]{20,}")),
    ("OPENAI_API_KEY", re.compile(r"\bsk-[0-9A-Za-z]{20,}\b")),
    ("GITHUB_TOKEN", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[0-9A-Za-z]{20,}\b")),
)

_VERDICT_RE = re.compile(r"\bVERDICT\s*:\s*(PASS|WARN|BLOCK)\b", flags=re.IGNORECASE)


@dataclass
class DeterministicAudit:
    """Results from deterministic Python pre-checks run prior to LLM verification."""

    changed_files: list[str] = field(default_factory=list)
    secret_findings: list[str] = field(default_factory=list)
    boundary_findings: list[str] = field(default_factory=list)

    @property
    def has_hard_blocker(self) -> bool:
        return bool(self.secret_findings)


def mask_api_key(api_key: str) -> str:
    """Return a masked key preview (`AIza...XXXX`) safe for logs."""
    cleaned = api_key.strip()
    if len(cleaned) < 8:
        return "***"
    return f"{cleaned[:4]}...{cleaned[-4:]}"


def redact_secret(text: str, secret: str) -> str:
    """Ensure a secret value never appears in logs or PR comments."""
    if secret and secret in text:
        return text.replace(secret, mask_api_key(secret))
    return text


def run_git(args: list[str], cwd: Path) -> str:
    """Run a read-only git command and return stdout."""
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=False,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return ""
    return proc.stdout


def get_changed_files(base_ref: str, repo_root: Path) -> list[str]:
    """Return list of changed file paths between base_ref and HEAD."""
    out = run_git(["diff", "--name-only", f"{base_ref}...HEAD"], repo_root)
    if not out.strip():
        out = run_git(["diff", "--name-only", base_ref], repo_root)
    return [line.strip() for line in out.splitlines() if line.strip()]


def get_diff_text(base_ref: str, repo_root: Path, *, max_chars: int = MAX_DIFF_CHARS) -> str:
    """Return unified git diff between base_ref and HEAD, truncated to max_chars."""
    diff = run_git(["diff", "--unified=3", f"{base_ref}...HEAD"], repo_root)
    if not diff.strip():
        diff = run_git(["diff", "--unified=3", base_ref], repo_root)
    if len(diff) > max_chars:
        return (
            diff[:max_chars]
            + f"\n\n... [diff truncated at {max_chars} chars; total {len(diff)} chars] ..."
        )
    return diff


def get_current_branch(repo_root: Path) -> str:
    """Return the active PR head branch name (from CI env or local git)."""
    env_branch = os.getenv("GITHUB_HEAD_REF", "").strip()
    if env_branch:
        return env_branch
    return run_git(["rev-parse", "--abbrev-ref", "HEAD"], repo_root).strip()


def run_deterministic_checks(
    *,
    changed_files: list[str],
    diff_text: str,
    branch_name: str,
) -> DeterministicAudit:
    """Deterministically check for leaked secrets, tracked .env files, and module boundaries."""
    secret_findings: list[str] = []
    boundary_findings: list[str] = []

    # 1. Tracked secret env files check.
    for path in changed_files:
        name = Path(path).name
        if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
            secret_findings.append(f"Tracked secret env file detected: `{path}`")

    # 2. Scan added lines in diff (ignoring test files that intentionally use fake dummy strings).
    current_file = ""
    for line in diff_text.splitlines():
        if line.startswith("+++ b/"):
            current_file = line[6:].strip()
            continue
        if not line.startswith("+") or line.startswith("+++"):
            continue
        if current_file.startswith("tests/"):
            continue
        added_content = line[1:]
        for label, pattern in _SECRET_PATTERNS:
            if pattern.search(added_content):
                secret_findings.append(
                    f"Potential hardcoded {label} found in added line of `{current_file}`."
                )

    # 3. Module ownership boundary check for member branches.
    allowed_prefixes = BRANCH_ALLOWED_PREFIXES.get(branch_name)
    if allowed_prefixes is not None:
        for path in changed_files:
            if not any(path.startswith(prefix) for prefix in allowed_prefixes):
                boundary_findings.append(
                    f"Branch `{branch_name}` modified `{path}` outside owned scope "
                    f"({', '.join(allowed_prefixes)})."
                )

    return DeterministicAudit(
        changed_files=changed_files,
        secret_findings=secret_findings,
        boundary_findings=boundary_findings,
    )


def load_project_rules(repo_root: Path) -> str:
    """Load `.antigravity/rules.md` and `AGENTS.md` context for grounded PR auditing."""
    sections: list[str] = []
    for rel_path in (".antigravity/rules.md", "AGENTS.md"):
        full_path = repo_root / rel_path
        if full_path.is_file():
            sections.append(f"### {rel_path}\n{full_path.read_text(encoding='utf-8').strip()}")
    return "\n\n".join(sections)


_TRANSIENT_ERROR_RE = re.compile(
    r"\b(?:503|429|UNAVAILABLE|RESOURCE_EXHAUSTED)\b|high demand|overloaded",
    flags=re.IGNORECASE,
)


def _is_transient_capacity_error(exc: Exception) -> bool:
    """Return True if an exception indicates a temporary 503/429 model-capacity spike."""
    return bool(_TRANSIENT_ERROR_RE.search(str(exc)))


def _call_gemini(
    client: genai.Client,
    model: str,
    prompt: str,
    api_key: str,
    *,
    fallback_model: str = "",
) -> tuple[str, str]:
    """Call a Gemini model, optionally retrying once with fallback_model on 503/429 spikes."""
    try:
        response = client.models.generate_content(model=model, contents=prompt)
        text = (getattr(response, "text", None) or "").strip()
        if not text:
            raise RuntimeError(f"Model `{model}` returned an empty response.")
        return text, model
    except Exception as exc:
        safe_err = redact_secret(str(exc), api_key)
        if (
            fallback_model
            and fallback_model != model
            and _is_transient_capacity_error(exc)
        ):
            print(
                f"[WARN] Primary model `{model}` unavailable ({type(exc).__name__}: "
                f"{safe_err}); retrying with VERIFIER_FALLBACK_MODEL `{fallback_model}`."
            )
            try:
                fb_response = client.models.generate_content(
                    model=fallback_model,
                    contents=prompt,
                )
                fb_text = (getattr(fb_response, "text", None) or "").strip()
                if not fb_text:
                    raise RuntimeError(
                        f"Fallback model `{fallback_model}` returned an empty response."
                    )
                return fb_text, fallback_model
            except Exception as fb_exc:
                safe_fb_err = redact_secret(str(fb_exc), api_key)
                raise RuntimeError(
                    f"Gemini call failed for `{model}` and fallback `{fallback_model}`: "
                    f"{type(fb_exc).__name__}: {safe_fb_err}"
                ) from fb_exc
        raise RuntimeError(
            f"Gemini call failed for `{model}`: {type(exc).__name__}: {safe_err}"
        ) from exc


def run_planner_worker_verifier(
    *,
    client: genai.Client,
    api_key: str,
    mode: str,
    pr_title: str,
    branch_name: str,
    rules_text: str,
    diff_text: str,
    audit: DeterministicAudit,
    planner_model: str,
    worker_model: str,
    verifier_model: str,
    verifier_fallback_model: str = "",
) -> tuple[str, str, str]:
    """Execute either `ci-verify` or full `Planner -> Worker -> Verifier` review."""
    deterministic_summary = json.dumps(
        {
            "changed_files": audit.changed_files,
            "secret_findings": audit.secret_findings,
            "boundary_findings": audit.boundary_findings,
        },
        indent=2,
    )

    if mode == "full":
        planner_prompt = (
            "You are the PLANNER in Group 58 ApiGuard's Planner-Worker-Verifier PR review pipeline.\n"
            f"PR Title: {pr_title}\nBranch: {branch_name}\n\n"
            f"Project Rules:\n{rules_text}\n\n"
            f"Deterministic Pre-Check Summary:\n{deterministic_summary}\n\n"
            "Produce a concise 5-bullet review checklist tailored to the changed files."
        )
        plan_output, used_planner = _call_gemini(
            client,
            planner_model,
            planner_prompt,
            api_key,
            fallback_model=verifier_fallback_model,
        )

        worker_prompt = (
            "You are the WORKER code reviewer for Group 58 ApiGuard.\n"
            f"PR Title: {pr_title}\nBranch: {branch_name}\n\n"
            f"Planner Checklist:\n{plan_output}\n\n"
            f"Unified Diff:\n```diff\n{diff_text}\n```\n\n"
            "Inspect every changed file against the checklist. Report concrete bugs, "
            "rule violations, status-envelope risks, hardcoded secrets, or missing tests."
        )
        worker_output, used_worker = _call_gemini(
            client,
            worker_model,
            worker_prompt,
            api_key,
            fallback_model=verifier_fallback_model,
        )

        verifier_prompt = (
            "You are the VERIFIER auditing the Worker's PR findings for Group 58 ApiGuard.\n"
            f"PR Title: {pr_title}\nBranch: {branch_name}\n\n"
            f"Project Rules:\n{rules_text}\n\n"
            f"Deterministic Pre-Check Summary:\n{deterministic_summary}\n\n"
            f"Worker Findings:\n{worker_output}\n\n"
            f"Unified Diff:\n```diff\n{diff_text}\n```\n\n"
            "Eliminate false positives and produce a concise Markdown PR audit ending with "
            "an exact line: `VERDICT: PASS`, `VERDICT: WARN`, or `VERDICT: BLOCK`.\n"
            "Use `VERDICT: BLOCK` ONLY for real security/secret leaks, broken status envelopes, "
            "deterministic rule violations, or severe bugs."
        )
        final_report, used_verifier = _call_gemini(
            client,
            verifier_model,
            verifier_prompt,
            api_key,
            fallback_model=verifier_fallback_model,
        )
        models_used = (
            f"planner={used_planner}, worker={used_worker}, verifier={used_verifier}"
        )
    else:
        ci_prompt = (
            "You are the Automated PR VERIFIER for Group 58 (ApiGuard: Apiculture Apiary "
            "Inspection & Colony-Intervention Coordinator).\n"
            f"PR Title: {pr_title}\nBranch: {branch_name}\n\n"
            f"Project Rules:\n{rules_text}\n\n"
            f"Deterministic Pre-Check Summary:\n{deterministic_summary}\n\n"
            f"Unified Diff:\n```diff\n{diff_text}\n```\n\n"
            "Audit this PR for:\n"
            "1. Adherence to `.antigravity/rules.md` and `AGENTS.md` (explicit ToolResult statuses, "
            "deterministic apiculture rules, provider-agnostic env config, module ownership).\n"
            "2. Security/privacy hygiene (no hardcoded keys, tokens, or real PII).\n"
            "3. Code quality and test coverage.\n\n"
            "Return a concise Markdown report with sections: Summary, Findings, and an exact final line: "
            "`VERDICT: PASS`, `VERDICT: WARN`, or `VERDICT: BLOCK`."
        )
        final_report, used_verifier = _call_gemini(
            client,
            verifier_model,
            ci_prompt,
            api_key,
            fallback_model=verifier_fallback_model,
        )
        models_used = f"verifier={used_verifier}"

    verdict = extract_verdict(final_report)
    if audit.has_hard_blocker:
        verdict = "BLOCK"

    return verdict, redact_secret(final_report, api_key), models_used


def extract_verdict(report_text: str) -> str:
    """Extract normalized verdict (`PASS`, `WARN`, or `BLOCK`) from verifier output."""
    matches = _VERDICT_RE.findall(report_text)
    if not matches:
        return "WARN"
    return matches[-1].upper()


def format_pr_comment(
    *,
    mode: str,
    verdict: str,
    pr_title: str,
    branch_name: str,
    models_used: str,
    audit: DeterministicAudit,
    report_body: str,
) -> str:
    """Build a structured GitHub PR review comment."""
    lines = [
        COMMENT_MARKER,
        f"## Group 58 Automated PR Verifier — `VERDICT: {verdict}`",
        f"- **Mode:** `{mode}` | **Branch:** `{branch_name}` | **Models:** `{models_used}`",
        f"- **PR Title:** {pr_title or '(none)'}",
        f"- **Changed Files ({len(audit.changed_files)}):** "
        + (", ".join(f"`{f}`" for f in audit.changed_files[:15]) or "none"),
    ]
    if audit.secret_findings:
        lines.append("\n### Deterministic Security Blockers")
        lines.extend(f"- {item}" for item in audit.secret_findings)
    if audit.boundary_findings:
        lines.append("\n### Module Ownership Boundary Notes")
        lines.extend(f"- {item}" for item in audit.boundary_findings)

    lines.append("\n### AI Studio Verifier Report\n")
    lines.append(report_body.strip())
    return "\n".join(lines) + "\n"


def post_github_pr_comment(
    *,
    token: str,
    repository: str,
    pr_number: str,
    body: str,
) -> tuple[bool, str]:
    """Post or update the verifier comment on a GitHub pull request."""
    base_url = f"https://api.github.com/repos/{repository}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "ApiGuard-PR-Verifier",
        "Content-Type": "application/json",
    }

    existing_comment_id: int | None = None
    list_req = urllib.request.Request(
        f"{base_url}/issues/{pr_number}/comments?per_page=100",
        headers=headers,
        method="GET",
    )
    try:
        with urllib.request.urlopen(list_req, timeout=20) as resp:
            comments: list[dict[str, Any]] = json.loads(resp.read().decode("utf-8"))
        for comment in comments:
            if COMMENT_MARKER in (comment.get("body") or ""):
                existing_comment_id = int(comment["id"])
                break
    except (urllib.error.URLError, ValueError, KeyError):
        existing_comment_id = None

    payload = json.dumps({"body": body}).encode("utf-8")
    if existing_comment_id is not None:
        url = f"{base_url}/issues/comments/{existing_comment_id}"
        method = "PATCH"
    else:
        url = f"{base_url}/issues/{pr_number}/comments"
        method = "POST"

    write_req = urllib.request.Request(url, data=payload, headers=headers, method=method)
    try:
        with urllib.request.urlopen(write_req, timeout=20) as resp:
            result = json.loads(resp.read().decode("utf-8"))
            return True, str(result.get("html_url", url))
    except urllib.error.URLError as exc:
        return False, f"GitHub comment failed: {exc}"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Group 58 ApiGuard Google AI Studio Planner-Worker-Verifier PR Reviewer",
    )
    parser.add_argument(
        "--mode",
        choices=("full", "ci-verify"),
        default="full",
        help="Review pipeline mode: `full` (Planner->Worker->Verifier) or `ci-verify`.",
    )
    parser.add_argument(
        "--base-ref",
        default="origin/main",
        help="Git base ref to diff against (default: origin/main).",
    )
    parser.add_argument(
        "--pr-title",
        default="",
        help="Pull request title for review context.",
    )
    parser.add_argument(
        "--pr-number",
        default=os.getenv("PR_NUMBER", ""),
        help="Optional PR number for posting a review comment (or set PR_NUMBER env var).",
    )
    parser.add_argument(
        "--post-comment",
        action="store_true",
        help="Post/update review comment on GitHub PR when GITHUB_TOKEN & PR_NUMBER are set.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run deterministic checks without calling Google AI Studio API.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    repo_root = Path(__file__).resolve().parents[1]
    load_dotenv(dotenv_path=repo_root / ".env", override=False)

    args = parse_args(argv)
    branch_name = get_current_branch(repo_root)
    changed_files = get_changed_files(args.base_ref, repo_root)
    diff_text = get_diff_text(args.base_ref, repo_root)
    audit = run_deterministic_checks(
        changed_files=changed_files,
        diff_text=diff_text,
        branch_name=branch_name,
    )

    planner_model = os.getenv("PLANNER_MODEL", DEFAULT_PLANNER_MODEL).strip() or DEFAULT_PLANNER_MODEL
    worker_model = os.getenv("WORKER_MODEL", DEFAULT_WORKER_MODEL).strip() or DEFAULT_WORKER_MODEL
    verifier_model = os.getenv("VERIFIER_MODEL", DEFAULT_VERIFIER_MODEL).strip() or DEFAULT_VERIFIER_MODEL
    verifier_fallback_model = os.getenv("VERIFIER_FALLBACK_MODEL", "").strip()

    if args.mode == "full":
        configured_models = (
            f"planner={planner_model}, worker={worker_model}, verifier={verifier_model}"
        )
    else:
        configured_models = f"verifier={verifier_model}"
    if verifier_fallback_model:
        configured_models += f" (fallback={verifier_fallback_model})"

    if args.dry_run:
        verdict = "BLOCK" if audit.has_hard_blocker else "PASS"
        report_body = (
            f"Dry-run completed for {len(changed_files)} changed file(s).\n"
            f"VERDICT: {verdict}"
        )
        comment_md = format_pr_comment(
            mode=args.mode,
            verdict=verdict,
            pr_title=args.pr_title,
            branch_name=branch_name,
            models_used=f"{configured_models} [dry-run]",
            audit=audit,
            report_body=report_body,
        )
        print(comment_md)
        return 1 if verdict == "BLOCK" else 0

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or api_key.lower().startswith("your_"):
        print(
            "[FAIL] GEMINI_API_KEY is missing or a placeholder. "
            "Set GEMINI_API_KEY locally in .env or configure GitHub Actions secret "
            "GEMINI_API_KEY_FOR_CONV_AI_REVIEW."
        )
        return 1

    print(
        f"[INFO] Running PR verifier ({args.mode}) with key {mask_api_key(api_key)} "
        f"| {configured_models}"
    )

    rules_text = load_project_rules(repo_root)
    client = genai.Client(api_key=api_key)

    try:
        verdict, report_body, models_used = run_planner_worker_verifier(
            client=client,
            api_key=api_key,
            mode=args.mode,
            pr_title=args.pr_title,
            branch_name=branch_name,
            rules_text=rules_text,
            diff_text=diff_text,
            audit=audit,
            planner_model=planner_model,
            worker_model=worker_model,
            verifier_model=verifier_model,
            verifier_fallback_model=verifier_fallback_model,
        )
    except RuntimeError as exc:
        print(f"[FAIL] {exc}")
        return 1

    comment_md = format_pr_comment(
        mode=args.mode,
        verdict=verdict,
        pr_title=args.pr_title,
        branch_name=branch_name,
        models_used=models_used,
        audit=audit,
        report_body=report_body,
    )
    print(comment_md)

    github_token = os.getenv("GITHUB_TOKEN", "").strip()
    github_repo = os.getenv("GITHUB_REPOSITORY", "").strip()
    pr_number = (args.pr_number or os.getenv("PR_NUMBER", "")).strip()

    if args.post_comment and github_token and github_repo and pr_number:
        ok, detail = post_github_pr_comment(
            token=github_token,
            repository=github_repo,
            pr_number=pr_number,
            body=comment_md,
        )
        tag = "PASS" if ok else "WARN"
        print(f"[{tag}] PR Comment: {detail}")

    return 1 if verdict == "BLOCK" else 0


if __name__ == "__main__":
    sys.exit(main())
