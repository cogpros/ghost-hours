#!/usr/bin/env bash
# advance.sh -- Ghost Hours guided-flow state machine.
# Usage: advance.sh [--reset | --start | --blind-score-file path | --answer "response"]
# State: ${GHOST_HOURS_STATE_FILE:-$HOME/.claude/state/ghost-hours/current.json}
# Returns one STEP/OUTPUT pair per call and never prints fwc_eom or x-private* fields.
#
# Copyright 2026 Dustin Pollock. Licensed under Apache 2.0.
set -euo pipefail

DEFAULT_STATE_DIR="$HOME/.claude/state/ghost-hours"
STATE_FILE="${GHOST_HOURS_STATE_FILE:-$DEFAULT_STATE_DIR/current.json}"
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
  STATE_DIR="$(dirname "$STATE_FILE")"
  (umask 077 && mkdir -p "$STATE_DIR")
  # Folders made by earlier versions are 0755. A custom folder that already exists may be
  # shared, such as /tmp, so its mode stays the owner's choice.
  if [[ "$STATE_DIR" == "$DEFAULT_STATE_DIR" ]]; then
    chmod 700 "$STATE_DIR"
  fi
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


YES_WORDS = "yes|yeah|yep|yup"
NO_WORDS = "no|nope|nah"
# A sign straight before a number; the dash inside a range such as 6-7 is not one.
NEGATIVE_RE = re.compile(r"(?<![\w.)])[-\u2212]\s?\.?\d|\b(?:minus|negative)\s+\.?\d", re.IGNORECASE)
# The whole reply must be a skip: a reflection can also begin with "no" or "can't remember".
SKIP_NOTE_RE = re.compile(
    r"(?:(?:no|nope|nah)(?:[\s,]+(?:thanks|thank you|thx|i'?m good|nothing(?: to add)?|skip|pass))?"
    r"|skip(?: it)?|pass|(?:i )?(?:can'?t|cannot|don'?t) remember)?[\s.!]*",
    re.IGNORECASE,
)
NEW_WORK_RE = re.compile(
    r"(?:0[\s,(-]*)?(?:it'?s |it was )?(?:brand[ -])?new\)?|zero(?: months?)?|none", re.IGNORECASE
)
NO_BACKLOG_ANSWER_RE = re.compile(
    r"(?:i'?m |i am )?(?:not sure|unsure)|(?:i )?(?:don'?t|do not) (?:know|remember)|idk|unknown|skip|pass",
    re.IGNORECASE,
)
BARE_MONTHS_RE = re.compile(
    r"(?:(?:about|around|approximately|roughly|maybe|like|~)\s*)*(\d+(?:\.\d+)?|\.\d+)", re.IGNORECASE
)
MONTHS_RE = re.compile(r"(?<![\w.,/])(\d+(?:\.\d+)?|\.\d+)[\s-]*(?:months?|mos?)\b", re.IGNORECASE)
OTHER_UNIT_RE = re.compile(
    r"(?:\b|\d)(?:min(?:ute)?s?|h(?:ou)?rs?|days?|weeks?|wks?|quarters?|years?|yrs?|decades?)\b", re.IGNORECASE
)


def parse_backlog(text: str):
    """Return months waited, 0 for new work, None for no answer; raise ValueError otherwise."""
    text = text.replace("\u2019", "'").strip().rstrip(".!").rstrip()
    if NEW_WORK_RE.fullmatch(text):
        return 0
    if NO_BACKLOG_ANSWER_RE.fullmatch(text):
        return None
    if NEGATIVE_RE.search(text) or OTHER_UNIT_RE.search(text):
        raise ValueError
    # Two numbers, as in "2-3 months", leave the operator's answer open.
    if len(re.findall(r"\d+(?:\.\d+)?|\.\d+", text)) != 1:
        raise ValueError
    match = BARE_MONTHS_RE.fullmatch(text) or MONTHS_RE.search(text)
    if not match:
        raise ValueError
    raw = match.group(1)
    return float(raw) if "." in raw else int(raw)


def parse_minutes(name: str, text: str):
    """Return whole minutes after name=, or None; "gh=8h" and "gh=1,200" are no minute counts."""
    match = re.search(
        rf"\b{name}=(\d+)(?:\s*min(?:ute)?s?)?\s*(?:$|[,;](?!\d)|(?=\b(?:gh|human)=))", text.strip(), re.IGNORECASE
    )
    return int(match.group(1)) if match else None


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

# Reject silent-score values passed via --answer after summary so they can never be
# echoed by an error message or stored as fwc, note, backlog, or desc, while still
# allowing ordinary notes or summaries that merely name a flag or field.
SILENT_SCORE_ANSWER_RE = re.compile(
    r"""\b(?:fwc[-_](?:eom|agent)|blind[-_]score(?:[-_]file)?)[\s=:]+["']?(?:10|[1-9])\b""",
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
    if "=" in answer or answer.lstrip().startswith("-") or NEGATIVE_RE.search(answer):
        print("ERROR: Expected number 1-10")
        sys.exit(1)
    # A lone leading dot is a decimal (.5); the dots in "hmm...7" are not.
    m = re.search(r"\d+(?:\.\d+)?|(?<!\.)\.\d+", answer)
    if not m or "." in m.group(0):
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
    if not SKIP_NOTE_RE.fullmatch(answer.replace("\u2019", "'").strip()):
        state["note"] = answer
    state["step"] = "type"
    save_state()
    emit("type", "Could this have happened without AI?")

elif step == "type":
    lower = answer.lower()
    if re.search(rf"\b(?:{YES_WORDS}|speed)\b", lower):
        state["type"] = "speed"
        state["step"] = "gh_estimate"
        save_state()
        emit("gh_estimate", "AGENT_PROVIDES_GH_RANGE")
    elif re.search(rf"\b(?:{NO_WORDS}|unlock)\b", lower):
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
    if re.search(rf"\b(?:{YES_WORDS})\b", lower):
        state["subtype"] = "restoration"
        add_recovery_tag()
        state["step"] = "gh_estimate"
        save_state()
        emit("gh_estimate", "AGENT_PROVIDES_GH_RANGE")
    elif re.search(rf"\b(?:{NO_WORDS})\b", lower):
        event_label = active_event_label()
        state["step"] = "subtype_bypass"
        save_state()
        emit("subtype_bypass", f"Could you have learned to do this before {event_label}?")
    else:
        print("ERROR: Expected yes/no")
        sys.exit(1)

elif step == "subtype_bypass":
    lower = answer.lower()
    if re.search(rf"\b(?:{YES_WORDS})\b", lower):
        state["subtype"] = "bypass"
        add_recovery_tag()
    elif re.search(rf"\b(?:{NO_WORDS})\b", lower):
        state["subtype"] = "augmentation"
    else:
        print("ERROR: Expected yes/no")
        sys.exit(1)
    state["step"] = "gh_estimate"
    save_state()
    emit("gh_estimate", "AGENT_PROVIDES_GH_RANGE")

elif step == "gh_estimate":
    gh_val = parse_minutes("gh", answer)
    human_val = parse_minutes("human", answer)
    if gh_val is None or human_val is None:
        print("ERROR: Expected gh=MINS,human=MINS")
        sys.exit(1)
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
    for name, field in (("gh", "gh_mins"), ("human", "human_mins")):
        if f"{name}=" not in lower:
            continue
        minutes = parse_minutes(name, answer)
        if minutes is None:
            print("ERROR: Expected gh=MINS,human=MINS")
            sys.exit(1)
        if name == "human" and minutes <= 0:
            print("ERROR: human minutes must be a positive integer")
            sys.exit(1)
        state[field] = minutes
    # Do not inject literal "gh_confidence:review" into tags; ghost_hours_writer.py
    # sets the gh_confidence field to "review" automatically when ratio > 25x.
    state["step"] = "gh_confidence"
    save_state()
    emit("gh_confidence", "How confident is that estimate? (low / medium / high)")

elif step == "gh_confidence":
    levels = set(re.findall(r"\b(?:low|medium|high)\b", answer.lower()))
    if len(levels) != 1:
        print("ERROR: Expected low, medium, or high")
        sys.exit(1)
    state["gh_confidence"] = levels.pop()
    state["step"] = "backlog"
    save_state()
    emit("backlog", "How long was this waiting? (months, or 0 if new)")

elif step == "backlog":
    try:
        state["backlog"] = parse_backlog(answer)
    except ValueError:
        print("ERROR: Expected backlog months (number >= 0), 0 if new, or not sure")
        sys.exit(1)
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
    state["fwc_eom"] = None
    save_state()
    emit("done", "LOGGED")

elif step == "done":
    emit("done", "Already complete. Use --reset to start over.")

else:
    print(f"ERROR: Unknown step: {step}")
    sys.exit(1)
PYEOF
