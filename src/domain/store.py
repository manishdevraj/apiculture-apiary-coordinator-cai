"""Thread-safe JSON persistence layer for Group 58 ApiGuard domain data (Member 3).

Provides atomic temp-file writes protected by a re-entrant lock over:
- `data/hives.json`
- `data/treatments.json`
- `data/rules.json`
"""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = REPO_ROOT / "data"

_SHORT_HIVE_RE = re.compile(r"^(?:hive\s*#?\s*|h[\s\-_#]*)(\d{2,4})$", flags=re.IGNORECASE)
_YARD_ALIASES: dict[str, str] = {
    "ny": "North Yard",
    "north yard": "North Yard",
    "apiary-north-01": "North Yard",
    "sy": "South Yard",
    "south yard": "South Yard",
    "apiary-south-02": "South Yard",
    "ey": "East Yard",
    "east yard": "East Yard",
    "apiary-east-03": "East Yard",
}


def normalize_hive_id(raw_hive_id: str | None) -> str:
    """Normalize shorthand hive identifiers (e.g. 'h104', 'hive 104') to canonical form."""
    if not isinstance(raw_hive_id, str):
        return ""
    cleaned = raw_hive_id.strip()
    if not cleaned:
        return ""
    match = _SHORT_HIVE_RE.match(cleaned)
    if match:
        return f"H-{match.group(1)}"
    return cleaned.upper()


def normalize_yard_name(raw_yard: str | None) -> str | None:
    """Normalize yard/apiary aliases ('NY', 'North Yard', 'APIARY-NORTH-01') to yard name."""
    if not isinstance(raw_yard, str) or not raw_yard.strip():
        return None
    cleaned = raw_yard.strip()
    return _YARD_ALIASES.get(cleaned.lower(), cleaned)


def _resolve_path(raw_path: str | Path, *, default_path: Path) -> Path:
    text = str(raw_path).strip() if raw_path is not None else ""
    if not text:
        return default_path
    candidate = Path(text)
    return candidate if candidate.is_absolute() else (REPO_ROOT / candidate)


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _normalize_hive_record(record: dict[str, Any]) -> dict[str, Any]:
    """Ensure compatibility aliases (`honey_supers_on`, `varroa_mite_count`, `observations`) stay aligned."""
    hive = copy.deepcopy(record)
    super_installed = bool(
        hive.get("honey_super_installed", hive.get("honey_supers_on", False))
    )
    hive["honey_super_installed"] = super_installed
    hive["honey_supers_on"] = super_installed
    if "varroa_per_100" in hive and "varroa_mite_count" not in hive:
        hive["varroa_mite_count"] = hive["varroa_per_100"]
    hive.setdefault("observations", [])
    hive.setdefault("work_orders", [])
    return hive


class DomainStore:
    """Thread-safe, atomically-persisted JSON store for hives, treatments, and domain rules."""

    def __init__(
        self,
        *,
        hives_path: str | Path | None = None,
        treatments_path: str | Path | None = None,
        rules_path: str | Path | None = None,
        load_env: bool = True,
    ) -> None:
        if load_env:
            load_dotenv(dotenv_path=REPO_ROOT / ".env", override=False)

        self.hives_path = _resolve_path(
            hives_path if hives_path is not None else os.getenv("HIVES_JSON_PATH", ""),
            default_path=DEFAULT_DATA_DIR / "hives.json",
        )
        self.treatments_path = _resolve_path(
            treatments_path
            if treatments_path is not None
            else os.getenv("TREATMENTS_JSON_PATH", ""),
            default_path=DEFAULT_DATA_DIR / "treatments.json",
        )
        self.rules_path = _resolve_path(
            rules_path if rules_path is not None else os.getenv("RULES_JSON_PATH", ""),
            default_path=DEFAULT_DATA_DIR / "rules.json",
        )
        self._lock = threading.RLock()

    @classmethod
    def from_state_path(cls, state_path: str | Path) -> DomainStore:
        """Create a store co-located with `state_path`, seeding isolated copies if needed."""
        resolved = Path(state_path)
        target_dir = resolved if resolved.is_dir() else resolved.parent
        target_dir.mkdir(parents=True, exist_ok=True)

        paths: dict[str, Path] = {}
        for key, filename in (
            ("hives_path", "hives.json"),
            ("treatments_path", "treatments.json"),
            ("rules_path", "rules.json"),
        ):
            dest = target_dir / filename
            if not dest.exists():
                source = DEFAULT_DATA_DIR / filename
                if source.exists():
                    shutil.copy2(source, dest)
            paths[key] = dest

        return cls(
            hives_path=paths["hives_path"],
            treatments_path=paths["treatments_path"],
            rules_path=paths["rules_path"],
            load_env=False,
        )

    # ------------------------------------------------------------------
    # Low-level atomic JSON helpers
    # ------------------------------------------------------------------

    def _read_json(self, path: Path, *, default: Any) -> Any:
        if not path.exists():
            return copy.deepcopy(default)
        try:
            with path.open("r", encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Failed to read domain JSON store at {path}: {exc}") from exc

    def _write_json_atomic(self, path: Path, payload: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=str(path.parent),
                prefix=f".{path.stem}_",
                suffix=".tmp",
                delete=False,
            ) as tmp_file:
                tmp_path = tmp_file.name
                json.dump(payload, tmp_file, indent=2, ensure_ascii=False)
                tmp_file.write("\n")
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            os.replace(tmp_path, path)
        except OSError as exc:
            if tmp_path and os.path.exists(tmp_path):
                os.unlink(tmp_path)
            raise RuntimeError(f"Failed to atomically write domain JSON store at {path}: {exc}") from exc

    # ------------------------------------------------------------------
    # Read helpers
    # ------------------------------------------------------------------

    def load_rules(self) -> dict[str, Any]:
        """Return parsed apiculture rules from `rules.json`."""
        with self._lock:
            raw = self._read_json(self.rules_path, default={})
            return copy.deepcopy(raw) if isinstance(raw, dict) else {}

    def list_hives(
        self,
        *,
        yard: str | None = None,
        apiary_id: str | None = None,
        colony_strength: str | None = None,
    ) -> list[dict[str, Any]]:
        """List hives optionally filtered by yard, apiary_id, or colony_strength."""
        with self._lock:
            raw_hives = self._read_json(self.hives_path, default=[])
            if not isinstance(raw_hives, list):
                return []
            hives = [
                _normalize_hive_record(item)
                for item in raw_hives
                if isinstance(item, dict)
            ]

        target_yard = normalize_yard_name(yard) if yard else None
        target_apiary = apiary_id.strip().upper() if isinstance(apiary_id, str) and apiary_id.strip() else None
        target_apiary_yard = normalize_yard_name(apiary_id) if apiary_id else None
        target_strength = (
            colony_strength.strip().lower()
            if isinstance(colony_strength, str) and colony_strength.strip()
            else None
        )

        filtered: list[dict[str, Any]] = []
        for hive in hives:
            hive_yard = str(hive.get("yard", "")).strip()
            hive_apiary = str(hive.get("apiary_id", "")).strip().upper()
            if target_yard and hive_yard.lower() != target_yard.lower():
                continue
            if target_apiary:
                matches_apiary = hive_apiary == target_apiary or (
                    target_apiary_yard is not None
                    and hive_yard.lower() == target_apiary_yard.lower()
                )
                if not matches_apiary:
                    continue
            if target_strength and str(hive.get("colony_strength", "")).strip().lower() != target_strength:
                continue
            filtered.append(hive)
        return filtered

    def get_hive(self, hive_id: str) -> dict[str, Any] | None:
        """Return a deep copy of a single hive record or `None` if not found."""
        canonical = normalize_hive_id(hive_id)
        if not canonical:
            return None
        with self._lock:
            raw_hives = self._read_json(self.hives_path, default=[])
            if not isinstance(raw_hives, list):
                return None
            for item in raw_hives:
                if not isinstance(item, dict):
                    continue
                if normalize_hive_id(str(item.get("hive_id", ""))) == canonical:
                    return _normalize_hive_record(item)
        return None

    def list_treatments(
        self,
        *,
        hive_id: str | None = None,
        agent: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return historical treatment records filtered by optional `hive_id` and `agent`."""
        canonical_hive = normalize_hive_id(hive_id) if hive_id else None
        canonical_agent = agent.strip().lower() if isinstance(agent, str) and agent.strip() else None
        with self._lock:
            raw = self._read_json(self.treatments_path, default=[])
            if not isinstance(raw, list):
                return []
            results: list[dict[str, Any]] = []
            for item in raw:
                if not isinstance(item, dict):
                    continue
                if canonical_hive and normalize_hive_id(str(item.get("hive_id", ""))) != canonical_hive:
                    continue
                if canonical_agent and str(item.get("agent", "")).strip().lower() != canonical_agent:
                    continue
                results.append(copy.deepcopy(item))
            return results

    def get_latest_treatment(
        self,
        hive_id: str,
        agent: str | None = None,
    ) -> dict[str, Any] | None:
        """Return the most recent treatment record for `hive_id` (optionally scoped to `agent`)."""
        records = self.list_treatments(hive_id=hive_id, agent=agent)
        if not records:
            return None
        records.sort(
            key=lambda rec: (
                str(rec.get("applied_date", "")),
                str(rec.get("treatment_id", "")),
            )
        )
        return records[-1]

    # ------------------------------------------------------------------
    # Atomic write helpers
    # ------------------------------------------------------------------

    def append_inspection(
        self,
        hive_id: str,
        observation: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Append a timestamped inspection observation to a hive record in `hives.json`."""
        canonical = normalize_hive_id(hive_id)
        if not canonical:
            return None
        with self._lock:
            raw_hives = self._read_json(self.hives_path, default=[])
            if not isinstance(raw_hives, list):
                return None

            target_idx: int | None = None
            for idx, item in enumerate(raw_hives):
                if isinstance(item, dict) and normalize_hive_id(str(item.get("hive_id", ""))) == canonical:
                    target_idx = idx
                    break
            if target_idx is None:
                return None

            hive = _normalize_hive_record(raw_hives[target_idx])
            entry = copy.deepcopy(observation)
            entry.setdefault("recorded_at_utc", _utc_now_iso())

            observations = list(hive.get("observations", []))
            observations.append(entry)
            hive["observations"] = observations

            if entry.get("inspection_date"):
                hive["last_inspection_date"] = str(entry["inspection_date"])
            if entry.get("queen_status") is not None:
                hive["queen_status"] = str(entry["queen_status"]).upper()
            if entry.get("brood_pattern") is not None:
                hive["brood_pattern"] = str(entry["brood_pattern"]).upper()
            if entry.get("brood_frames") is not None:
                hive["brood_frames"] = int(entry["brood_frames"])
            if entry.get("varroa_per_100") is not None:
                hive["varroa_per_100"] = float(entry["varroa_per_100"])
                hive["varroa_mite_count"] = float(entry["varroa_per_100"])
            if entry.get("honey_super_installed") is not None:
                flag = bool(entry["honey_super_installed"])
                hive["honey_super_installed"] = flag
                hive["honey_supers_on"] = flag

            raw_hives[target_idx] = hive
            self._write_json_atomic(self.hives_path, raw_hives)
            return copy.deepcopy(hive)

    def append_treatment(
        self,
        hive_id: str,
        agent: str,
        applied_date: str,
        *,
        status: str = "COMPLETED",
        notes: str | None = None,
    ) -> dict[str, Any] | None:
        """Append a validated treatment record to `treatments.json` for an existing hive."""
        canonical = normalize_hive_id(hive_id)
        if not canonical:
            return None
        with self._lock:
            if self.get_hive(canonical) is None:
                return None
            raw_treatments = self._read_json(self.treatments_path, default=[])
            if not isinstance(raw_treatments, list):
                raw_treatments = []

            existing_for_hive = sum(
                1
                for item in raw_treatments
                if isinstance(item, dict)
                and normalize_hive_id(str(item.get("hive_id", ""))) == canonical
            )
            hive_suffix = canonical.replace("H-", "").replace("HIVE-", "")
            treatment_id = f"TRT-{hive_suffix}-{existing_for_hive + 1:02d}"

            record: dict[str, Any] = {
                "treatment_id": treatment_id,
                "hive_id": canonical,
                "agent": agent.strip().lower(),
                "applied_date": str(applied_date),
                "status": status.strip().upper(),
                "recorded_at_utc": _utc_now_iso(),
            }
            if notes:
                record["notes"] = notes

            raw_treatments.append(record)
            self._write_json_atomic(self.treatments_path, raw_treatments)
            return copy.deepcopy(record)

    def append_work_order(
        self,
        hive_id: str,
        action: str,
        *,
        status: str = "SIMULATED",
        scheduled_date: str | None = None,
        notes: str | None = None,
        apiary_lead_approved: bool = False,
    ) -> dict[str, Any] | None:
        """Append a work-order ticket to a hive's `work_orders` list in `hives.json`."""
        canonical = normalize_hive_id(hive_id)
        if not canonical:
            return None
        with self._lock:
            raw_hives = self._read_json(self.hives_path, default=[])
            if not isinstance(raw_hives, list):
                return None

            target_idx: int | None = None
            for idx, item in enumerate(raw_hives):
                if isinstance(item, dict) and normalize_hive_id(str(item.get("hive_id", ""))) == canonical:
                    target_idx = idx
                    break
            if target_idx is None:
                return None

            hive = _normalize_hive_record(raw_hives[target_idx])
            work_orders = list(hive.get("work_orders", []))
            hive_suffix = canonical.replace("H-", "").replace("HIVE-", "")
            ticket: dict[str, Any] = {
                "ticket_id": f"WO-{hive_suffix}-{len(work_orders) + 1:02d}",
                "hive_id": canonical,
                "action": action.strip().upper(),
                "status": status.strip().upper(),
                "apiary_lead_approved": bool(apiary_lead_approved),
                "created_at_utc": _utc_now_iso(),
            }
            if scheduled_date:
                ticket["scheduled_date"] = str(scheduled_date)
            if notes:
                ticket["notes"] = notes

            work_orders.append(ticket)
            hive["work_orders"] = work_orders
            raw_hives[target_idx] = hive
            self._write_json_atomic(self.hives_path, raw_hives)
            return copy.deepcopy(ticket)
