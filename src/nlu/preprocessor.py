"""Input preprocessing and hive ID normalization for ApiGuard NLU."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

DEFAULT_MAX_INPUT_LENGTH = 1000

# Control characters (excluding standard whitespace) and zero-width characters.
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b\ufeff]")
_WHITESPACE_RE = re.compile(r"\s+")

# Multi-segment canonical hive IDs, e.g. "hive-n01-101" or "HIVE N01 101" -> "HIVE-N01-101".
_FULL_HIVE_ID_RE = re.compile(
    r"\bhive[-_\s]+([a-z]+\d+)[-_\s]+(\d{1,5})\b",
    flags=re.IGNORECASE,
)

# Short-form hive IDs, e.g. "hive 104", "hive #104", "h104", "H 104", "h-104" -> "H-104".
# Word boundary before hive/h prevents matching units like "24h" or "pH 4".
_SHORT_HIVE_ID_RE = re.compile(
    r"\b(?:hive|h)(?:[-_\s#]+|(?=\d))(\d{1,5})\b",
    flags=re.IGNORECASE,
)

# Matches normalized hive IDs in canonical order.
_CANONICAL_HIVE_ID_RE = re.compile(r"\b(?:HIVE-[A-Z]+\d+-\d{1,5}|H-\d{1,5})\b")


class InputValidationError(ValueError):
    """Raised when raw user input is empty, non-textual, or exceeds safe bounds."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class PreprocessedInput:
    """Structured result of sanitizing and normalizing raw user text."""

    raw_text: str
    normalized_text: str
    detected_hive_ids: list[str] = field(default_factory=list)


def sanitize_text(text: str, *, max_length: int = DEFAULT_MAX_INPUT_LENGTH) -> str:
    """Strip unsafe control characters, collapse whitespace, and validate length."""
    if not isinstance(text, str):
        raise InputValidationError(
            code="INVALID_INPUT",
            message="Input text must be a string.",
        )

    cleaned = _CONTROL_CHARS_RE.sub("", text)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()

    if not cleaned:
        raise InputValidationError(
            code="EMPTY_INPUT",
            message="Input cannot be empty or whitespace-only.",
        )

    if len(cleaned) > max_length:
        raise InputValidationError(
            code="INPUT_TOO_LONG",
            message=(
                f"Input length ({len(cleaned)} chars) exceeds maximum allowed "
                f"limit of {max_length} characters."
            ),
        )

    return cleaned


def normalize_hive_id(raw_id: str) -> str:
    """Normalize a single hive identifier string into canonical form (e.g., 'H-104')."""
    cleaned = sanitize_text(raw_id, max_length=64)

    full_match = _FULL_HIVE_ID_RE.fullmatch(cleaned)
    if full_match:
        zone, number = full_match.groups()
        return f"HIVE-{zone.upper()}-{number}"

    short_match = _SHORT_HIVE_ID_RE.fullmatch(cleaned)
    if short_match:
        return f"H-{short_match.group(1)}"

    return cleaned.upper()


def normalize_hive_ids(text: str) -> str:
    """Normalize all hive ID mentions inside a free-text utterance."""
    normalized = _FULL_HIVE_ID_RE.sub(
        lambda m: f"HIVE-{m.group(1).upper()}-{m.group(2)}",
        text,
    )
    normalized = _SHORT_HIVE_ID_RE.sub(
        lambda m: f"H-{m.group(1)}",
        normalized,
    )
    return normalized


def extract_hive_ids(normalized_text: str) -> list[str]:
    """Return deduplicated canonical hive IDs found in normalized text."""
    seen: set[str] = set()
    ordered: list[str] = []
    for match in _CANONICAL_HIVE_ID_RE.finditer(normalized_text):
        hive_id = match.group(0)
        if hive_id not in seen:
            seen.add(hive_id)
            ordered.append(hive_id)
    return ordered


def preprocess_input(
    text: str,
    *,
    max_length: int = DEFAULT_MAX_INPUT_LENGTH,
) -> PreprocessedInput:
    """Sanitize user input, normalize hive identifiers, and extract detected hive IDs."""
    sanitized = sanitize_text(text, max_length=max_length)
    normalized = normalize_hive_ids(sanitized)
    detected_ids = extract_hive_ids(normalized)
    return PreprocessedInput(
        raw_text=text,
        normalized_text=normalized,
        detected_hive_ids=detected_ids,
    )
