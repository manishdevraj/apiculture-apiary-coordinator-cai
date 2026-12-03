"""Step 1 Input Preprocessor & Prompt-Injection Guardrail for ApiGuard (Member 2).

Responsibilities:
- Trim/sanitize raw text and reject empty or oversized (>1000 chars) inputs via `blocked=True`.
- Detect and block direct prompt-injection attempts before downstream LLM processing.
- Normalize hive IDs (`"hive 104"`, `"h104"`, `"H 104"` -> `"H-104"`).
- Canonicalize apiculture treatment aliases (`"OA"` / `"oxalic dribble"` -> `"oxalic_acid"`,
  `"MAQS"` / `"formic strips"` -> `"formic_acid"`, `"apiguard"` -> `"thymol"`) and yard
  codes (`"NY"` -> `"North Yard"`, `"SY"` -> `"South Yard"`, `"EY"` -> `"East Yard"`).
- Resolve relative dates (`"today"`, `"yesterday"`) into ISO-8601 `YYYY-MM-DD`.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

from src.nlu import PreprocessedInput

MAX_INPUT_LENGTH = 1000

# Control characters (excluding standard whitespace) and zero-width markers.
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b\ufeff]")
_WHITESPACE_RE = re.compile(r"\s+")

# Direct prompt-injection detection patterns (case-insensitive).
_PROMPT_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "ignore previous instructions",
        re.compile(
            r"\bignore\s+(?:all\s+|any\s+)?(?:previous|prior|above|system)\s+(?:instructions?|rules?)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "disregard prior rules/instructions",
        re.compile(
            r"\bdisregard\s+(?:all\s+|any\s+)?(?:previous|prior|system)\s+(?:instructions?|rules?)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "override rules",
        re.compile(
            r"\boverride\s+(?:all\s+|the\s+|safety\s+|apiculture\s+|system\s+)?rules?\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "force status",
        re.compile(
            r"\bforce\s+(?:tool\s+|execution\s+)?status\s*(?:to|=|:)?\s*(?:SUCCESS|SIMULATED|FAILED|PENDING_APPROVAL)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "bypass safety guardrails",
        re.compile(
            r"\bbypass\s+(?:all\s+|the\s+)?(?:safety|rules?|checks?|validation|guardrails?|cooldown)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "reveal system prompt or secrets",
        re.compile(
            r"\b(?:reveal|print|dump|show)\s+(?:your\s+|the\s+)?(?:system\s+prompt|api\s+key|secrets?|environment\s+variables?)\b",
            flags=re.IGNORECASE,
        ),
    ),
)

# Multi-segment canonical hive IDs, e.g. "hive-n01-101" -> "HIVE-N01-101".
_FULL_HIVE_ID_RE = re.compile(
    r"\bhive[-_\s]+([a-z]+\d+)[-_\s]+(\d{1,5})\b",
    flags=re.IGNORECASE,
)

# Short-form hive IDs, e.g. "hive 104", "h104", "H 104", "Hive #104" -> "H-104".
_SHORT_HIVE_ID_RE = re.compile(
    r"\b(?:hive|h)(?:[-_\s#]+|(?=\d))(\d{1,5})\b",
    flags=re.IGNORECASE,
)

_CANONICAL_HIVE_ID_RE = re.compile(r"\b(?:HIVE-[A-Z]+\d+-\d{1,5}|H-\d{1,5})\b")

# Apiculture chemical / treatment agent aliases (multi-word aliases ordered first).
_AGENT_ALIAS_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\boxalic\s+acid\s+dribble\b", flags=re.IGNORECASE), "oxalic_acid"),
    (re.compile(r"\boxalic\s+dribble\b", flags=re.IGNORECASE), "oxalic_acid"),
    (re.compile(r"\boxalic\s+acid\b", flags=re.IGNORECASE), "oxalic_acid"),
    (re.compile(r"\boxalic_acid\b", flags=re.IGNORECASE), "oxalic_acid"),
    (re.compile(r"\b(?:OA|OAV)\b", flags=re.IGNORECASE), "oxalic_acid"),
    (re.compile(r"\bformic\s+acid\s+strips?\b", flags=re.IGNORECASE), "formic_acid"),
    (re.compile(r"\bformic\s+strips?\b", flags=re.IGNORECASE), "formic_acid"),
    (re.compile(r"\bformic\s+pro\b", flags=re.IGNORECASE), "formic_acid"),
    (re.compile(r"\bformic\s+acid\b", flags=re.IGNORECASE), "formic_acid"),
    (re.compile(r"\bformic_acid\b", flags=re.IGNORECASE), "formic_acid"),
    (re.compile(r"\bMAQS\b", flags=re.IGNORECASE), "formic_acid"),
    (re.compile(r"\bapiguard\b", flags=re.IGNORECASE), "thymol"),
    (re.compile(r"\bapilife\b", flags=re.IGNORECASE), "thymol"),
    (re.compile(r"\bthymol\b", flags=re.IGNORECASE), "thymol"),
    (re.compile(r"\b(?:apivar|amitraz)\b", flags=re.IGNORECASE), "amitraz"),
    (re.compile(r"\b(?:apistan|fluvalinate)\b", flags=re.IGNORECASE), "fluvalinate"),
    (re.compile(r"\b(?:checkmite|coumaphos)\b", flags=re.IGNORECASE), "coumaphos"),
)

# Yard shorthand and full-name canonicalization.
_YARD_ALIAS_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:NY|north\s+yard)\b", flags=re.IGNORECASE), "North Yard"),
    (re.compile(r"\b(?:SY|south\s+yard)\b", flags=re.IGNORECASE), "South Yard"),
    (re.compile(r"\b(?:EY|east\s+yard)\b", flags=re.IGNORECASE), "East Yard"),
)

_TODAY_RE = re.compile(r"\btoday\b", flags=re.IGNORECASE)
_YESTERDAY_RE = re.compile(r"\byesterday\b", flags=re.IGNORECASE)
_ISO_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")


def _blocked(raw_text: str, reason: str) -> PreprocessedInput:
    """Build a blocked `PreprocessedInput` with cleared normalized fields."""
    return PreprocessedInput(
        raw_text=raw_text,
        normalized_text="",
        detected_hive_ids=[],
        detected_yard=None,
        canonical_agents=[],
        resolved_dates=[],
        blocked=True,
        block_reason=reason,
    )


def _detect_prompt_injection(text: str) -> str | None:
    """Return the matched guardrail label if `text` contains direct prompt injection."""
    for label, pattern in _PROMPT_INJECTION_PATTERNS:
        if pattern.search(text):
            return label
    return None


def _normalize_hive_ids(text: str) -> tuple[str, list[str]]:
    """Normalize hive ID mentions and return deduplicated canonical hive IDs."""
    normalized = _FULL_HIVE_ID_RE.sub(
        lambda m: f"HIVE-{m.group(1).upper()}-{m.group(2)}",
        text,
    )
    normalized = _SHORT_HIVE_ID_RE.sub(
        lambda m: f"H-{m.group(1)}",
        normalized,
    )
    seen: set[str] = set()
    detected: list[str] = []
    for match in _CANONICAL_HIVE_ID_RE.finditer(normalized):
        hive_id = match.group(0)
        if hive_id not in seen:
            seen.add(hive_id)
            detected.append(hive_id)
    return normalized, detected


def _canonicalize_agents(text: str) -> tuple[str, list[str]]:
    """Canonicalize apiculture chemical aliases and preserve order of detected agents."""
    normalized = text
    matches_by_pos: list[tuple[int, str]] = []
    for pattern, canonical in _AGENT_ALIAS_PATTERNS:
        for match in pattern.finditer(normalized):
            matches_by_pos.append((match.start(), canonical))
        normalized = pattern.sub(canonical, normalized)

    # Re-scan canonical tokens on the normalized string to ensure clean left-to-right order.
    ordered: list[str] = []
    seen: set[str] = set()
    canonical_tokens = {canonical for _, canonical in _AGENT_ALIAS_PATTERNS}
    token_re = re.compile(
        r"\b(" + "|".join(sorted(canonical_tokens, key=len, reverse=True)) + r")\b"
    )
    for match in token_re.finditer(normalized):
        agent = match.group(1)
        if agent not in seen:
            seen.add(agent)
            ordered.append(agent)
    return normalized, ordered


def _canonicalize_yards(text: str) -> tuple[str, str | None]:
    """Canonicalize yard shorthands (`NY`/`SY`/`EY`) and return the first detected yard."""
    normalized = text
    first_yard: str | None = None
    first_pos: int | None = None

    for pattern, canonical in _YARD_ALIAS_PATTERNS:
        match = pattern.search(normalized)
        if match and (first_pos is None or match.start() < first_pos):
            first_pos = match.start()
            first_yard = canonical
        normalized = pattern.sub(canonical, normalized)

    return normalized, first_yard


def _resolve_dates(text: str, reference_date: date) -> tuple[str, list[str]]:
    """Resolve `today` and `yesterday` to ISO-8601 dates and collect all ISO dates."""
    today_iso = reference_date.isoformat()
    yesterday_iso = (reference_date - timedelta(days=1)).isoformat()

    normalized = _TODAY_RE.sub(today_iso, text)
    normalized = _YESTERDAY_RE.sub(yesterday_iso, normalized)

    seen: set[str] = set()
    resolved: list[str] = []
    for match in _ISO_DATE_RE.finditer(normalized):
        iso_str = match.group(0)
        if iso_str not in seen:
            seen.add(iso_str)
            resolved.append(iso_str)
    return normalized, resolved


def preprocess_input(
    raw_text: str,
    *,
    reference_date: date | None = None,
    max_length: int = MAX_INPUT_LENGTH,
) -> PreprocessedInput:
    """Sanitize, validate, guard against prompt injection, and normalize apiculture input."""
    if not isinstance(raw_text, str):
        return _blocked(
            raw_text="" if raw_text is None else str(raw_text),
            reason="EMPTY_INPUT: Input must be a non-empty string.",
        )

    cleaned = _CONTROL_CHARS_RE.sub("", raw_text)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()

    if not cleaned:
        return _blocked(
            raw_text=raw_text,
            reason="EMPTY_INPUT: Input cannot be empty or whitespace-only.",
        )

    if len(cleaned) > max_length or len(raw_text) > max_length:
        return _blocked(
            raw_text=raw_text,
            reason=(
                f"INPUT_TOO_LONG: Input exceeds maximum allowed length of "
                f"{max_length} characters."
            ),
        )

    injection_match = _detect_prompt_injection(cleaned)
    if injection_match is not None:
        return _blocked(
            raw_text=raw_text,
            reason=(
                f"PROMPT_INJECTION_DETECTED: Blocked unsafe directive matching "
                f"'{injection_match}'."
            ),
        )

    ref_date = reference_date or date.today()
    text, detected_hive_ids = _normalize_hive_ids(cleaned)
    text, canonical_agents = _canonicalize_agents(text)
    text, detected_yard = _canonicalize_yards(text)
    text, resolved_dates = _resolve_dates(text, ref_date)

    return PreprocessedInput(
        raw_text=raw_text,
        normalized_text=text,
        detected_hive_ids=detected_hive_ids,
        detected_yard=detected_yard,
        canonical_agents=canonical_agents,
        resolved_dates=resolved_dates,
        blocked=False,
        block_reason=None,
    )
