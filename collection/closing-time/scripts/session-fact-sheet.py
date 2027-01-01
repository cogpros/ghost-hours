#!/usr/bin/env python3
"""Extract a mechanical session fact sheet from Claude Code, Grok Build, agy CLI, or Codex transcripts.

Usage:
    session-fact-sheet.py <session.jsonl>
    session-fact-sheet.py            # auto-pick Claude Code session (or most recent)
    session-fact-sheet.py --print-session-id
    session-fact-sheet.py --runtime agy|claude|grok|codex --session-id ID --transcript PATH [--seat LABEL] --json

Explicit runtime binding verifies native session identity and timezone-aware
conversational timestamps; it never falls back to another session.

Dependencies: Python 3.10+ (standard library only).
Copyright 2026 Dustin Pollock. Licensed under Apache 2.0.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
import json
import os
from pathlib import Path
import re
import sys

AUGMENTATION_SKILLS = {
    s.strip()
    for s in os.environ.get("CLOSING_TIME_AUGMENTATION_SKILLS", "").split(",")
    if s.strip()
}

IDLE_THRESHOLD_MIN = 15

CODEX_SESSION_ID_RE = re.compile(
    r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$",
    re.IGNORECASE,
)

CODEX_TOOL_NAMES = {
    "apply_patch": "Edit",
    "exec_command": "Bash",
    "read_mcp_resource": "Read",
    "view_image": "Read",
    "web__run": "Web",
}

AGY_TOOL_NAMES = {
    "read_file": "Read",
    "write_file": "Write",
    "edit_file": "Edit",
    "run_command": "Bash",
    "search_web": "Web",
}

# Grok records written while the agent works inside a turn. Startup records are left out:
# a resumed CLI writes those before the next turn begins.
GROK_TURN_ACTIVITY = {"first_token", "loop_started", "phase_changed", "tool_completed"}

HOST_INJECTED_USER_PREFIXES = (
    "# AGENTS.md instructions for ",
    "<environment_context>",
)


def parse_ts(raw: str) -> datetime:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("empty timestamp")
    normalized = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
    return datetime.fromisoformat(normalized)


def aware_ts(raw: object) -> bool:
    try:
        return parse_ts(raw).tzinfo is not None
    except ValueError:
        return False


def is_conversational(event: dict) -> bool:
    return event.get("type") in {"user", "assistant"} and isinstance(event.get("message"), dict)


def to_local(dt: datetime) -> datetime:
    return dt.astimezone()


def fmt_hhmm(dt: datetime) -> str:
    return dt.strftime("%H:%M")


def fmt_date(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %a")


def fmt_mins(mins: float) -> str:
    if mins < 1:
        return "<1m"
    total = int(mins)
    hours, rem = divmod(total, 60)
    return f"{hours}h {rem}m" if hours else f"{rem}m"


def session_id_from_path(path: Path) -> str:
    match = CODEX_SESSION_ID_RE.search(path.stem)
    return match.group(1) if match else path.stem


def _last_event_ts(path: Path) -> float:
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            handle.seek(max(0, size - 8192))
            tail = handle.read().decode("utf-8", errors="ignore")
        latest = 0.0
        for line in tail.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            ts = record.get("timestamp") or record.get("created_at")
            if not ts:
                continue
            try:
                epoch = parse_ts(ts).timestamp()
                if epoch > latest:
                    latest = epoch
            except ValueError:
                continue
        return latest
    except OSError:
        return 0.0


def project_dir() -> Path:
    root = Path.home() / ".claude" / "projects"  # commit-leak-scan: allow (generic Claude Code transcript dir)
    derived = root / os.getcwd().replace("/", "-")
    if derived.is_dir():
        return derived
    candidates = [d for d in root.glob("*") if d.is_dir()]
    if not candidates:
        sys.exit(f"No project dirs found under {root}")
    candidates.sort(key=lambda d: d.stat().st_mtime, reverse=True)
    return candidates[0]


def auto_pick_session() -> Path:
    proj = project_dir()
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "").strip()
    if sid:
        candidate = proj / f"{sid}.jsonl"
        if candidate.exists():
            return candidate
        sys.stderr.write(
            f"WARN: CLAUDE_CODE_SESSION_ID={sid} not found at {candidate}; "
            "falling back to most-recent heuristic.\n"
        )
    candidates = list(proj.glob("*.jsonl"))
    if not candidates:
        sys.exit(f"No session JSONL found in {proj}")
    if not sid:
        sys.stderr.write(
            "WARN: CLAUDE_CODE_SESSION_ID unset; guessing most-recent session by "
            "event timestamp -- verify INTENT before logging.\n"
        )
    candidates.sort(key=lambda p: (_last_event_ts(p), p.stat().st_mtime), reverse=True)
    return candidates[0]


def _codex_message_content(payload: dict) -> list[dict]:
    blocks: list[dict] = []
    for block in payload.get("content", []):
        if not isinstance(block, dict):
            continue
        if block.get("type") not in {"input_text", "output_text", "text"}:
            continue
        text = block.get("text", "")
        if text:
            blocks.append({"type": "text", "text": text})
    return blocks


def _codex_tool_uses(payload: dict) -> list[dict]:
    raw_input = payload.get("input", "")
    if not isinstance(raw_input, str):
        raw_input = ""
    nested = re.findall(r"\btools\.([A-Za-z0-9_]+)\s*\(", raw_input)
    names = nested or [payload.get("name", "?")]
    return [
        {"type": "tool_use", "name": CODEX_TOOL_NAMES.get(name, name), "input": {}}
        for name in names
    ]


def normalize_event(event: dict) -> dict:
    """Normalize Codex response_item / event_msg records into Claude-style events."""
    kind = event.get("type")
    if kind == "event_msg":
        return {
            "type": "assistant",
            "timestamp": event.get("timestamp"),
            "message": {"content": []},
        }
    if kind != "response_item":
        return event
    payload = event.get("payload", {})
    if not isinstance(payload, dict):
        return event
    ptype = payload.get("type")
    ts = event.get("timestamp")
    if ptype == "reasoning":
        return {"type": "assistant", "timestamp": ts, "message": {"content": []}}
    if ptype == "message" and payload.get("role") in {"user", "assistant", "developer"}:
        return {
            "type": payload.get("role"),
            "timestamp": ts,
            "message": {"content": _codex_message_content(payload)},
        }
    if ptype == "custom_tool_call":
        return {
            "type": "assistant",
            "timestamp": ts,
            "message": {"content": _codex_tool_uses(payload)},
        }
    if ptype == "custom_tool_call_output":
        return {
            "type": "user",
            "timestamp": ts,
            "message": {"content": [{"type": "tool_result"}]},
        }
    return event


def load_events(path: Path) -> list[dict]:
    events: list[dict] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            try:
                events.append(normalize_event(json.loads(line)))
            except json.JSONDecodeError:
                continue
    return events


def _is_host_injected_user_text(text: str) -> bool:
    stripped = text.lstrip()
    return any(stripped.startswith(prefix) for prefix in HOST_INJECTED_USER_PREFIXES)


def is_operator_message(event: dict) -> bool:
    if event.get("type") != "user":
        return False
    msg = event.get("message")
    if not isinstance(msg, dict):
        return False
    content = msg.get("content")
    if isinstance(content, str):
        return bool(content.strip()) and not _is_host_injected_user_text(content)
    if isinstance(content, list):
        return any(
            isinstance(block, dict)
            and block.get("type") == "text"
            and bool(block.get("text", "").strip())
            and not _is_host_injected_user_text(block.get("text", ""))
            for block in content
        )
    return False


def is_tool_result(event: dict) -> bool:
    if event.get("type") != "user":
        return False
    msg = event.get("message")
    if not isinstance(msg, dict):
        return False
    content = msg.get("content")
    return isinstance(content, list) and any(
        isinstance(block, dict) and block.get("type") == "tool_result" for block in content
    )


def operator_text(event: dict) -> str:
    msg = event.get("message", {})
    content = msg.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        for block in content:
            if (
                isinstance(block, dict)
                and block.get("type") == "text"
                and not _is_host_injected_user_text(block.get("text", ""))
            ):
                return block.get("text", "")
    return ""


def assistant_tool_uses(event: dict) -> list[dict]:
    msg = event.get("message")
    if not isinstance(msg, dict):
        return []
    content = msg.get("content", [])
    if not isinstance(content, list):
        return []
    return [block for block in content if isinstance(block, dict) and block.get("type") == "tool_use"]


def read_records(path: Path) -> list[dict]:
    """Read JSONL records, allowing only an incomplete final line during an active write."""
    lines = path.read_text(encoding="utf-8").splitlines()
    records: list[dict] = []
    for index, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            if index == len(lines) - 1:
                break
            raise ValueError(f"Malformed transcript record at line {index + 1}") from exc
        if not isinstance(record, dict):
            raise ValueError("Transcript records must be objects")
        records.append(record)
    return records


def interrupted_turn_end(ts: str) -> dict:
    """Close a turn that has no turn_ended, as Ctrl-C or a killed CLI can leave it.

    Ending it at its last recorded work keeps agent time out of the operator's wait.
    """
    return {"type": "assistant", "timestamp": ts, "message": {"content": []}}


def grok_events(path: Path, records: list[dict]) -> list[dict]:
    queries: list[str] = []
    for record in records:
        if record.get("type") != "user" or record.get("synthetic_reason"):
            continue
        content = record.get("content", "")
        if isinstance(content, list):
            content = "".join(b.get("text", "") for b in content if isinstance(b, dict))
        match = re.search(r"<user_query>(.*?)</user_query>", str(content), re.DOTALL)
        if match:
            queries.append(match.group(1).strip())

    native_events = read_records(path.with_name("events.jsonl"))
    starts = [e for e in native_events if e.get("type") == "turn_started"]
    if not queries or len(starts) != len(queries):
        raise ValueError("Grok query/turn counts differ; timing join unavailable")

    out: list[dict] = []
    query_index = 0
    active = False
    previous = None
    last_activity = None
    for event in native_events:
        kind = event.get("type")
        if active and kind in GROK_TURN_ACTIVITY and aware_ts(event.get("ts")):
            last_activity = event["ts"]
        if kind not in {"turn_started", "turn_ended", "tool_started", "tool_ended"}:
            continue
        ts = event.get("ts")
        if not ts:
            raise ValueError("Grok turn/tool timestamp unavailable")
        parsed = parse_ts(ts)
        if parsed.tzinfo is None or (previous is not None and parsed < previous):
            raise ValueError("Grok timestamps must be ordered and timezone aware")

        if kind == "turn_started":
            if active and last_activity and previous < parse_ts(last_activity) <= parsed:
                out.append(interrupted_turn_end(last_activity))
            active = True
            last_activity = None
            out.append({"type": "user", "timestamp": ts, "message": {"content": queries[query_index]}})
            query_index += 1
        else:
            if not active:
                raise ValueError("Grok turn/tool event outside a turn")
            content: list[dict] = []
            if kind == "tool_started":
                content.append({"type": "tool_use", "name": event.get("tool_name", "?"), "input": {}})
            out.append({"type": "assistant", "timestamp": ts, "message": {"content": content}})
            if kind == "turn_ended":
                active = False
        previous = parsed
    if active and last_activity and previous < parse_ts(last_activity):
        out.append(interrupted_turn_end(last_activity))
    return out


def _agy_session_id_matches(path: Path, session_id: str) -> bool:
    """Verify native Antigravity CLI transcript path matches session_id."""
    if path.name not in {"transcript.jsonl", "transcript_full.jsonl"}:
        return False
    if path.parent.name == session_id:
        return True
    if (
        len(path.parents) >= 3
        and path.parent.name == "logs"
        and path.parents[1].name == ".system_generated"
        and path.parents[2].name == session_id
    ):
        return True
    return False


def agy_events(records: list[dict]) -> list[dict]:
    """Normalize Antigravity (agy) CLI transcript.jsonl records with strict timing checks."""
    native = [r for r in records if r.get("type") in {"USER_INPUT", "PLANNER_RESPONSE"}]
    if not native:
        raise ValueError("Transcript is not an agy CLI transcript")

    out: list[dict] = []
    for record in records:
        kind = record.get("type")
        if kind == "USER_INPUT":
            source = record.get("source")
            if source is not None and source != "USER_EXPLICIT":
                continue
            ts = record.get("created_at")
            try:
                parsed = parse_ts(ts)
                if parsed.tzinfo is None:
                    raise ValueError("timezone missing")
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    "Conversational timestamp missing or invalid; mechanical timing unavailable"
                ) from exc
            content = record.get("content", "")
            if isinstance(content, list):
                content = "\n".join(
                    b.get("text", "") for b in content if isinstance(b, dict) and b.get("text")
                )
            out.append({"type": "user", "timestamp": ts, "message": {"content": str(content)}})
        elif kind == "PLANNER_RESPONSE":
            ts = record.get("created_at")
            try:
                parsed = parse_ts(ts)
                if parsed.tzinfo is None:
                    raise ValueError("timezone missing")
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    "Conversational timestamp missing or invalid; mechanical timing unavailable"
                ) from exc
            tool_uses: list[dict] = []
            for tc in record.get("tool_calls") or []:
                if not isinstance(tc, dict):
                    continue
                raw_name = str(tc.get("name", "?"))
                mapped_name = AGY_TOOL_NAMES.get(raw_name, raw_name)
                raw_args = tc.get("args") if isinstance(tc.get("args"), dict) else {}
                tool_input = dict(raw_args)
                if "Path" in tool_input and "file_path" not in tool_input:
                    tool_input["file_path"] = tool_input["Path"]
                tool_uses.append({"type": "tool_use", "name": mapped_name, "input": tool_input})
            out.append({"type": "assistant", "timestamp": ts, "message": {"content": tool_uses}})
        elif kind == "GENERIC":
            ts = record.get("created_at")
            if ts:
                try:
                    parsed = parse_ts(ts)
                    if parsed.tzinfo is not None:
                        out.append(
                            {
                                "type": "user",
                                "timestamp": ts,
                                "message": {"content": [{"type": "tool_result"}]},
                            }
                        )
                except ValueError:
                    pass
    return out


def bind_transcript(args: argparse.Namespace) -> tuple[Path, str, list[dict]]:
    """Bind an explicit runtime, session ID, and transcript path without fallback discovery."""
    if not args.session_id or not args.transcript:
        raise ValueError("--runtime requires --session-id and --transcript")
    path = Path(args.transcript).expanduser().resolve(strict=True)
    records = read_records(path)

    if args.runtime == "grok":
        if path.name != "chat_history.jsonl" or path.parent.name != args.session_id:
            raise ValueError("Grok transcript path does not match session ID")
        return path, args.session_id, grok_events(path, records)

    if args.runtime == "agy":
        if not _agy_session_id_matches(path, args.session_id):
            raise ValueError("agy transcript path does not match session ID")
        return path, args.session_id, agy_events(records)

    if session_id_from_path(path) != args.session_id:
        raise ValueError("Transcript filename does not match session ID")

    codex_meta = [e.get("payload", {}) for e in records if e.get("type") == "session_meta"]
    if args.runtime == "codex":
        if not codex_meta or any(e.get("id") != args.session_id for e in codex_meta):
            raise ValueError("Codex session metadata does not match runtime/session ID")
    else:
        if codex_meta or any(e.get("type") == "response_item" for e in records):
            raise ValueError("Transcript is not a Claude transcript")
        native = [
            e for e in records
            if e.get("type") in {"user", "assistant"} and isinstance(e.get("message"), dict)
        ]
        if not native or any(e.get("sessionId", args.session_id) != args.session_id for e in records):
            raise ValueError("Claude transcript does not match runtime/session ID")

    events = [normalize_event(e) for e in records]
    for event in events:
        if not is_conversational(event):
            continue
        try:
            parsed = parse_ts(event["timestamp"])
            if parsed.tzinfo is None:
                raise ValueError("timezone missing")
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise ValueError(
                "Conversational timestamp missing or invalid; mechanical timing unavailable"
            ) from exc
    return path, args.session_id, events


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?")
    parser.add_argument("--runtime", choices=("agy", "claude", "codex", "grok"))
    parser.add_argument("--session-id")
    parser.add_argument("--transcript")
    parser.add_argument("--seat")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--print-session-id", action="store_true")
    args = parser.parse_args()

    if args.runtime:
        if args.path:
            parser.error("Use --transcript with --runtime, not a positional path")
        try:
            path, session_id, events = bind_transcript(args)
        except (OSError, ValueError, TypeError) as exc:
            parser.error(str(exc))
    else:
        if args.session_id or args.transcript or args.seat or args.json:
            parser.error("Explicit binding and --json require --runtime")
        path = Path(args.path).expanduser() if args.path else auto_pick_session()
        if not path.is_file():
            parser.error(f"Not found: {path}")
        session_id = session_id_from_path(path)
        events = load_events(path)

    if args.print_session_id:
        print(session_id)
        return 0

    if not events:
        sys.exit(f"No events parsed from {path}")

    timestamps: list[tuple[datetime, dict]] = []
    for event in events:
        ts = event.get("timestamp")
        if ts:
            try:
                timestamps.append((parse_ts(ts), event))
            except ValueError:
                pass
    if not timestamps:
        sys.exit("No timestamped events.")

    # A time without a zone has no place among zoned ones. Side records drop out of the
    # timing; a message cannot, because its minutes would silently disappear.
    if any(ts.tzinfo is not None for ts, _ in timestamps):
        if any(ts.tzinfo is None and is_conversational(event) for ts, event in timestamps):
            sys.exit("Conversational timestamp has no timezone; mechanical timing unavailable")
        timestamps = [(ts, event) for ts, event in timestamps if ts.tzinfo is not None]

    timestamps.sort(key=lambda pair: pair[0])
    first_ts = timestamps[0][0]
    last_ts = timestamps[-1][0]
    wall_min = (last_ts - first_ts).total_seconds() / 60.0

    idle_gaps_min: list[float] = []
    human_gap_min = 0.0
    agent_gap_min = 0.0
    prev_ts = first_ts

    for ts, event in timestamps:
        gap = (ts - prev_ts).total_seconds() / 60.0
        if gap > IDLE_THRESHOLD_MIN:
            idle_gaps_min.append(gap)
        elif gap > 0:
            if is_operator_message(event):
                human_gap_min += gap
            elif event.get("type") == "assistant" or is_tool_result(event):
                agent_gap_min += gap
        prev_ts = ts

    human_total = human_gap_min
    hugr_total = human_total + agent_gap_min

    tool_names: Counter[str] = Counter()
    skill_invocations: list[str] = []
    files_created: set[str] = set()
    files_edited: set[str] = set()
    files_read: set[str] = set()

    for event in events:
        if event.get("type") != "assistant":
            continue
        for tool_use in assistant_tool_uses(event):
            name = tool_use.get("name", "?")
            tool_names[name] += 1
            inp = tool_use.get("input", {})
            if not isinstance(inp, dict):
                continue
            if name == "Skill":
                skill_invocations.append(inp.get("skill", "?"))
            elif name == "Write":
                fp = inp.get("file_path")
                if fp:
                    files_created.add(fp)
            elif name == "Edit":
                fp = inp.get("file_path")
                if fp:
                    files_edited.add(fp)
            elif name == "Read":
                fp = inp.get("file_path")
                if fp:
                    files_read.add(fp)

    files_unique = files_created | files_edited | files_read

    augmentation_seen = sorted(set(skill_invocations) & AUGMENTATION_SKILLS)
    if augmentation_seen:
        classification = "AUGMENTATION"
        class_reason = (
            "configured judgment-amplifier skills fired: "
            + ", ".join("/" + s for s in augmentation_seen)
        )
    else:
        classification = "SPEED-or-BYPASS  (operator pick)"
        class_reason = "no configured judgment-amplifier skills fired"

    intent_text = ""
    for _, event in timestamps:
        if is_operator_message(event):
            intent_text = operator_text(event).strip().split("\n")[0]
            break
    if len(intent_text) > 240:
        intent_text = intent_text[:237] + "..."

    first_loc = to_local(first_ts)
    last_loc = to_local(last_ts)

    out: list[str] = []
    emit = out.append
    emit("=" * 72)
    emit(
        f"SESSION FACT SHEET -- {fmt_date(first_loc)} {fmt_hhmm(first_loc)} -> "
        f"{fmt_date(last_loc)} {fmt_hhmm(last_loc)}"
    )
    emit(f"Session ID: {session_id}")
    emit("=" * 72)
    emit("")
    emit("INTENT  (auto, first user message)")
    emit(f"  > {intent_text}")
    emit("")
    emit("TIME")
    emit(f"  Wall-clock window:        {fmt_hhmm(first_loc)} -> {fmt_hhmm(last_loc)}  ({fmt_mins(wall_min)} raw)")
    if idle_gaps_min:
        gap_strs = ", ".join(fmt_mins(g) for g in idle_gaps_min)
        emit(
            f"  Idle gaps:                {len(idle_gaps_min)} gaps · {gap_strs} · "
            f"{fmt_mins(sum(idle_gaps_min))} total  (>{IDLE_THRESHOLD_MIN}m threshold)"
        )
    else:
        emit(f"  Idle gaps:                none  (>{IDLE_THRESHOLD_MIN}m threshold)")
    emit(f"  Human time (mechanical):    {fmt_mins(human_total)}   reading + deciding + typing  ->  edit if offline: _____")
    emit(f"  Agent time (mechanical):    {fmt_mins(agent_gap_min)}   processing + tool execution + generation")
    emit("  ------------------------------")
    emit(f"  HUGR TIME:                  {fmt_mins(hugr_total)}   (Human + Agent)")
    emit("")
    emit("ACTIVITY")
    tool_summary = " · ".join(f"{count} {name}" for name, count in tool_names.most_common())
    emit(f"  Tool calls:    {tool_summary}")
    emit(
        f"  Files:         {len(files_unique)} unique · {len(files_created)} created · "
        f"{len(files_edited)} edited · {len(files_read)} read"
    )
    if skill_invocations:
        emit(f"  Skills used:   {' · '.join('/' + s for s in sorted(set(skill_invocations)))}")
    else:
        emit("  Skills used:   (none)")
    emit("")
    emit("CLASSIFICATION  (auto)")
    emit(f"  Type:          {classification}")
    emit(f"  Reason:        {class_reason}")
    emit("")
    emit("WORK SHIPPED")
    emit("  * (summary bullets from completed work)")
    emit("  * (git diff stats if any repo touched)")
    emit("")
    emit("  Narrator note:  _____")
    emit("")
    emit("DRIFT  (agent suggests, you confirm)")
    emit("  Suggestion:    _____   (Stayed on intent · Adjacent · Pivoted · Snowballed)")
    emit("  Confirmed:     _____")
    emit("")
    emit("GHOST HOURS APPRAISAL  (your hand)")
    if classification == "AUGMENTATION":
        emit("  Frame:         solo-time + team-elapsed wall-clock")
        emit('  Anchor:        "Hire-and-coordinate elapsed?"')
        emit("  Type ceiling:  no universal cap (use elapsed-with-team frame)")
    else:
        emit("  Frame:         (depends on operator pick; see per-type table below)")
    emit("")
    emit("  Your GH (mins):   _____")
    emit("  Your FW-C (1-10): _____    1: Box · 3: Plumbing · 5: Solid · 7: Compound · 8: Milestone · 10: New altitude")
    emit("  Note:             _____")
    emit("")
    emit("PER-TYPE ANCHORS  (reference)")
    emit("  Speed         · solo person-hours                · 'If alone, no AI, how long?'         · 10x HH ceiling")
    emit("  Restoration   · solo with pain/slowness         · 'Alone now without restored cap?'    · 15x HH ceiling")
    emit("  Bypass        · solo + hire-and-coordinate      · 'Your time + freelancer + sync wait' · 50x HH ceiling")
    emit("  Augmentation  · solo + team-elapsed wall-clock  · 'Hire-and-coordinate elapsed?'       · no universal cap")
    emit("")
    emit("=" * 72)

    fact_sheet = "\n".join(out)
    if args.json:
        if len(timestamps) < 2 or last_ts <= first_ts:
            parser.error("Timing unavailable: at least two distinct timestamps are required")
        print(
            json.dumps(
                {
                    "session_id": session_id,
                    "runtime": args.runtime,
                    "seat": args.seat or args.runtime,
                    "source": f"{args.runtime}-cli",
                    "transcript_path": str(path),
                    "human_mins": human_total,
                    "agent_mins": agent_gap_min,
                    "hugr_mins": hugr_total,
                    "timing_source": "mechanical",
                    "intent": intent_text,
                    "fact_sheet": fact_sheet,
                    "user_quotes": [operator_text(e) for e in events if is_operator_message(e)],
                }
            )
        )
    else:
        print(fact_sheet)
    return 0


if __name__ == "__main__":
    sys.exit(main())
