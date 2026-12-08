"""Step 3 Multi-Action & Context-Aware Intent/Slot Extractor for ApiGuard (Member 2).

Combines preprocessed apiculture text (`PreprocessedInput`), multi-turn `dialogue_state`
slot carryover, LLM JSON extraction (`LLMClient`), markdown/prose JSON repair with
`TelemetryRecord.json_repaired` tracking, and deterministic mock/fallback extraction.
"""

from __future__ import annotations

import ast
import json
import re
import time
from typing import Any

from src.nlu import (
    ExtractedAction,
    ExtractionResult,
    PreprocessedInput,
    TelemetryRecord,
)
from src.nlu.llm_client import LLMClient, LLMClientError

VALID_INTENTS: tuple[str, ...] = (
    "LOG_INSPECTION",
    "APPLY_TREATMENT",
    "QUERY_HIVE_STATUS",
    "QUERY_ELIGIBILITY",
    "QUEUE_MAINTENANCE",
    "BLOCKED_INPUT",
)

_EXTRACTION_SYSTEM_PROMPT = """You are the NLU Intent & Slot Extractor for ApiGuard (Apiculture Apiary Inspection & Colony-Intervention Coordinator).
Return ONLY a single valid JSON object matching this schema:
{
  "actions": [
    {"intent": "LOG_INSPECTION" | "APPLY_TREATMENT" | "QUERY_HIVE_STATUS" | "QUERY_ELIGIBILITY" | "QUEUE_MAINTENANCE", "slots": {...}}
  ],
  "ambiguity_flag": true | false,
  "missing_slots": ["hive_id", ...],
  "clarification_reason": null | "concise explanation"
}
Rules:
- Support compound utterances by emitting multiple ordered objects in `actions` (e.g., LOG_INSPECTION followed by QUEUE_MAINTENANCE).
- Inherit active_hive_id / active_yard from dialogue_state when omitted in follow-up turns.
- If hive_id or treatment_agent is missing or ambiguous (e.g., "the weak hive", "acid"), set ambiguity_flag=true, populate missing_slots, and provide clarification_reason.
- Do not perform treatment cooldown arithmetic or chemical compatibility verdicts."""

# JSON repair patterns for compact 7B local models.
_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", flags=re.IGNORECASE | re.DOTALL)
_TRAILING_COMMA_RE = re.compile(r",\s*([}\]])")

# Deterministic extraction patterns for apiculture observations, treatments, and maintenance.
_VARROA_RE = re.compile(
    r"(?:varroa(?:\s+mite)?(?:\s+count)?\s*(?:is|at|of|=|:)?\s*(\d+(?:\.\d+)?)"
    r"|mite\s+count\s*(?:is|at|of|=|:)?\s*(\d+(?:\.\d+)?)"
    r"|(\d+(?:\.\d+)?)\s*(?:%|percent)?\s*(?:varroa\s+)?mites?\b)",
    flags=re.IGNORECASE,
)
_FRAME_COUNT_RE = re.compile(
    r"\b(one|two|three|four|five|six|seven|eight|nine|ten|\d+)\s+frames?\b",
    flags=re.IGNORECASE,
)
_WORD_TO_INT: dict[str, int] = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}

_DISEASE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("chalkbrood", re.compile(r"\bchalkbrood\b", flags=re.IGNORECASE)),
    ("american_foulbrood", re.compile(r"\b(?:american\s+foulbrood|afb)\b", flags=re.IGNORECASE)),
    ("european_foulbrood", re.compile(r"\b(?:european\s+foulbrood|efb)\b", flags=re.IGNORECASE)),
    ("nosema", re.compile(r"\bnosema\b", flags=re.IGNORECASE)),
    ("wax_moth", re.compile(r"\bwax\s+moths?\b", flags=re.IGNORECASE)),
    ("small_hive_beetle", re.compile(r"\bsmall\s+hive\s+beetles?\b", flags=re.IGNORECASE)),
)

_MAINTENANCE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("comb_replacement", re.compile(r"\b(?:comb\s+replacement|replace\s+(?:the\s+)?comb|frame\s+replacement|replace\s+frames?)\b", flags=re.IGNORECASE)),
    ("requeening", re.compile(r"\b(?:requeening|requeen|new\s+queen)\b", flags=re.IGNORECASE)),
    ("colony_split", re.compile(r"\b(?:colony\s+split|split\s+(?:the\s+)?(?:colony|hive))\b", flags=re.IGNORECASE)),
    ("brood_destruction", re.compile(r"\b(?:brood\s+destruction|destroy\s+brood|burn\s+frames?)\b", flags=re.IGNORECASE)),
    ("remove_honey_supers", re.compile(r"\b(?:remove|pull)\s+(?:the\s+)?(?:honey\s+)?supers?\b", flags=re.IGNORECASE)),
    ("add_honey_supers", re.compile(r"\badd\s+(?:a\s+)?(?:honey\s+)?supers?\b", flags=re.IGNORECASE)),
)

_ELIGIBILITY_RE = re.compile(
    r"\b(?:eligible|eligibility|safe\s+to|can\s+(?:i|we)\s+(?:apply|treat|use)|allowed\s+to|ready\s+for|cooldown|withdrawal|compatible)\b",
    flags=re.IGNORECASE,
)
_MAINTENANCE_VERB_RE = re.compile(
    r"\b(?:queue|schedule|maintenance|comb\s+replacement|requeen|requeening|colony\s+split|brood\s+destruction|remove\s+(?:honey\s+)?supers?|add\s+(?:honey\s+)?supers?)\b",
    flags=re.IGNORECASE,
)
_TREATMENT_VERB_RE = re.compile(
    r"\b(?:apply|treat|administer|dose|dribble|install\s+(?:strips?|formic|amitraz)|miticide|treatment)\b",
    flags=re.IGNORECASE,
)
_INSPECTION_VERB_RE = re.compile(
    r"\b(?:log|record|inspect|inspection|observed|observation|signs?|chalkbrood|foulbrood|nosema|brood|queen|varroa|mite)\b",
    flags=re.IGNORECASE,
)
_STATUS_VERB_RE = re.compile(
    r"\b(?:status|check|show|history|summary|report|details|what\s+is|how\s+is)\b",
    flags=re.IGNORECASE,
)
_AMBIGUOUS_HIVE_REF_RE = re.compile(
    r"\b(?:the|that|this)\s+(?:weak\s+|strong\s+|sick\s+|queenless\s+)?(?:hive|colony|box)\b|\b(?:it|them)\b",
    flags=re.IGNORECASE,
)
_UNSPECIFIED_ACID_RE = re.compile(r"\bacid\b", flags=re.IGNORECASE)
_CLAUSE_SPLIT_RE = re.compile(r"\s*(?:;|\band\s+then\b|\band\s+also\b|\band\b)\s*", flags=re.IGNORECASE)


def _close_unbalanced_delimiters(text: str) -> str:
    """Append missing closing brackets/braces for truncated compact-LLM JSON output."""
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


def _parse_json_with_repair(raw_text: str) -> tuple[dict[str, Any], bool]:
    """Parse JSON from LLM output, repairing markdown fences, prose, or trailing commas.

    Returns `(parsed_dict, repaired_flag)` where `repaired_flag` is `True` whenever
    any repair step (fence stripping, prose extraction, comma cleanup, delimiter closing,
    or literal evaluation) was required.
    """
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise ValueError("Empty LLM output; cannot parse JSON.")

    stripped = raw_text.strip()

    # 1. Clean direct JSON parse (no repair required).
    try:
        direct = json.loads(stripped)
        if isinstance(direct, dict):
            return direct, False
    except json.JSONDecodeError:
        pass

    candidate = stripped

    # 2. Strip markdown code fences if present.
    fence_match = _CODE_FENCE_RE.search(candidate)
    if fence_match:
        candidate = fence_match.group(1).strip()
        try:
            fenced_parsed = json.loads(candidate)
            if isinstance(fenced_parsed, dict):
                return fenced_parsed, True
        except json.JSONDecodeError:
            pass

    # 3. Extract outermost JSON object from surrounding conversational prose.
    start = candidate.find("{")
    if start == -1:
        raise ValueError("No JSON object found in LLM output.")
    end = candidate.rfind("}")
    snippet = candidate[start : end + 1] if end > start else candidate[start:]

    # 4. Repair trailing commas and truncated closing braces/brackets.
    repaired = _TRAILING_COMMA_RE.sub(r"\1", snippet)
    repaired = _close_unbalanced_delimiters(repaired)
    try:
        repaired_parsed = json.loads(repaired)
        if isinstance(repaired_parsed, dict):
            return repaired_parsed, True
    except json.JSONDecodeError:
        pass

    # 5. Safely recover Python-style single-quoted dict literals.
    py_style = re.sub(r"\btrue\b", "True", repaired)
    py_style = re.sub(r"\bfalse\b", "False", py_style)
    py_style = re.sub(r"\bnull\b", "None", py_style)
    try:
        literal = ast.literal_eval(py_style)
        if isinstance(literal, dict):
            return literal, True
    except (SyntaxError, ValueError) as exc:
        raise ValueError("Failed to repair malformed JSON from LLM output.") from exc

    raise ValueError("Parsed LLM output is not a JSON object.")


def _extract_inspection_slots(text: str) -> dict[str, Any]:
    """Extract structured inspection observation slots from a clause or utterance."""
    slots: dict[str, Any] = {}
    lower = text.lower()

    if re.search(r"\b(?:queenless|no\s+queen|queen\s+missing|missing\s+queen)\b", lower):
        slots["queen_status"] = "MISSING"
    elif re.search(r"\bvirgin\s+queen\b", lower):
        slots["queen_status"] = "VIRGIN"
    elif re.search(
        r"\b(?:queen\s+sighted|queen\s+spotted|queen\s+seen|saw\s+queen|queen\s+present|queen\s+right)\b",
        lower,
    ):
        slots["queen_status"] = "SIGHTED"

    for pattern in ("solid", "moderate", "spotty"):
        if re.search(rf"\b{pattern}\s+brood\b|\bbrood(?:\s+pattern)?\s*(?:is|:|=)?\s*{pattern}\b", lower):
            slots["brood_pattern"] = pattern.upper()
            break
    if "brood_pattern" not in slots and re.search(r"\bno\s+brood\b|\bbrood\s*(?:is|:|=)?\s*none\b", lower):
        slots["brood_pattern"] = "NONE"

    brood_frames_match = re.search(
        r"\b(one|two|three|four|five|six|seven|eight|nine|ten|\d+)\s+brood\s+frames?\b",
        text,
        flags=re.IGNORECASE,
    )
    if brood_frames_match:
        bf_token = brood_frames_match.group(1).lower()
        slots["brood_frames"] = _WORD_TO_INT[bf_token] if bf_token in _WORD_TO_INT else int(bf_token)

    varroa_match = _VARROA_RE.search(text)
    if varroa_match:
        raw_num = next(g for g in varroa_match.groups() if g is not None)
        slots["varroa_mite_count"] = float(raw_num)

    if re.search(r"\b(?:no\s+honey\s+supers|no\s+supers|supers\s+off|supers\s+removed|without\s+supers)\b", lower):
        slots["honey_supers_on"] = False
    elif re.search(r"\b(?:honey\s+supers?(?:\s+are)?\s+on|supers?\s+on|with\s+(?:honey\s+)?supers?)\b", lower):
        slots["honey_supers_on"] = True

    diseases = [name for name, pat in _DISEASE_PATTERNS if pat.search(text)]
    if diseases:
        slots["disease_signs"] = diseases[0] if len(diseases) == 1 else diseases

    frame_match = _FRAME_COUNT_RE.search(text)
    if frame_match:
        token = frame_match.group(1).lower()
        slots["affected_frames"] = _WORD_TO_INT[token] if token in _WORD_TO_INT else int(token)

    return slots


def _extract_maintenance_action(text: str) -> str | None:
    """Return canonical maintenance action name if mentioned in `text`."""
    for canonical, pattern in _MAINTENANCE_PATTERNS:
        if pattern.search(text):
            return canonical
    return None


def _resolve_context_slots(
    preprocessed: PreprocessedInput,
    dialogue_state: dict[str, Any] | None,
) -> tuple[str | None, str | None]:
    """Resolve effective hive_id and yard using utterance first, then dialogue_state."""
    state = dialogue_state or {}
    hive_id: str | None = None
    if len(preprocessed.detected_hive_ids) == 1:
        hive_id = preprocessed.detected_hive_ids[0]
    elif len(preprocessed.detected_hive_ids) == 0:
        inherited_hive = state.get("active_hive_id") or state.get("hive_id")
        if isinstance(inherited_hive, str) and inherited_hive.strip():
            hive_id = inherited_hive.strip()

    yard: str | None = preprocessed.detected_yard
    if not yard:
        inherited_yard = state.get("active_yard") or state.get("yard")
        if isinstance(inherited_yard, str) and inherited_yard.strip():
            yard = inherited_yard.strip()

    return hive_id, yard


def _classify_clause_intent(clause: str, has_canonical_agent: bool) -> str | None:
    """Classify a single utterance clause into one of the 5 apiculture intents."""
    if _ELIGIBILITY_RE.search(clause):
        return "QUERY_ELIGIBILITY"

    has_maint = _extract_maintenance_action(clause) is not None or bool(
        _MAINTENANCE_VERB_RE.search(clause)
    )
    if has_maint:
        return "QUEUE_MAINTENANCE"

    has_treat = (
        has_canonical_agent
        or bool(_TREATMENT_VERB_RE.search(clause))
        or bool(_UNSPECIFIED_ACID_RE.search(clause))
    )
    if has_treat and not _INSPECTION_VERB_RE.search(clause):
        return "APPLY_TREATMENT"
    if has_treat and _TREATMENT_VERB_RE.search(clause):
        return "APPLY_TREATMENT"

    insp_slots = _extract_inspection_slots(clause)
    if insp_slots or _INSPECTION_VERB_RE.search(clause):
        return "LOG_INSPECTION"

    if _STATUS_VERB_RE.search(clause):
        return "QUERY_HIVE_STATUS"

    return None


def _build_action_slots(
    intent: str,
    clause: str,
    *,
    hive_id: str | None,
    yard: str | None,
    preprocessed: PreprocessedInput,
) -> dict[str, Any]:
    """Assemble clean slot dictionary for a single extracted action."""
    slots: dict[str, Any] = {}
    if hive_id:
        slots["hive_id"] = hive_id
    if yard:
        slots["yard"] = yard

    if intent == "LOG_INSPECTION":
        slots.update(_extract_inspection_slots(clause))
        if preprocessed.resolved_dates:
            slots["inspection_date"] = preprocessed.resolved_dates[0]
        slots["notes"] = clause.strip()
    elif intent in ("APPLY_TREATMENT", "QUERY_ELIGIBILITY"):
        if preprocessed.canonical_agents:
            slots["treatment_agent"] = preprocessed.canonical_agents[0]
        if preprocessed.resolved_dates:
            slots["treatment_date"] = preprocessed.resolved_dates[0]
    elif intent == "QUEUE_MAINTENANCE":
        maint_action = _extract_maintenance_action(clause)
        if maint_action:
            slots["maintenance_action"] = maint_action
        if preprocessed.resolved_dates:
            slots["scheduled_date"] = preprocessed.resolved_dates[0]
        if re.search(r"\b(?:apiary[- ]lead\s+approved|lead\s+approved)\b", clause, flags=re.IGNORECASE):
            slots["apiary_lead_approved"] = True
    elif intent == "QUERY_HIVE_STATUS" and preprocessed.resolved_dates:
        slots["date"] = preprocessed.resolved_dates[0]

    return slots


_CANONICAL_TREATMENT_AGENTS: frozenset[str] = frozenset(
    {"oxalic_acid", "formic_acid", "thymol", "amitraz", "fluvalinate", "coumaphos"}
)
_QUEEN_STATUS_ALIASES: dict[str, str] = {
    "sighted": "SIGHTED",
    "spotted": "SIGHTED",
    "seen": "SIGHTED",
    "present": "SIGHTED",
    "queen_right": "SIGHTED",
    "queenright": "SIGHTED",
    "missing": "MISSING",
    "absent": "MISSING",
    "not_sighted": "MISSING",
    "not_seen": "MISSING",
    "queenless": "MISSING",
    "none": "MISSING",
    "virgin": "VIRGIN",
}
_BROOD_PATTERN_VALUES: frozenset[str] = frozenset({"SOLID", "MODERATE", "SPOTTY", "NONE"})


def _normalize_treatment_agent_value(raw: Any) -> str | None:
    """Return canonical treatment_agent if valid, else None (rejects generic 'acid')."""
    if not isinstance(raw, str):
        return None
    normalized = re.sub(r"[\s\-]+", "_", raw.strip().lower())
    return normalized if normalized in _CANONICAL_TREATMENT_AGENTS else None


def _finalize_result(
    actions: list[ExtractedAction],
    *,
    preprocessed: PreprocessedInput,
    dialogue_state: dict[str, Any] | None,
    llm_ambiguity_flag: bool = False,
    llm_missing_slots: list[str] | None = None,
    llm_clarification_reason: str | None = None,
) -> ExtractionResult:
    """Apply dialogue_state carryover, normalize/backfill slots, and set ambiguity flags."""
    hive_id, yard = _resolve_context_slots(preprocessed, dialogue_state)
    fallback_inspection_slots = _extract_inspection_slots(preprocessed.normalized_text)
    fallback_maint_action = _extract_maintenance_action(preprocessed.normalized_text)

    enriched_actions: list[ExtractedAction] = []
    for action in actions:
        intent = action.intent.strip().upper()
        if intent not in VALID_INTENTS:
            continue
        merged_slots = {k: v for k, v in action.slots.items() if v is not None and v != ""}
        if "hive_id" not in merged_slots and hive_id:
            merged_slots["hive_id"] = hive_id
        if "yard" not in merged_slots and yard:
            merged_slots["yard"] = yard

        if intent in ("APPLY_TREATMENT", "QUERY_ELIGIBILITY"):
            raw_agent = merged_slots.get("treatment_agent")
            canonical_agent = _normalize_treatment_agent_value(raw_agent)
            if canonical_agent:
                merged_slots["treatment_agent"] = canonical_agent
            elif preprocessed.canonical_agents:
                merged_slots["treatment_agent"] = preprocessed.canonical_agents[0]
            else:
                merged_slots.pop("treatment_agent", None)
            if "treatment_date" not in merged_slots and preprocessed.resolved_dates:
                merged_slots["treatment_date"] = preprocessed.resolved_dates[0]

        elif intent == "LOG_INSPECTION":
            for key, val in fallback_inspection_slots.items():
                if key not in merged_slots:
                    merged_slots[key] = val
            if "inspection_date" not in merged_slots and preprocessed.resolved_dates:
                merged_slots["inspection_date"] = preprocessed.resolved_dates[0]
            if isinstance(merged_slots.get("queen_status"), str):
                qs_key = re.sub(r"[\s\-]+", "_", merged_slots["queen_status"].strip().lower())
                if qs_key in _QUEEN_STATUS_ALIASES:
                    merged_slots["queen_status"] = _QUEEN_STATUS_ALIASES[qs_key]
            if isinstance(merged_slots.get("brood_pattern"), str):
                bp_upper = merged_slots["brood_pattern"].strip().upper()
                if bp_upper in _BROOD_PATTERN_VALUES:
                    merged_slots["brood_pattern"] = bp_upper
            if "varroa_mite_count" in merged_slots and not isinstance(
                merged_slots["varroa_mite_count"], (int, float)
            ):
                try:
                    merged_slots["varroa_mite_count"] = float(
                        str(merged_slots["varroa_mite_count"]).strip()
                    )
                except ValueError:
                    merged_slots.pop("varroa_mite_count", None)

        elif intent == "QUEUE_MAINTENANCE":
            if "maintenance_action" not in merged_slots:
                raw_interv = merged_slots.get("intervention_type")
                if isinstance(raw_interv, str) and raw_interv.strip():
                    merged_slots["maintenance_action"] = re.sub(
                        r"[\s\-]+", "_", raw_interv.strip().lower()
                    )
                elif fallback_maint_action:
                    merged_slots["maintenance_action"] = fallback_maint_action
            if "apiary_lead_approved" not in merged_slots and re.search(
                r"\b(?:apiary[- ]lead\s+approved|lead\s+approved)\b",
                preprocessed.normalized_text,
                flags=re.IGNORECASE,
            ):
                merged_slots["apiary_lead_approved"] = True

        enriched_actions.append(ExtractedAction(intent=intent, slots=merged_slots))

    raw_llm_missing = list(llm_missing_slots or [])
    missing_slots: list[str] = []
    for slot_name in raw_llm_missing:
        if (
            enriched_actions
            and slot_name != "hive_id"
            and all(bool(a.slots.get(slot_name)) for a in enriched_actions)
        ):
            continue
        if (
            enriched_actions
            and slot_name == "hive_id"
            and len(preprocessed.detected_hive_ids) <= 1
            and all(bool(a.slots.get("hive_id")) for a in enriched_actions)
        ):
            continue
        if slot_name not in missing_slots:
            missing_slots.append(slot_name)

    resolved_all_llm_missing = bool(raw_llm_missing) and not missing_slots
    reasons: list[str] = []
    if llm_clarification_reason and not resolved_all_llm_missing:
        reasons.append(llm_clarification_reason)

    def _add_missing(slot_name: str, reason: str) -> None:
        if slot_name not in missing_slots:
            missing_slots.append(slot_name)
        if reason not in reasons:
            reasons.append(reason)

    if len(preprocessed.detected_hive_ids) > 1:
        _add_missing(
            "hive_id",
            f"Multiple hives mentioned ({', '.join(preprocessed.detected_hive_ids)}); specify one hive_id.",
        )

    for action in enriched_actions:
        if action.intent == "BLOCKED_INPUT":
            continue
        has_ambiguous_ref = bool(_AMBIGUOUS_HIVE_REF_RE.search(preprocessed.normalized_text))
        is_yard_scoped_query = (
            action.intent in ("QUERY_HIVE_STATUS", "QUERY_ELIGIBILITY")
            and bool(action.slots.get("yard"))
            and not has_ambiguous_ref
        )
        if not action.slots.get("hive_id") and not is_yard_scoped_query:
            ref_match = _AMBIGUOUS_HIVE_REF_RE.search(preprocessed.normalized_text)
            ref_hint = f" ('{ref_match.group(0)}')" if ref_match else ""
            yard_hint = f" in {yard}" if yard else ""
            _add_missing(
                "hive_id",
                f"Missing specific hive_id for ambiguous hive reference{ref_hint}{yard_hint}.",
            )
        if action.intent in ("APPLY_TREATMENT", "QUERY_ELIGIBILITY") and not action.slots.get(
            "treatment_agent"
        ):
            if _UNSPECIFIED_ACID_RE.search(preprocessed.normalized_text):
                _add_missing(
                    "treatment_agent",
                    "Unspecified treatment agent ('acid'); please specify oxalic_acid or formic_acid.",
                )
            else:
                _add_missing(
                    "treatment_agent",
                    f"Missing treatment_agent for {action.intent}.",
                )
        if action.intent == "QUEUE_MAINTENANCE" and not action.slots.get("maintenance_action"):
            _add_missing(
                "maintenance_action",
                "Missing specific maintenance_action (e.g., comb_replacement, requeening, colony_split).",
            )

    if not enriched_actions:
        _add_missing("intent", "Could not determine a supported apiary intent from the utterance.")

    effective_llm_ambiguity = llm_ambiguity_flag and not resolved_all_llm_missing
    ambiguity_flag = bool(
        effective_llm_ambiguity
        or missing_slots
        or len(preprocessed.detected_hive_ids) > 1
        or (not enriched_actions)
    )
    clarification_reason = " ".join(reasons).strip() if ambiguity_flag and reasons else None

    return ExtractionResult(
        actions=enriched_actions,
        ambiguity_flag=ambiguity_flag,
        missing_slots=missing_slots,
        clarification_reason=clarification_reason,
    )


def _rule_assisted_extract(
    preprocessed: PreprocessedInput,
    *,
    dialogue_state: dict[str, Any] | None = None,
) -> ExtractionResult:
    """Deterministic single- and multi-action extraction for mock mode and LLM fallback."""
    text = preprocessed.normalized_text
    hive_id, yard = _resolve_context_slots(preprocessed, dialogue_state)

    raw_clauses = [c.strip() for c in _CLAUSE_SPLIT_RE.split(text) if c.strip()]
    actions: list[ExtractedAction] = []

    if len(raw_clauses) > 1:
        clause_actions: list[ExtractedAction] = []
        for clause in raw_clauses:
            has_agent_in_clause = any(
                re.search(rf"\b{re.escape(agent)}\b", clause, flags=re.IGNORECASE)
                for agent in preprocessed.canonical_agents
            )
            clause_intent = _classify_clause_intent(clause, has_agent_in_clause)
            if clause_intent is not None:
                clause_slots = _build_action_slots(
                    clause_intent,
                    clause,
                    hive_id=hive_id,
                    yard=yard,
                    preprocessed=preprocessed,
                )
                clause_actions.append(ExtractedAction(intent=clause_intent, slots=clause_slots))

        # Preserve compound actions when clauses represent distinct ordered intents.
        distinct_intents = [a.intent for a in clause_actions]
        if len(clause_actions) >= 2 and len(set(distinct_intents)) >= 2:
            actions = clause_actions

    if not actions:
        single_intent = _classify_clause_intent(text, bool(preprocessed.canonical_agents))
        if single_intent is not None:
            slots = _build_action_slots(
                single_intent,
                text,
                hive_id=hive_id,
                yard=yard,
                preprocessed=preprocessed,
            )
            actions = [ExtractedAction(intent=single_intent, slots=slots)]

    return _finalize_result(
        actions,
        preprocessed=preprocessed,
        dialogue_state=dialogue_state,
    )


class IntentSlotExtractor:
    """Multi-action and context-aware intent/slot extractor with JSON repair."""

    def __init__(self, llm_client: LLMClient | None = None) -> None:
        self.llm_client = llm_client or LLMClient()

    def extract(
        self,
        preprocessed: PreprocessedInput,
        dialogue_state: dict[str, Any] | None = None,
    ) -> tuple[ExtractionResult, TelemetryRecord]:
        """Extract structured actions and telemetry from a `PreprocessedInput`."""
        start = time.perf_counter()

        # Short-circuit blocked inputs immediately without calling the LLM.
        if preprocessed.blocked:
            latency_ms = round((time.perf_counter() - start) * 1000.0, 3)
            result = ExtractionResult(
                actions=[
                    ExtractedAction(
                        intent="BLOCKED_INPUT",
                        slots={"reason": preprocessed.block_reason},
                    )
                ],
                ambiguity_flag=False,
                missing_slots=[],
                clarification_reason=None,
            )
            telemetry = TelemetryRecord(
                model_id=self.llm_client.model_id,
                mode=self.llm_client.mode,
                latency_ms=latency_ms,
                json_repaired=False,
            )
            return result, telemetry

        user_prompt = json.dumps(
            {
                "normalized_text": preprocessed.normalized_text,
                "detected_hive_ids": preprocessed.detected_hive_ids,
                "detected_yard": preprocessed.detected_yard,
                "canonical_agents": preprocessed.canonical_agents,
                "resolved_dates": preprocessed.resolved_dates,
                "dialogue_state": dialogue_state or {},
            },
            sort_keys=True,
        )

        # Call LLMClient (zero-network in mock mode; live OpenAI-compatible in live mode).
        raw_output: str | None = None
        try:
            raw_output, telemetry = self.llm_client.complete(
                system_prompt=_EXTRACTION_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                json_mode=True,
            )
        except LLMClientError:
            latency_ms = round((time.perf_counter() - start) * 1000.0, 3)
            fallback = _rule_assisted_extract(preprocessed, dialogue_state=dialogue_state)
            telemetry = TelemetryRecord(
                model_id=self.llm_client.model_id,
                mode=self.llm_client.mode,
                latency_ms=latency_ms,
                json_repaired=True,
            )
            return fallback, telemetry

        # In default mock mode (no custom responder injected), return rich deterministic extraction.
        has_custom_mock = getattr(self.llm_client, "_mock_responder", None) is not None
        if self.llm_client.mode == "mock" and not has_custom_mock:
            deterministic = _rule_assisted_extract(preprocessed, dialogue_state=dialogue_state)
            return deterministic, telemetry

        # Parse and repair raw LLM JSON response (live mode or custom mock responder).
        try:
            parsed, repaired = _parse_json_with_repair(raw_output)
        except ValueError:
            fallback = _rule_assisted_extract(preprocessed, dialogue_state=dialogue_state)
            repaired_telemetry = telemetry.model_copy(update={"json_repaired": True})
            return fallback, repaired_telemetry

        final_telemetry = (
            telemetry.model_copy(update={"json_repaired": True}) if repaired else telemetry
        )

        parsed_actions: list[ExtractedAction] = []
        raw_actions = parsed.get("actions")
        if isinstance(raw_actions, list):
            for entry in raw_actions:
                if isinstance(entry, dict) and isinstance(entry.get("intent"), str):
                    slots = entry.get("slots") if isinstance(entry.get("slots"), dict) else {}
                    parsed_actions.append(
                        ExtractedAction(intent=entry["intent"], slots=slots)
                    )
        elif isinstance(parsed.get("intent"), str):
            slots = parsed.get("slots") if isinstance(parsed.get("slots"), dict) else {}
            parsed_actions.append(ExtractedAction(intent=parsed["intent"], slots=slots))

        llm_missing = (
            [str(s) for s in parsed.get("missing_slots", []) if isinstance(s, str)]
            if isinstance(parsed.get("missing_slots"), list)
            else []
        )
        llm_reason = (
            parsed.get("clarification_reason")
            if isinstance(parsed.get("clarification_reason"), str)
            else None
        )
        llm_ambiguity = bool(parsed.get("ambiguity_flag", False))

        result = _finalize_result(
            parsed_actions,
            preprocessed=preprocessed,
            dialogue_state=dialogue_state,
            llm_ambiguity_flag=llm_ambiguity,
            llm_missing_slots=llm_missing,
            llm_clarification_reason=llm_reason,
        )
        return result, final_telemetry
