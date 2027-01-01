#!/usr/bin/env python3
"""Core JSONL write engine, schema validation, config storage, and amendment resolver.

Handles structured entry creation, validation against the Ghost Hours v1.0 public
contract, file locking (fcntl on POSIX, msvcrt on Windows), locked append, and
append-only amendment resolution.

Dependencies: Python 3.9+ (standard library only).
Copyright 2026 Dustin Pollock. Licensed under Apache 2.0.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import sys
import uuid

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

SCHEMA_VERSION = "1.0"
# Maps writer `source` strings to entry_class:
#   human     -- interactive human+agent working session
#   scheduler -- automated scheduled task or cron run
#   artifact  -- machine-derived record (default for unknown sources)
ENTRY_CLASS_MAP = {
    "agy-cli": "human",
    "claude-cli": "human",
    "codex-cli": "human",
    "grok-cli": "human",
    "buzz-stack": "human",
    "cli": "human",
    "manual": "human",
    "cron": "scheduler",
    "scheduler": "scheduler",
}
SESSION_TYPES = ("speed", "unlock", "methodology-note")
SUBTYPES = ("restoration", "bypass", "augmentation")
ENTRY_CLASSES = ("human", "scheduler", "artifact")
CONFIDENCE_LEVELS = ("low", "medium", "high", "review")
FWC_SOURCES = ("operator", "agent-blind", "eom-blind")
FWR_SOURCES = ("field-report", "manual", "migrated")

# Felt weight is the operator's own judgment, so rows dated from this day take no agent's
# score. The date keeps earlier delegated rows readable, exportable and correctable.
AGENT_FWC_SOURCES = ("agent-blind", "eom-blind")
OPERATOR_SCORES_ONLY_FROM = date(2026, 12, 26)
BLIND_SCORE_RE = re.compile(r"[1-9]|10")

MAX_DESC_LENGTH = 280
MAX_NOTE_LENGTH = 1000
MAX_ENTRY_BYTES = 3500
GH_REVIEW_THRESHOLD = 25

EXPORT_EXCLUDE_TAG = "exclude-export"
# An exclusion window covers rows from this source only: other tools' sessions on the
# same days were measured by the ordinary protocol and stay in exports and reports.
EXPORT_EXCLUDE_SOURCE = "infinitary"
EXCLUDE_WINDOW_RE = re.compile(r"exclude-window:(\d{4}-\d{2}-\d{2})\.\.(\d{4}-\d{2}-\d{2})")
ENTRY_DAY_RE = re.compile(
    r"([0-9]{4})-([0-9]{1,2})-([0-9]{1,2})"
    r"(?:[T ](?:[01][0-9]|2[0-3]):[0-5][0-9](?::[0-5][0-9](?:\.[0-9]+)?)?"
    r"(?:[Zz]|[+-](?:[01][0-9]|2[0-3]):?[0-5][0-9])?)?"
)

DEFAULT_LOG_DIR = Path.home() / ".ghost-hours"
DEFAULT_LOG_PATH = DEFAULT_LOG_DIR / "log.jsonl"
DEFAULT_CONFIG_PATH = DEFAULT_LOG_DIR / "config.json"


class GhostHoursError(Exception):
    """Base error for Ghost Hours write and validation operations."""


class ValidationError(GhostHoursError):
    """Raised when an entry violates the Ghost Hours v1.0 public contract."""


class WriteError(GhostHoursError):
    """Raised when appending an entry to disk fails."""


def _default_dir() -> Path:
    return Path.home() / ".ghost-hours"


def _default_config_path() -> Path:
    return _default_dir() / "config.json"


def _default_log_path() -> Path:
    return _default_dir() / "log.jsonl"


def resolve_log_path() -> Path:
    """Resolve active log path: GHOST_HOURS_LOG env > config log_path > ~/.ghost-hours/log.jsonl."""
    env_path = os.environ.get("GHOST_HOURS_LOG")
    if env_path:
        return Path(env_path).expanduser()

    cfg_path = _default_config_path()
    if cfg_path.exists():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(cfg, dict) and cfg.get("log_path"):
                return Path(cfg["log_path"]).expanduser()
        except (OSError, json.JSONDecodeError):
            pass
    return _default_log_path()


def ensure_directory(path=None) -> None:
    """Create the target directory with 0o700 permissions and enforce 0o700 if drifted."""
    target = Path(path) if path is not None else _default_dir()
    if not target.exists():
        target.mkdir(parents=True, mode=0o700)
        return
    if sys.platform != "win32":
        mode = target.stat().st_mode & 0o777
        if mode != 0o700:
            print(
                f"WARNING: {target} has permissions {oct(mode)}, expected 0o700. Fixing.",
                file=sys.stderr,
            )
            target.chmod(0o700)


def check_file_permissions(filepath) -> None:
    """Warn on stderr if an existing log file does not have 0o600 permissions."""
    if sys.platform == "win32":
        return
    target = Path(filepath)
    if target.exists():
        mode = target.stat().st_mode & 0o777
        if mode != 0o600:
            print(
                f"WARNING: {target} has permissions {oct(mode)}, expected 0o600.",
                file=sys.stderr,
            )


def generate_session_id() -> str:
    return str(uuid.uuid4())


def generate_participant_id() -> str:
    return str(uuid.uuid4())


def sanitize_recovery_tag(event_label):
    """Turn an event label into a safe lowercase `<slug>-recovery` tag (<= 50 chars)."""
    if not event_label:
        return None
    cleaned = "".join(
        ch for ch in event_label.lower().strip().replace(" ", "-")
        if ch.isalnum() or ch == "-"
    ).strip("-")
    if not cleaned:
        return None
    return f"{cleaned}-recovery"[:50]


def calculate_backlog_weight(backlog_months):
    """Compute sub-linear backlog weight BW = sqrt(BM / 12), rounded to 4 decimals."""
    if not backlog_months or backlog_months <= 0:
        return 0
    return round(math.sqrt(float(backlog_months) / 12.0), 4)


def needs_review(human_mins: int, gh_mins: int) -> bool:
    return gh_mins / max(human_mins, 1) > GH_REVIEW_THRESHOLD


def _validate_score(value, label: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or not (1 <= value <= 10):
        raise ValidationError(f"{label} must be an integer 1-10, got {value!r}")


def _validate_confidence(value) -> None:
    if value is not None and value not in CONFIDENCE_LEVELS:
        raise ValidationError(f"Invalid gh_confidence. Must be one of {CONFIDENCE_LEVELS}.")


def validate_session_entry(entry: dict) -> None:
    """Validate a session entry dict against the public Ghost Hours v1.0 contract."""
    required = (
        "session_id",
        "ts",
        "date",
        "type",
        "entry_class",
        "human_mins",
        "gh_mins",
        "desc",
        "source",
        "schema_version",
    )
    for field in required:
        if field not in entry:
            raise ValidationError(f"Missing required field: {field}")

    entry_type = entry["type"]
    if entry_type not in SESSION_TYPES:
        raise ValidationError(f"Invalid type. Must be one of {SESSION_TYPES}.")

    if entry.get("entry_class") not in ENTRY_CLASSES:
        raise ValidationError(f"Invalid entry_class: {entry.get('entry_class')}")

    for minutes_field in ("human_mins", "gh_mins"):
        val = entry.get(minutes_field)
        if isinstance(val, bool) or not isinstance(val, int) or val < 0:
            raise ValidationError(f"{minutes_field} must be a non-negative integer, got {val!r}")

    subtype = entry.get("subtype")
    if subtype and entry_type != "unlock":
        raise ValidationError("subtype is only valid when type is 'unlock'.")
    if entry_type == "unlock" and not subtype:
        raise ValidationError("unlock entries require a subtype (restoration|bypass|augmentation).")
    if subtype and subtype not in SUBTYPES:
        raise ValidationError(f"Invalid subtype. Must be one of {SUBTYPES}.")

    fwc_source = entry.get("fwc_source")
    if fwc_source is not None and fwc_source not in FWC_SOURCES:
        raise ValidationError(f"Invalid fwc_source. Must be one of {FWC_SOURCES}.")

    if entry.get("fwc") is not None:
        _validate_score(entry["fwc"], "FW-C")

    if entry.get("fwc_eom") is not None:
        _validate_score(entry["fwc_eom"], "fwc_eom")

    desc = entry.get("desc", "")
    if not isinstance(desc, str):
        raise ValidationError("desc must be a string.")
    if len(desc) > MAX_DESC_LENGTH:
        raise ValidationError(
            f"desc exceeds {MAX_DESC_LENGTH} chars ({len(desc)}). Shorten it."
        )

    note = entry.get("note")
    if note is not None:
        if not isinstance(note, str):
            raise ValidationError("note must be a string.")
        if len(note) > MAX_NOTE_LENGTH:
            raise ValidationError(
                f"note exceeds {MAX_NOTE_LENGTH} chars ({len(note)}). Shorten it."
            )

    _validate_confidence(entry.get("gh_confidence"))

    if entry.get("backlog_months") is not None:
        bm = entry["backlog_months"]
        if isinstance(bm, bool) or not isinstance(bm, (int, float)) or bm < 0:
            raise ValidationError(f"backlog_months must be >= 0, got {bm!r}")

    if entry.get("tags") is not None:
        tags = entry["tags"]
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            raise ValidationError("tags must be a list of strings.")


def read_blind_score(score_file) -> int:
    """Read the agent's silent FW-C (1-10) from a private file.

    Errors name neither the content nor the path: a score passed where the path belongs
    would otherwise be printed before retro.
    """
    try:
        text = Path(score_file).expanduser().read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise ValidationError(f"Cannot read the blind score file: {exc.strerror}") from None
    except UnicodeDecodeError:
        text = ""
    if not BLIND_SCORE_RE.fullmatch(text):
        raise ValidationError("The blind score file must hold one integer from 1 to 10 and nothing else")
    return int(text)


def refuse_agent_score(row: dict) -> None:
    """Refuse an agent-supplied FW-C unless the row's day is before OPERATOR_SCORES_ONLY_FROM."""
    if row.get("fwc_source") not in AGENT_FWC_SOURCES:
        return
    day = entry_day(row)
    # A date that cannot be read is no proof of an earlier day, so it is refused too.
    if day is None or day >= OPERATOR_SCORES_ONLY_FROM:
        raise ValidationError(
            f"Nothing logged: from {OPERATOR_SCORES_ONLY_FROM} Ghost Hours takes only the "
            "operator's own scores, and an agent supplied this FW-C. Ask the operator, "
            "or close the session without a row."
        )


def validate_retrospection_entry(entry: dict) -> None:
    """Validate a retrospection sidecar entry against the v1.0 contract."""
    required = ("ts", "type", "session_id", "fwr", "fwr_source", "source", "schema_version")
    for field in required:
        if field not in entry:
            raise ValidationError(f"Missing required field: {field}")
    if entry["type"] != "retrospection":
        raise ValidationError("Retrospection entry must have type 'retrospection'.")
    if entry["fwr_source"] not in FWR_SOURCES:
        raise ValidationError(f"Invalid fwr_source: {entry['fwr_source']}")
    _validate_score(entry["fwr"], "FW-R")
    fwr_note = entry.get("fwr_note")
    if fwr_note is not None:
        if not isinstance(fwr_note, str):
            raise ValidationError("fwr_note must be a string.")
        if len(fwr_note) > MAX_NOTE_LENGTH:
            raise ValidationError(
                f"fwr_note exceeds {MAX_NOTE_LENGTH} chars ({len(fwr_note)}). Shorten it."
            )


def validate_amendment_entry(entry: dict) -> None:
    """Validate an amendment sidecar entry structure."""
    required = ("ts", "type", "session_id", "changes", "source", "schema_version")
    for field in required:
        if field not in entry:
            raise ValidationError(f"Missing required field: {field}")
    if entry["type"] != "amendment":
        raise ValidationError("Amendment entry must have type 'amendment'.")
    if not isinstance(entry["changes"], dict) or not entry["changes"]:
        raise ValidationError("Amendment must contain a non-empty 'changes' dict.")


def complete_amendment_changes(target: dict, changes: dict) -> dict:
    """Return changes plus the fields a new session row would have derived from the same values."""
    completed = dict(changes)
    if completed.get("fwc") is not None:
        completed.setdefault("fwc_source", "operator")
    # Before "review" can replace it, so a mistyped confidence is refused at any ratio.
    _validate_confidence(completed.get("gh_confidence"))
    # Untouched rows older than the review rule keep their confidence when only their text changes.
    if {"human_mins", "gh_mins", "gh_confidence"} & completed.keys():
        merged = {**target, **completed}
        if needs_review(merged.get("human_mins") or 0, merged.get("gh_mins") or 0):
            completed["gh_confidence"] = "review"
    return completed


def validate_amendment_changes(target: dict, changes: dict) -> None:
    """Validate proposed amendment changes against the resolved target session row."""
    if not isinstance(changes, dict) or not changes:
        raise ValidationError("Amendment must contain a non-empty 'changes' dict.")
    allowed_fields = {
        "type",
        "subtype",
        "human_mins",
        "gh_mins",
        "gh_confidence",
        "desc",
        "tags",
        "backlog_months",
        "backlog_weight",
        "fwc",
        "fwc_source",
        "fwc_eom",
        "note",
        "project",
        "seat",
    }
    unknown = sorted(set(changes.keys()) - allowed_fields)
    if unknown:
        raise ValidationError(f"Unsupported amendment field(s): {', '.join(unknown)}")

    merged = dict(target)
    merged.update(changes)
    # Changing an unlock session to speed/methodology-note clears subtype unless set explicitly.
    if merged.get("type") != "unlock" and "subtype" not in changes:
        merged.pop("subtype", None)
    validate_session_entry(merged)
    refuse_agent_score(merged)


def refuse_after_retrospection(entry: dict, log_path: Path) -> None:
    """Refuse a second FW-R, or a changed FW-C or fwc_eom, once a session has its retrospection.

    Retro shows both earlier scores, so anything recorded after it is no longer blind.
    """
    entry_type = entry.get("type")
    changed = entry.get("changes") if entry_type == "amendment" else None
    changes_score = isinstance(changed, dict) and bool({"fwc", "fwc_eom"} & changed.keys())
    if entry_type != "retrospection" and not changes_score:
        return
    sid = entry.get("session_id")
    logged = _parse_log(log_path) if log_path.exists() else []
    if not any(row.get("type") == "retrospection" and row.get("session_id") == sid for row in logged):
        return
    if changes_score:
        raise ValidationError(
            "Nothing logged: this session already has a retrospection, which revealed its scores, "
            "so fwc and fwc_eom can no longer change."
        )
    raise ValidationError(
        "Nothing logged: this session already has a retrospection, and only the first one was blind."
    )


def _strip_private(value):
    """Drop the silent agent score and x-private* fields, which stay hidden until retro."""
    if isinstance(value, dict):
        return {
            key: _strip_private(item)
            for key, item in value.items()
            if key != "fwc_eom" and not key.startswith("x-private")
        }
    if isinstance(value, list):
        return [_strip_private(item) for item in value]
    return value


def _lock_and_append(filepath: Path, entry: dict) -> None:
    """Acquire an exclusive file lock, append one JSONL line, flush, and set 0o600."""
    json_line = json.dumps(entry, ensure_ascii=False)
    target = Path(filepath)
    line_bytes = (json_line + "\n").encode("utf-8")
    if len(line_bytes) > MAX_ENTRY_BYTES:
        print(
            f"WARNING: Entry is {len(line_bytes)} bytes (>{MAX_ENTRY_BYTES}); "
            "relying on exclusive file lock for write safety.",
            file=sys.stderr,
        )

    try:
        if sys.platform == "win32":
            # msvcrt locks are mandatory, so the log cannot be read back while one is held.
            refuse_after_retrospection(entry, target)
            fd = os.open(str(target), os.O_WRONLY | os.O_APPEND | os.O_CREAT)
            try:
                msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
                os.write(fd, line_bytes)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            finally:
                os.close(fd)
        else:
            with open(target, "a", encoding="utf-8") as handle:
                # Before the write: failing after it would report a logged row as lost.
                target.chmod(0o600)
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                try:
                    # Under the lock, so two retrospections at once cannot both pass.
                    refuse_after_retrospection(entry, target)
                    handle.write(json_line + "\n")
                    handle.flush()
                finally:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except ValidationError:
        raise
    except Exception as exc:
        # Print failed entry to stderr so completed user answers can be recovered manually.
        print(
            "\n=== WRITE FAILED === Entry preserved below for manual recovery:",
            file=sys.stderr,
        )
        recoverable = _strip_private(entry)
        print(json.dumps(recoverable, ensure_ascii=False), file=sys.stderr)
        if recoverable != entry:
            print("(The silent agent score and private fields are left out of this copy.)", file=sys.stderr)
        print(f"=== Error: {exc} ===\n", file=sys.stderr)
        raise WriteError(f"Failed to append to {target}: {exc}") from exc


def build_session_entry(
    type_,
    human_mins,
    gh_mins,
    desc,
    source="claude-cli",
    subtype=None,
    gh_confidence=None,
    tags=None,
    backlog_months=None,
    fwc=None,
    note=None,
    project=None,
    fwc_eom=None,
    fwc_source=None,
    session_id=None,
    seat=None,
):
    """Build and validate a Ghost Hours v1.0 session entry dict."""
    now_utc = datetime.now(timezone.utc)
    # `date` records the local calendar day; `ts` records UTC. Do not derive `date` from `ts`.
    entry = {
        "session_id": session_id or generate_session_id(),
        "schema_version": SCHEMA_VERSION,
        "ts": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "date": datetime.now().strftime("%Y-%m-%d"),
        "type": type_,
        "entry_class": ENTRY_CLASS_MAP.get(source, "artifact"),
        "human_mins": int(human_mins),
        "gh_mins": int(gh_mins),
        "desc": desc,
        "source": source,
    }

    if seat:
        entry["seat"] = seat
    if subtype:
        entry["subtype"] = subtype
    if gh_confidence:
        entry["gh_confidence"] = gh_confidence
    if tags:
        entry["tags"] = list(tags)
    if backlog_months is not None:
        bm = float(backlog_months)
        entry["backlog_months"] = bm
        entry["backlog_weight"] = calculate_backlog_weight(bm)
    if fwc is not None:
        entry["fwc"] = int(fwc)
        entry["fwc_source"] = fwc_source or "operator"
    if fwc_eom is not None:
        # Historical field name kept for dataset compatibility; stores blind agent FW-C.
        entry["fwc_eom"] = int(fwc_eom)
    if note:
        entry["note"] = note
    if project:
        entry["project"] = project

    # Before "review" can replace it, so a mistyped confidence is refused at any ratio.
    _validate_confidence(entry.get("gh_confidence"))
    if needs_review(int(human_mins), int(gh_mins)):
        entry["gh_confidence"] = "review"

    validate_session_entry(entry)
    return entry


def build_retrospection_entry(
    session_id,
    fwr,
    source="claude-cli",
    fwr_source="manual",
    fwr_note=None,
):
    """Build and validate a retrospection entry keyed by session_id."""
    entry = {
        "type": "retrospection",
        "schema_version": SCHEMA_VERSION,
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "session_id": session_id,
        "fwr": int(fwr),
        "fwr_source": fwr_source,
        "source": source,
    }
    if fwr_note:
        entry["fwr_note"] = fwr_note
    validate_retrospection_entry(entry)
    return entry


def build_amendment_entry(session_id, changes, source="claude-cli"):
    """Build and validate an append-only amendment entry."""
    entry = {
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "type": "amendment",
        "session_id": session_id,
        "changes": dict(changes),
        "source": source,
        "schema_version": SCHEMA_VERSION,
    }
    validate_amendment_entry(entry)
    return entry


def log_entry(entry: dict, log_path=None) -> dict:
    """Serialize and append one entry under an exclusive lock."""
    refuse_agent_score(entry)
    target = Path(log_path) if log_path is not None else resolve_log_path()
    ensure_directory(target.parent)
    check_file_permissions(target)
    _lock_and_append(target, entry)
    return entry


def read_log(log_path=None) -> list[dict]:
    """Read all valid JSONL entries, warning on stderr and skipping malformed lines."""
    target = Path(log_path) if log_path is not None else resolve_log_path()
    if not target.exists():
        return []
    return _parse_log(target, warn=True)


def _parse_log(target: Path, warn: bool = False) -> list[dict]:
    entries: list[dict] = []
    with open(target, "r", encoding="utf-8") as handle:
        for line_num, raw_line in enumerate(handle, 1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                entries.append(json.loads(stripped))
            except json.JSONDecodeError:
                if warn:
                    print(f"WARNING: Malformed JSON on line {line_num}, skipping.", file=sys.stderr)
    return entries


def apply_amendments(entries: list[dict]) -> list[dict]:
    """Apply amendments to unique speed/unlock targets, keeping shared-id rows distinct."""
    targets_by_sid: dict[str, list[dict]] = {}
    amendments: list[dict] = []
    resolved: list[dict] = []

    for item in entries:
        item_type = item.get("type")
        if item_type == "amendment":
            amendments.append(item)
        elif item_type in ("speed", "unlock"):
            row = dict(item)
            sid = row.get("session_id")
            if sid:
                targets_by_sid.setdefault(sid, []).append(row)
            resolved.append(row)
        else:
            resolved.append(item)

    for amendment in amendments:
        sid = amendment.get("session_id")
        targets = targets_by_sid.get(sid)
        if not targets:
            continue
        if len(targets) != 1:
            print(
                f"WARNING: Skipping amendment for shared session_id '{sid}' "
                f"({len(targets)} matching speed/unlock rows).",
                file=sys.stderr,
            )
            continue
        target = targets[0]
        changes = amendment.get("changes", {})
        for field, value in changes.items():
            target[field] = value
        if target.get("type") != "unlock" and "subtype" not in changes:
            target.pop("subtype", None)

    return resolved


def _parse_iso_day(value) -> date | None:
    """Parse an ISO-ordered date or datetime (with or without zero padding) into a date."""
    if not isinstance(value, str):
        return None
    match = ENTRY_DAY_RE.fullmatch(value.strip())
    if not match:
        return None
    try:
        return date(int(match[1]), int(match[2]), int(match[3]))
    except ValueError:
        return None


def _raw_entry_day(entry: dict):
    raw_date = entry.get("date")
    # Fall back to ts only when date is missing or blank, never to mask a corrupt date.
    if raw_date is None or (isinstance(raw_date, str) and not raw_date.strip()):
        return entry.get("ts")
    return raw_date


def entry_day(entry: dict) -> date | None:
    """Return an entry's calendar day from date, falling back to ts only when date is blank."""
    return _parse_iso_day(_raw_entry_day(entry))


def _export_exclusion_windows(entries: list[dict]) -> list[tuple[date, date]]:
    """Return inclusive (start, end) date windows from methodology notes tagged exclude-export.

    Raises ValidationError on a window it cannot read, so a mistyped tag stops an export
    instead of publishing the rows it was meant to hold back.
    """
    windows: list[tuple[date, date]] = []
    for note in entries:
        tags = note.get("tags") or []
        if note.get("type") != "methodology-note" or EXPORT_EXCLUDE_TAG not in tags:
            continue
        window_tags = [tag for tag in tags if tag.startswith("exclude-window:")]
        if not window_tags:
            raise ValidationError(
                f"Methodology note {note.get('session_id')} is tagged {EXPORT_EXCLUDE_TAG} "
                "but has no exclude-window:YYYY-MM-DD..YYYY-MM-DD tag."
            )
        for tag in window_tags:
            match = EXCLUDE_WINDOW_RE.fullmatch(tag)
            try:
                if not match:
                    raise ValueError
                start_day = date.fromisoformat(match[1])
                end_day = date.fromisoformat(match[2])
                if start_day > end_day:
                    raise ValueError
            except ValueError:
                raise ValidationError(
                    f"Methodology note {note.get('session_id')} has an unreadable tag {tag!r}; "
                    "expected exclude-window:YYYY-MM-DD..YYYY-MM-DD with the earlier date first."
                ) from None
            windows.append((start_day, end_day))
    return windows


def split_export_excluded(entries: list[dict]) -> tuple[list[dict], list[dict]]:
    """Split resolved entries into (kept entries, sessions excluded from exports and reports).

    Retrospections of an excluded session are left out of both lists: exported alone, they
    would publish a score for a session the export leaves out.
    """
    windows = _export_exclusion_windows(entries)
    if not windows:
        return list(entries), []

    kept: list[dict] = []
    excluded: list[dict] = []
    for item in entries:
        in_window = False
        if (
            item.get("type") in ("speed", "unlock")
            and item.get("source") == EXPORT_EXCLUDE_SOURCE
        ):
            day = entry_day(item)
            if day is None:
                raise ValidationError(
                    f"Session {item.get('session_id')} has an unreadable date {_raw_entry_day(item)!r}; "
                    "cannot evaluate exclude-export window."
                )
            in_window = any(start <= day <= end for start, end in windows)
        (excluded if in_window else kept).append(item)

    excluded_ids = {item.get("session_id") for item in excluded}
    kept = [
        item for item in kept
        if item.get("type") != "retrospection" or item.get("session_id") not in excluded_ids
    ]
    return kept, excluded


def sessions_awaiting_retrospection(entries: list[dict]) -> list[dict]:
    """Return resolved operator-scored sessions with no retrospection, outside exclusion windows."""
    kept, _ = split_export_excluded(apply_amendments(entries))
    done = {row.get("session_id") for row in kept if row.get("type") == "retrospection"}
    return [
        row for row in kept
        if row.get("type") in ("speed", "unlock")
        and row.get("fwc") is not None
        and row.get("fwc_source") == "operator"
        and row.get("session_id") not in done
    ]


def load_config(config_path=None, persist: bool = False) -> dict:
    """Load config.json, or build defaults (optionally persisting a new participant_id)."""
    target = Path(config_path) if config_path is not None else _default_config_path()
    if target.exists():
        config = json.loads(target.read_text(encoding="utf-8"))
        if persist and not config.get("participant_id"):
            config["participant_id"] = generate_participant_id()
            save_config(config, target)
        return config

    config = {
        "log_path": str(_default_log_path()),
        "participant_id": generate_participant_id(),
        "share_reminder": None,
        "sessions_logged": 0,
        "event_label": None,
        "recovery_tag": None,
        "event_label_asked": False,
        "schema_version": SCHEMA_VERSION,
        "setup_date": datetime.now().strftime("%Y-%m-%d"),
    }
    if persist:
        save_config(config, target)
    return config


def save_config(config: dict, config_path=None) -> None:
    """Save config.json with 0o700 parent directory and 0o600 file permissions."""
    target = Path(config_path) if config_path is not None else _default_config_path()
    ensure_directory(target.parent)
    target.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if sys.platform != "win32":
        target.chmod(0o600)


def increment_session_count(config_path=None) -> int | None:
    """Increment advisory sessions_logged counter in config.json, or warn and return None.

    Runs after the row is in the log: raising here would make a caller retry and log it twice.
    """
    try:
        config = load_config(config_path)
        config["sessions_logged"] = config.get("sessions_logged", 0) + 1
        save_config(config, config_path)
    except (OSError, ValueError, TypeError, AttributeError):
        print(
            "WARNING: The session is logged, but config.json could not be read or updated, so "
            "sessions_logged did not change. Fix config.json; do not log the session again.",
            file=sys.stderr,
        )
        return None
    return config["sessions_logged"]


if __name__ == "__main__":
    print("ghost_hours_writer.py -- Ghost Hours core write engine")
    print(f"Schema version: {SCHEMA_VERSION}")
    print(f"Log path: {resolve_log_path()}")
    print(f"Platform: {sys.platform}")
    print(f"Locking: {'msvcrt' if sys.platform == 'win32' else 'fcntl'}")
