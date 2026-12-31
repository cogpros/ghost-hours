#!/usr/bin/env bash
# advance.sh -- Ghost Hours guided-flow state machine.
# Usage: advance.sh [--reset | --start | --blind-score-file path | --answer "response"]
# State: ${GHOST_HOURS_STATE_FILE:-$HOME/.claude/state/ghost-hours/current.json}
# Returns one STEP/OUTPUT pair per call and never prints fwc_eom or x-private* fields.
#
# Copyright 2026 Dustin Pollock. Licensed under Apache 2.0.
set -euo pipefail

STATE_FILE="${GHOST_HOURS_STATE_FILE:-$HOME/.claude/state/ghost-hours/current.json}"
CONFIG_FILE="$HOME/.ghost-hours/config.json"
WRITER="$(cd "$(dirname "$0")" && pwd)/ghost_hours_writer.py"
UNRECOGNIZED_ARG_ERROR="Error: Unrecognized argument; refused without repeating it."

if [[ $# -eq 0 ]]; then
  echo 'ERROR: Usage: advance.sh [--reset | --start | --blind-score-file path | --answer "response"]' >&2
  exit 1
fi

if [[ "$1" == "--reset" ]]; then
  if [[ $# -ne 1 ]]; then
    echo "$UNRECOGNIZED_ARG_ERROR" >&2
    exit 1
  fi
  rm -f "$STATE_FILE"
  echo "STATE_RESET"
  exit 0
fi

if [[ "$1" == "--start" ]]; then
  if [[ $# -ne 1 ]]; then
    echo "$UNRECOGNIZED_ARG_ERROR" >&2
    exit 1
  fi
  mkdir -p "$(dirname "$STATE_FILE")"
  python3 - "$STATE_FILE" <<'PYEOF'
import json
import os
import sys

state = {
    "step": "summary",
    "fwc_eom": None,
    "fwc": None,
    "type": None,
    "subtype": None,
    "gh_mins": None,
    "human_mins": None,
    "gh_confidence": None,
    "backlog": None,
    "note": None,
    "desc": None,
    "tags": "",
}
with open(sys.argv[1], "w", encoding="utf-8") as handle:
    json.dump(state, handle, indent=2)
    handle.write("\n")
if sys.platform != "win32":
    os.chmod(sys.argv[1], 0o600)
PYEOF
  echo "STEP:summary"
  echo 'OUTPUT:Give the user 3-5 bullets summarizing what was accomplished in this session. Then compute your FW-C silently (do NOT display it) and write only that number to a private file with your file-write tool, never a shell command. Then call: advance.sh --blind-score-file PATH, and remove the file.'
  exit 0
fi

MODE="$1"
if [[ "$MODE" != "--answer" && "$MODE" != "--blind-score-file" ]]; then
  echo "$UNRECOGNIZED_ARG_ERROR" >&2
  exit 1
fi

if [[ $# -lt 2 ]]; then
  echo "Error: $MODE requires a value." >&2
  exit 1
fi

if [[ $# -gt 2 ]]; then
  echo "$UNRECOGNIZED_ARG_ERROR" >&2
  exit 1
fi

ANSWER="$2"

python3 - "$STATE_FILE" "$CONFIG_FILE" "$MODE" "$ANSWER" "$WRITER" <<'PYEOF'
import importlib.util
import json
import os
import re
import sys
from pathlib import Path

state_path = Path(sys.argv[1])
config_path = Path(sys.argv[2])
mode = sys.argv[3]
answer = sys.argv[4]
writer_path = sys.argv[5]

if not state_path.is_file():
    print(f"ERROR: State file not found: {state_path}. Run --start first.", file=sys.stderr)
    sys.exit(1)

state = json.loads(state_path.read_text(encoding="utf-8"))


def save_state() -> None:
    state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    if sys.platform != "win32":
        os.chmod(state_path, 0o600)


def read_config() -> dict:
    if not config_path.is_file():
        return {}
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def active_event_label() -> str:
    cfg = read_config()
    label = cfg.get("event_label")
    return str(label).strip() if label else ""


def add_recovery_tag() -> None:
    tag = read_config().get("recovery_tag")
    if not tag:
        return
    tag_str = str(tag).strip()
    if not tag_str:
        return
    existing = [t.strip() for t in str(state.get("tags") or "").split(",") if t.strip()]
    if tag_str not in existing:
        existing.append(tag_str)
    state["tags"] = ",".join(existing)


def strip_private(obj):
    if isinstance(obj, dict):
        return {
            k: strip_private(v)
            for k, v in obj.items()
            if k != "fwc_eom" and not k.startswith("x-private")
        }
    if isinstance(obj, list):
        return [strip_private(v) for v in obj]
    return obj


def emit(step_name: str, output_text: str) -> None:
    print(f"STEP:{step_name}")
    print(f"OUTPUT:{output_text}")


step = state.get("step")

if (mode == "--blind-score-file") != (step == "summary"):
    # The refused value may be the silent score itself, so it is never repeated.
    if step == "summary":
        print("ERROR: This step takes only --blind-score-file PATH, with the silent score in that private file")
    else:
        print(f"ERROR: --blind-score-file belongs to the summary step; this is the {step} step")
    sys.exit(1)

# Reject silent-score tokens passed via --answer after summary so they can never be
# echoed by an error message or stored as fwc, note, backlog, or desc.
SILENT_SCORE_ANSWER_RE = re.compile(
    r"""(?:^|[\s,;(\[{"'])(?:--)?(?:fwc[-_](?:eom|agent)|blind[-_]score(?:[-_]file)?)"""
    r"""(?:\s*[=:]\s*\S*|\s+(?:10|[1-9])\b|\s*$)"""
    r"""|(?:^|[\s,;(\[{"'])--(?:fwc[-_](?:eom|agent)|blind[-_]score(?:[-_]file)?)(?:\s|$)"""
    r"""|(?:^|[\s,;(\[{"'])blind[-_]score[-_]file(?:\s|$)""",
    re.IGNORECASE,
)

if mode == "--answer" and SILENT_SCORE_ANSWER_RE.search(answer):
    print(
        "ERROR: Silent scores are not accepted via --answer. "
        "Pass --blind-score-file PATH at the summary step.",
        file=sys.stderr,
    )
    sys.exit(1)

if step == "summary":
    spec = importlib.util.spec_from_file_location("ghost_hours_writer", writer_path)
    writer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(writer)
    try:
        state["fwc_eom"] = writer.read_blind_score(answer)
    except writer.GhostHoursError as exc:
        print(f"ERROR: {exc}")
        sys.exit(1)
    state["step"] = "fwc"
    save_state()
    emit("fwc", "How heavy was this? (1-10)")

elif step == "fwc":
    if "=" in answer or answer.lstrip().startswith("-"):
        print("ERROR: Expected number 1-10")
        sys.exit(1)
    m = re.search(r"\d+", answer)
    if not m:
        print("ERROR: Expected number 1-10")
        sys.exit(1)
    score = int(m.group(0))
    if not (1 <= score <= 10):
        print("ERROR: Expected number 1-10")
        sys.exit(1)
    state["fwc"] = score
    if score >= 5:
        state["step"] = "note"
        save_state()
        emit("note", "Want to say anything about why?")
    else:
        state["step"] = "type"
        save_state()
        emit("type", "Could this have happened without AI?")

elif step == "note":
    skip_re = re.compile(r"^(?:no|nope|nah|skip|pass)\b|^(?:cant|can.?t) remember", re.IGNORECASE)
    if not skip_re.search(answer.strip()):
        state["note"] = answer
    state["step"] = "type"
    save_state()
    emit("type", "Could this have happened without AI?")

elif step == "type":
    lower = answer.lower()
    if re.search(r"\b(?:yes|speed)\b", lower):
        state["type"] = "speed"
        state["step"] = "gh_estimate"
        save_state()
        emit("gh_estimate", "AGENT_PROVIDES_GH_RANGE")
    elif re.search(r"\b(?:no|nope|nah|unlock)\b", lower):
        state["type"] = "unlock"
        event_label = active_event_label()
        if event_label:
            state["step"] = "subtype_restore"
            save_state()
            emit("subtype_restore", f"Is this something you could do before {event_label}?")
        else:
            state["subtype"] = "augmentation"
            state["step"] = "gh_estimate"
            save_state()
            emit("gh_estimate", "AGENT_PROVIDES_GH_RANGE")
    else:
        print("ERROR: Expected yes/no")
        sys.exit(1)

elif step == "subtype_restore":
    lower = answer.lower()
    if re.search(r"\byes\b", lower):
        state["subtype"] = "restoration"
        add_recovery_tag()
        state["step"] = "gh_estimate"
        save_state()
        emit("gh_estimate", "AGENT_PROVIDES_GH_RANGE")
    elif re.search(r"\b(?:no|nope|nah)\b", lower):
        event_label = active_event_label()
        state["step"] = "subtype_bypass"
        save_state()
        emit("subtype_bypass", f"Could you have learned to do this before {event_label}?")
    else:
        print("ERROR: Expected yes/no")
        sys.exit(1)

elif step == "subtype_bypass":
    lower = answer.lower()
    if re.search(r"\byes\b", lower):
        state["subtype"] = "bypass"
        add_recovery_tag()
    else:
        state["subtype"] = "augmentation"
    state["step"] = "gh_estimate"
    save_state()
    emit("gh_estimate", "AGENT_PROVIDES_GH_RANGE")

elif step == "gh_estimate":
    m_gh = re.search(r"gh=(\d+)", answer)
    m_human = re.search(r"human=(\d+)", answer)
    if not m_gh or not m_human:
        print("ERROR: Expected gh=MINS,human=MINS")
        sys.exit(1)
    gh_val = int(m_gh.group(1))
    human_val = int(m_human.group(1))
    if human_val <= 0:
        print("ERROR: human minutes must be a positive integer")
        sys.exit(1)
    state["gh_mins"] = gh_val
    state["human_mins"] = human_val
    ratio = round(gh_val / human_val, 1)
    if gh_val / human_val > 25:
        state["step"] = "gh_sanity"
        save_state()
        emit("gh_sanity", f"That's a {ratio}x ratio. Does that feel right?")
    else:
        state["step"] = "gh_confidence"
        save_state()
        emit("gh_confidence", "How confident is that estimate? (low / medium / high)")

elif step == "gh_sanity":
    lower = answer.lower()
    if re.search(r"gh=\d+", lower) or re.search(r"human=\d+", lower):
        m_gh = re.search(r"gh=(\d+)", lower)
        m_human = re.search(r"human=(\d+)", lower)
        if m_human and int(m_human.group(1)) <= 0:
            print("ERROR: human minutes must be a positive integer")
            sys.exit(1)
        if m_gh:
            state["gh_mins"] = int(m_gh.group(1))
        if m_human:
            state["human_mins"] = int(m_human.group(1))
    # Do not inject literal "gh_confidence:review" into tags; ghost_hours_writer.py
    # sets the gh_confidence field to "review" automatically when ratio > 25x.
    state["step"] = "gh_confidence"
    save_state()
    emit("gh_confidence", "How confident is that estimate? (low / medium / high)")

elif step == "gh_confidence":
    m = re.search(r"\b(low|medium|high)\b", answer.lower())
    state["gh_confidence"] = m.group(1) if m else "medium"
    state["step"] = "backlog"
    save_state()
    emit("backlog", "How long was this waiting? (months, or 0 if new)")

elif step == "backlog":
    if "=" in answer or answer.lstrip().startswith("-"):
        print("ERROR: Expected backlog months (number >= 0)")
        sys.exit(1)
    m = re.search(r"\d+(?:\.\d+)?", answer)
    if m:
        raw = m.group(0)
        state["backlog"] = float(raw) if "." in raw else int(raw)
    else:
        state["backlog"] = 0
    state["step"] = "desc"
    save_state()
    emit("desc", "AGENT_PROVIDES_DESC")

elif step == "desc":
    if len(answer) > 280:
        print(f"ERROR: desc exceeds 280 chars ({len(answer)}). Shorten it.")
        sys.exit(1)
    state["desc"] = answer
    state["step"] = "log"
    save_state()
    emit("log", "READY_TO_LOG")
    # Print only non-private fields; log-ghost-hours.sh --from-state reads fwc_eom directly.
    print(json.dumps(strip_private(state), indent=2))

elif step == "log":
    state["step"] = "done"
    save_state()
    emit("done", "LOGGED")

elif step == "done":
    emit("done", "Already complete. Use --reset to start over.")

else:
    print(f"ERROR: Unknown step: {step}")
    sys.exit(1)
PYEOF
