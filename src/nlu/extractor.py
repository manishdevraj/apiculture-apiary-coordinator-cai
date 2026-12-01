"""Intent and slot extraction with JSON repair and deterministic fallback."""

from __future__ import annotations

import ast
import json
import re
from typing import Any

from pydantic import BaseModel, Field

from src.nlu.llm_client import LLMClient, LLMClientError
from src.nlu.preprocessor import extract_hive_ids, normalize_hive_id, preprocess_input

VALID_INTENTS: tuple[str, ...] = (
    "LOG_INSPECTION",
    "APPLY_TREATMENT",
    "QUERY_HIVE_STATUS",
    "QUERY_ELIGIBILITY",
    "QUEUE_MAINTENANCE",
)

_UNKNOWN_INTENT = "UNKNOWN"

_EXTRACTION_SYSTEM_PROMPT = """You are the NLU intent and slot extractor for ApiGuard (Apiculture Apiary Inspection & Colony-Intervention Coordinator).
Return ONLY a single valid JSON object with exact keys:
{
  "intent": "LOG_INSPECTION" | "APPLY_TREATMENT" | "QUERY_HIVE_STATUS" | "QUERY_ELIGIBILITY" | "QUEUE_MAINTENANCE" | "UNKNOWN",
  "slots": { ... },
  "ambiguity_flag": true | false,
  "missing_slots": [ ... ]
}
Rules:
- Allowed slots: hive_id, apiary_id, inspection_date, treatment_date, queen_status, brood_pattern, varroa_mite_count, honey_supers_on, treatment_agent, intervention_type, apiary_lead_approved, notes.
- Normalize treatment_agent to AMITRAZ, OXALIC_ACID, FORMIC_ACID, THYMOL, FLUVALINATE, or COUMAPHOS when mentioned.
- Normalize intervention_type to REQUEENING, COLONY_SPLIT, BROOD_DESTRUCTION, REMOVE_HONEY_SUPERS, ADD_HONEY_SUPERS, or FRAME_REPLACEMENT when mentioned.
- Never guess hive_id if missing from both the utterance and session context; set ambiguity_flag to true and include "hive_id" in missing_slots.
- Do not perform treatment cooldown math or compatibility verdicts; only extract entities."""

# Regex patterns for deterministic rule-assisted extraction and fallback recovery.
_APIARY_ID_RE = re.compile(r"\bAPIARY-[A-Z]+-\d+\b", flags=re.IGNORECASE)
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_VARROA_RE = re.compile(
    r"(?:varroa(?:\s+mite)?(?:\s+count)?\s*(?:is|at|of|=|:)?\s*(\d+(?:\.\d+)?)"
    r"|mite\s+count\s*(?:is|at|of|=|:)?\s*(\d+(?:\.\d+)?)"
    r"|(\d+(?:\.\d+)?)\s*(?:%|percent)?\s*(?:varroa\s+)?mites?\b)",
    flags=re.IGNORECASE,
)
_AMBIGUOUS_REF_RE = re.compile(
    r"\b(?:the|that|this)\s+(?:hive|colony|box)\b|\b(?:it|them)\b",
    flags=re.IGNORECASE,
)

_TREATMENT_ALIASES: tuple[tuple[str, str], ...] = (
    ("amitraz", "AMITRAZ"),
    ("apivar", "AMITRAZ"),
    ("oxalic acid", "OXALIC_ACID"),
    ("oxalic", "OXALIC_ACID"),
    ("oav", "OXALIC_ACID"),
    ("formic acid", "FORMIC_ACID"),
    ("formic pro", "FORMIC_ACID"),
    ("formic", "FORMIC_ACID"),
    ("maqs", "FORMIC_ACID"),
    ("thymol", "THYMOL"),
    ("apilife", "THYMOL"),
    ("fluvalinate", "FLUVALINATE"),
    ("apistan", "FLUVALINATE"),
    ("coumaphos", "COUMAPHOS"),
    ("checkmite", "COUMAPHOS"),
)

_MAINTENANCE_ALIASES: tuple[tuple[str, str], ...] = (
    ("requeening", "REQUEENING"),
    ("requeen", "REQUEENING"),
    ("new queen", "REQUEENING"),
    ("colony split", "COLONY_SPLIT"),
    ("split colony", "COLONY_SPLIT"),
    ("split the hive", "COLONY_SPLIT"),
    ("split", "COLONY_SPLIT"),
    ("brood destruction", "BROOD_DESTRUCTION"),
    ("destroy brood", "BROOD_DESTRUCTION"),
    ("burn frames", "BROOD_DESTRUCTION"),
    ("remove honey supers", "REMOVE_HONEY_SUPERS"),
    ("remove supers", "REMOVE_HONEY_SUPERS"),
    ("pull supers", "REMOVE_HONEY_SUPERS"),
    ("add honey supers", "ADD_HONEY_SUPERS"),
    ("add supers", "ADD_HONEY_SUPERS"),
    ("add super", "ADD_HONEY_SUPERS"),
    ("replace frames", "FRAME_REPLACEMENT"),
    ("frame replacement", "FRAME_REPLACEMENT"),
)

_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", flags=re.IGNORECASE | re.DOTALL)
_TRAILING_COMMA_RE = re.compile(r",\s*([}\]])")


class ExtractionResult(BaseModel):
    """Structured NLU extraction payload consumed by the dialogue manager."""

    intent: str = _UNKNOWN_INTENT
    slots: dict[str, Any] = Field(default_factory=dict)
    ambiguity_flag: bool = False
    missing_slots: list[str] = Field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "intent": self.intent,
            "slots": dict(self.slots),
            "ambiguity_flag": self.ambiguity_flag,
            "missing_slots": list(self.missing_slots),
        }


def repair_and_parse_json(raw_output: str) -> dict[str, Any] | None:
    """Attempt to recover a JSON object from fenced, prose-wrapped, or malformed LLM output."""
    if not isinstance(raw_output, str) or not raw_output.strip():
        return None

    candidate = raw_output.strip()

    # 1. Strip markdown code fences if present.
    fence_match = _CODE_FENCE_RE.search(candidate)
    if fence_match:
        candidate = fence_match.group(1).strip()

    # 2. Try direct JSON parse first.
    parsed = _try_json_loads(candidate)
    if isinstance(parsed, dict):
        return parsed

    # 3. Extract the outermost JSON object substring if surrounded by conversational prose.
    start = candidate.find("{")
    if start == -1:
        return None
    end = candidate.rfind("}")
    snippet = candidate[start : end + 1] if end > start else candidate[start:]

    # 4. Repair trailing commas and unbalanced closing braces/brackets.
    repaired = _TRAILING_COMMA_RE.sub(r"\1", snippet)
    repaired = _close_unbalanced_delimiters(repaired)

    parsed = _try_json_loads(repaired)
    if isinstance(parsed, dict):
        return parsed

    # 5. Handle Python-style dict output (single quotes, True/False/None) safely via ast.literal_eval.
    try:
        literal = ast.literal_eval(repaired)
        if isinstance(literal, dict):
            return literal
    except (SyntaxError, ValueError):
        pass

    # 6. Last attempt: replace JSON lowercase booleans/null in single-quoted dict strings.
    py_style = re.sub(r"\btrue\b", "True", repaired)
    py_style = re.sub(r"\bfalse\b", "False", py_style)
    py_style = re.sub(r"\bnull\b", "None", py_style)
    try:
        literal = ast.literal_eval(py_style)
        if isinstance(literal, dict):
            return literal
    except (SyntaxError, ValueError):
        return None

    return None


def _try_json_loads(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def _close_unbalanced_delimiters(text: str) -> str:
    """Append missing closing brackets/braces for truncated local-LLM JSON responses."""
    stack: list[str] = []
    in_string = False
    quote_char = ""
    escaped = False

    for ch in text:
        if escaped:
            escaped = False
            continue
        if in_string:
            if ch == "\\":
                escaped = True
            elif ch == quote_char:
                in_string = False
            continue
        if ch in ('"', "'"):
            in_string = True
            quote_char = ch
        elif ch == "{":
            stack.append("}")
        elif ch == "[":
            stack.append("]")
        elif ch in ("}", "]") and stack and stack[-1] == ch:
            stack.pop()

    repaired = text
    if in_string:
        repaired += quote_char
    if stack:
        repaired = _TRAILING_COMMA_RE.sub(r"\1", repaired.rstrip().rstrip(","))
        repaired += "".join(reversed(stack))
    return repaired


def rule_assisted_extract(
    normalized_text: str,
    *,
    session_context: dict[str, Any] | None = None,
) -> ExtractionResult:
    """Deterministic intent and slot extraction used for mock mode and LLM fallback."""
    text_lower = normalized_text.lower()
    slots: dict[str, Any] = {}

    # Hive & apiary identifiers.
    hive_ids = extract_hive_ids(normalized_text)
    if len(hive_ids) == 1:
        slots["hive_id"] = hive_ids[0]
    elif len(hive_ids) > 1:
        slots["candidate_hive_ids"] = hive_ids

    apiary_match = _APIARY_ID_RE.search(normalized_text)
    if apiary_match:
        slots["apiary_id"] = apiary_match.group(0).upper()

    # Treatment agent.
    for alias, canonical in _TREATMENT_ALIASES:
        if re.search(rf"\b{re.escape(alias)}\b", text_lower):
            slots["treatment_agent"] = canonical
            break

    # Maintenance / invasive colony intervention type.
    for alias, canonical in _MAINTENANCE_ALIASES:
        if re.search(rf"\b{re.escape(alias)}\b", text_lower):
            slots["intervention_type"] = canonical
            break

    # Queen status.
    if re.search(r"\b(queenless|no queen|queen missing|missing queen)\b", text_lower):
        slots["queen_status"] = "MISSING"
    elif re.search(r"\bvirgin queen\b", text_lower):
        slots["queen_status"] = "VIRGIN"
    elif re.search(r"\b(queen sighted|queen seen|saw queen|queen present|queen right)\b", text_lower):
        slots["queen_status"] = "SIGHTED"

    # Brood pattern.
    for pattern in ("solid", "moderate", "spotty"):
        if re.search(rf"\b{pattern}\s+brood\b|\bbrood(?:\s+pattern)?\s*(?:is|:|=)?\s*{pattern}\b", text_lower):
            slots["brood_pattern"] = pattern.upper()
            break
    if "brood_pattern" not in slots and re.search(r"\bno\s+brood\b|\bbrood\s*(?:is|:|=)?\s*none\b", text_lower):
        slots["brood_pattern"] = "NONE"

    # Varroa mite count.
    varroa_match = _VARROA_RE.search(normalized_text)
    if varroa_match:
        raw_num = next(g for g in varroa_match.groups() if g is not None)
        slots["varroa_mite_count"] = float(raw_num)

    # Honey supers status.
    if re.search(r"\b(no honey supers|no supers|supers off|supers removed|without supers)\b", text_lower):
        slots["honey_supers_on"] = False
    elif re.search(r"\b(honey supers?(?:\s+are)?\s+on|supers?\s+on|with\s+(?:honey\s+)?supers?)\b", text_lower):
        slots["honey_supers_on"] = True

    # Apiary-lead approval mention.
    if re.search(r"\b(apiary[- ]lead approved|lead approved|approved by apiary lead)\b", text_lower):
        slots["apiary_lead_approved"] = True

    # Intent classification.
    intent = _classify_intent(text_lower, slots)

    # Date slot mapped according to intent.
    date_match = _ISO_DATE_RE.search(normalized_text)
    if date_match:
        if intent == "LOG_INSPECTION":
            slots["inspection_date"] = date_match.group(1)
        elif intent in ("APPLY_TREATMENT", "QUERY_ELIGIBILITY"):
            slots["treatment_date"] = date_match.group(1)
        else:
            slots["scheduled_date"] = date_match.group(1)

    return _finalize_extraction(
        intent=intent,
        slots=slots,
        normalized_text=normalized_text,
        hive_ids=hive_ids,
        llm_ambiguity_flag=False,
        session_context=session_context,
    )


def _classify_intent(text_lower: str, slots: dict[str, Any]) -> str:
    """Determine intent deterministically from apiculture phrasing and extracted slots."""
    # 1. Eligibility / safety / cooldown queries.
    if re.search(
        r"\b(eligible|eligibility|safe to|can i apply|can we apply|allowed to|ready for|cooldown|withdrawal|compatible|can we treat|can i treat)\b",
        text_lower,
    ):
        return "QUERY_ELIGIBILITY"

    # 2. Maintenance / invasive colony actions.
    if "intervention_type" in slots or re.search(
        r"\b(queue|schedule|maintenance|requeen|colony split|brood destruction|remove supers|add super)\b",
        text_lower,
    ):
        return "QUEUE_MAINTENANCE"

    # 3. Treatment application.
    if "treatment_agent" in slots or re.search(
        r"\b(apply|treat|administer|dose|strip|miticide|treatment)\b",
        text_lower,
    ):
        return "APPLY_TREATMENT"

    # 4. Inspection logging.
    has_observation = any(
        k in slots for k in ("queen_status", "brood_pattern", "varroa_mite_count", "honey_supers_on")
    )
    if has_observation or re.search(r"\b(log|record|inspect|inspection|observed|observation)\b", text_lower):
        return "LOG_INSPECTION"

    # 5. Hive / apiary status query.
    if re.search(r"\b(status|check|show|history|summary|report|details|what is|how is)\b", text_lower):
        return "QUERY_HIVE_STATUS"

    return _UNKNOWN_INTENT


def _compute_missing_slots(
    intent: str,
    effective_slots: dict[str, Any],
) -> list[str]:
    """Compute required slots still missing after merging session context."""
    missing: list[str] = []

    if intent == "LOG_INSPECTION":
        if not effective_slots.get("hive_id"):
            missing.append("hive_id")
        has_obs = any(
            effective_slots.get(field) is not None
            for field in ("brood_pattern", "varroa_mite_count", "queen_status")
        )
        if not has_obs:
            missing.extend(["brood_pattern", "varroa_mite_count"])
    elif intent == "APPLY_TREATMENT":
        if not effective_slots.get("hive_id"):
            missing.append("hive_id")
        if not effective_slots.get("treatment_agent"):
            missing.append("treatment_agent")
    elif intent == "QUERY_HIVE_STATUS":
        if not effective_slots.get("hive_id") and not effective_slots.get("apiary_id"):
            missing.append("hive_id")
    elif intent == "QUERY_ELIGIBILITY":
        if not effective_slots.get("hive_id"):
            missing.append("hive_id")
        if not effective_slots.get("treatment_agent"):
            missing.append("treatment_agent")
    elif intent == "QUEUE_MAINTENANCE":
        if not effective_slots.get("hive_id"):
            missing.append("hive_id")
        if not effective_slots.get("intervention_type"):
            missing.append("intervention_type")

    return missing


def _finalize_extraction(
    *,
    intent: str,
    slots: dict[str, Any],
    normalized_text: str,
    hive_ids: list[str],
    llm_ambiguity_flag: bool,
    session_context: dict[str, Any] | None,
) -> ExtractionResult:
    """Normalize extracted slots, compute missing slots, and set ambiguity_flag."""
    clean_intent = intent.strip().upper() if isinstance(intent, str) else _UNKNOWN_INTENT
    if clean_intent not in VALID_INTENTS:
        clean_intent = _UNKNOWN_INTENT

    clean_slots = {k: v for k, v in slots.items() if v is not None}

    # Normalize hive_id inside slots if present.
    if isinstance(clean_slots.get("hive_id"), str) and clean_slots["hive_id"].strip():
        clean_slots["hive_id"] = normalize_hive_id(clean_slots["hive_id"])
    elif len(hive_ids) == 1:
        clean_slots["hive_id"] = hive_ids[0]

    # Merge session context only for missing-slot / ambiguity checks (do not overwrite current-turn slots).
    effective_slots: dict[str, Any] = {}
    if session_context:
        effective_slots.update({k: v for k, v in session_context.items() if v is not None})
    effective_slots.update(clean_slots)

    missing_slots = _compute_missing_slots(clean_intent, effective_slots)

    has_multiple_hives = len(hive_ids) > 1
    has_unresolved_ref = bool(_AMBIGUOUS_REF_RE.search(normalized_text)) and not effective_slots.get("hive_id")
    ambiguity_flag = bool(
        llm_ambiguity_flag
        or clean_intent == _UNKNOWN_INTENT
        or has_multiple_hives
        or has_unresolved_ref
        or ("hive_id" in missing_slots)
    )

    return ExtractionResult(
        intent=clean_intent,
        slots=clean_slots,
        ambiguity_flag=ambiguity_flag,
        missing_slots=missing_slots,
    )


class IntentSlotExtractor:
    """Hybrid NLU extractor combining preprocessing, LLM JSON extraction, repair, and fallback."""

    def __init__(self, llm_client: LLMClient | None = None) -> None:
        self.llm_client = llm_client or LLMClient()

    def extract(
        self,
        raw_text: str,
        *,
        session_context: dict[str, Any] | None = None,
    ) -> ExtractionResult:
        """Preprocess user text and extract `{intent, slots, ambiguity_flag, missing_slots}`."""
        preprocessed = preprocess_input(raw_text)
        normalized_text = preprocessed.normalized_text

        context_json = json.dumps(session_context or {}, sort_keys=True)
        user_prompt = (
            f"SESSION_CONTEXT: {context_json}\n"
            f"USER_UTTERANCE: {normalized_text}"
        )

        raw_response: str | None = None
        try:
            raw_response = self.llm_client.complete(
                system_prompt=_EXTRACTION_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                json_mode=True,
                task="extract",
            )
        except LLMClientError:
            raw_response = None

        parsed = repair_and_parse_json(raw_response) if raw_response is not None else None
        if parsed is None:
            return rule_assisted_extract(
                normalized_text,
                session_context=session_context,
            )

        raw_intent = parsed.get("intent", _UNKNOWN_INTENT)
        raw_slots = parsed.get("slots") if isinstance(parsed.get("slots"), dict) else {}
        llm_ambiguity = bool(parsed.get("ambiguity_flag", False))

        result = _finalize_extraction(
            intent=str(raw_intent),
            slots=raw_slots,
            normalized_text=normalized_text,
            hive_ids=preprocessed.detected_hive_ids,
            llm_ambiguity_flag=llm_ambiguity,
            session_context=session_context,
        )

        # If LLM emitted UNKNOWN or dropped clear deterministic entities, enrich from rule fallback.
        if result.intent == _UNKNOWN_INTENT:
            fallback = rule_assisted_extract(
                normalized_text,
                session_context=session_context,
            )
            if fallback.intent != _UNKNOWN_INTENT:
                return fallback

        return result
