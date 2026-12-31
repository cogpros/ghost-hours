#!/usr/bin/env bash
# log-ghost-hours.sh -- CLI wrapper for logging and amending Ghost Hours entries.
#
# Usage:
#   log-ghost-hours.sh --type unlock --subtype bypass --hugr 30 --gh 480 --desc "Summary"
#   log-ghost-hours.sh --from-state [state.json] [--source claude-cli] [--project name] [--tags "a,b"]
#   log-ghost-hours.sh --amend <session-id-prefix> --gh 360 [--fwc 7 ...]
#
# The agent's silent FW-C comes only from a file (--blind-score-file) or the advance.sh state:
# an argument would show it in shell history and process lists before retro.
#
# Delegates JSON construction, validation, and locked append to ghost_hours_writer.py.
# Copyright 2026 Dustin Pollock. Licensed under Apache 2.0.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
WRITER="$SCRIPT_DIR/ghost_hours_writer.py"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: Python 3 is required. Install it and try again." >&2
  exit 1
fi

TYPE=""
HUMAN=""
GH=""
DESC=""
SOURCE="claude-cli"
SUBTYPE=""
GH_CONF=""
TAGS=""
BACKLOG=""
FWC=""
BLIND_SCORE_FILE=""
FWC_SOURCE=""
NOTE=""
PROJECT=""
AMEND=""
FROM_STATE=""
STATE_FILE=""
UNRECOGNIZED_ARG_ERROR="Error: Unrecognized argument; refused without repeating it."

require_val() {
  # Reject a missing value or a following --flag so an omitted value cannot swallow
  # a mistyped score flag like --blind-score-file=9 into another field or error echo.
  if [[ $# -lt 2 || "$2" == --* ]]; then
    echo "Error: $1 requires a value." >&2
    exit 1
  fi
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --type)                require_val "$@"; TYPE="$2"; shift 2 ;;
    --hugr|--human)        require_val "$@"; HUMAN="$2"; shift 2 ;;
    --gh)                  require_val "$@"; GH="$2"; shift 2 ;;
    --desc)                require_val "$@"; DESC="$2"; shift 2 ;;
    --source)              require_val "$@"; SOURCE="$2"; shift 2 ;;
    --subtype)             require_val "$@"; SUBTYPE="$2"; shift 2 ;;
    --confidence)          require_val "$@"; GH_CONF="$2"; shift 2 ;;
    --tags)                require_val "$@"; TAGS="$2"; shift 2 ;;
    --backlog)             require_val "$@"; BACKLOG="$2"; shift 2 ;;
    --fwc)                 require_val "$@"; FWC="$2"; shift 2 ;;
    --blind-score-file)
      require_val "$@"
      # An unset shell variable arrives as an empty path; accepting it would lose the score silently.
      if [[ -z "$2" ]]; then
        echo "Error: --blind-score-file got an empty path." >&2
        exit 1
      fi
      BLIND_SCORE_FILE="$2"
      shift 2
      ;;
    --blind-score-file=*)
      # Kept separate from the generic refusal so callers get guidance to use the file form.
      echo "Error: --blind-score-file does not accept '=' syntax. Write the silent score to a private file and pass --blind-score-file <path>." >&2
      exit 1
      ;;
    --fwc-eom|--fwc-agent|--fwc-eom=*|--fwc-agent=*)
      echo "Error: ${1%%=*} is not accepted. Write the silent score to a private file and pass --blind-score-file <path>." >&2
      exit 1
      ;;
    --fwc-source)          require_val "$@"; FWC_SOURCE="$2"; shift 2 ;;
    --note)                require_val "$@"; NOTE="$2"; shift 2 ;;
    --project)             require_val "$@"; PROJECT="$2"; shift 2 ;;
    --amend)
      require_val "$@"
      if [[ -z "$2" || "$2" == -* ]]; then
        echo "Error: --amend requires a session id." >&2
        exit 1
      fi
      AMEND="$2"
      shift 2
      ;;
    --from-state)
      FROM_STATE="1"
      if [[ $# -ge 2 && "${2:-}" != --* ]]; then
        STATE_FILE="$2"
        shift 2
      else
        STATE_FILE="${GHOST_HOURS_STATE_FILE:-$HOME/.claude/state/ghost-hours/current.json}"
        shift 1
      fi
      ;;
    *)
      echo "$UNRECOGNIZED_ARG_ERROR" >&2
      exit 1
      ;;
  esac
done

if [[ -n "$AMEND" ]]; then
  python3 - "$AMEND" "$NOTE" "$FWC" "$DESC" "$SUBTYPE" "$GH_CONF" "$TAGS" \
    "$BACKLOG" "$HUMAN" "$GH" "$TYPE" "$PROJECT" "$SOURCE" "$BLIND_SCORE_FILE" \
    "$FWC_SOURCE" "$WRITER" <<'AMENDEOF'
import importlib.util
import sys

(
    session_prefix,
    note,
    fwc,
    desc,
    subtype,
    gh_conf,
    tags_str,
    backlog,
    human,
    gh,
    type_,
    project,
    source,
    blind_score_file,
    fwc_source,
    writer_path,
) = sys.argv[1:]

spec = importlib.util.spec_from_file_location("ghost_hours_writer", writer_path)
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)

resolved_entries = w.apply_amendments(w.read_log())
matches = [
    e for e in resolved_entries
    if e.get("type") in ("speed", "unlock")
    and str(e.get("session_id", "")).startswith(session_prefix)
]
if not matches:
    print("Error: No session found matching the given session id prefix.", file=sys.stderr)
    sys.exit(1)

unique_sids = list(dict.fromkeys(e["session_id"] for e in matches))
if len(unique_sids) > 1:
    print(
        f"Error: The given session id prefix matches multiple sessions ({len(unique_sids)}). "
        "Provide a longer session_id prefix.",
        file=sys.stderr,
    )
    sys.exit(1)
if len(matches) > 1:
    print(
        f"Error: Session '{unique_sids[0]}' has {len(matches)} speed/unlock rows sharing one session_id; "
        "refusing ambiguous amendment.",
        file=sys.stderr,
    )
    sys.exit(1)

target = matches[0]
full_sid = target["session_id"]

changes = {}
try:
    if note:
        changes["note"] = note
    if fwc:
        changes["fwc"] = int(fwc)
    if desc:
        changes["desc"] = desc
    if subtype:
        changes["subtype"] = subtype
    if gh_conf:
        changes["gh_confidence"] = gh_conf
    if tags_str:
        changes["tags"] = [t.strip() for t in tags_str.split(",") if t.strip()]
    if backlog:
        bm = float(backlog)
        changes["backlog_months"] = bm
        changes["backlog_weight"] = w.calculate_backlog_weight(bm)
    if human:
        changes["human_mins"] = int(human)
    if gh:
        changes["gh_mins"] = int(gh)
    if type_:
        changes["type"] = type_
    if project:
        changes["project"] = project
    if blind_score_file:
        changes["fwc_eom"] = w.read_blind_score(blind_score_file)
    if fwc_source:
        changes["fwc_source"] = fwc_source
except ValueError:
    print(
        "Error: Invalid numeric value for --fwc, --hugr, --gh, or --backlog.",
        file=sys.stderr,
    )
    sys.exit(1)
except w.GhostHoursError as exc:
    print(f"Error: {exc}", file=sys.stderr)
    sys.exit(1)

if not changes:
    print("Error: --amend requires at least one field to change.", file=sys.stderr)
    print("  Supported: --note, --fwc, --blind-score-file, --fwc-source, --desc, --subtype,", file=sys.stderr)
    print("             --confidence, --tags, --backlog, --hugr, --gh, --type, --project", file=sys.stderr)
    sys.exit(1)

try:
    changes = w.complete_amendment_changes(target, changes)
    w.validate_amendment_changes(target, changes)
    entry = w.build_amendment_entry(full_sid, changes, source=source or "claude-cli")
    w.log_entry(entry)
except w.GhostHoursError as exc:
    print(f"Error: {exc}", file=sys.stderr)
    sys.exit(1)

print("\nAmendment logged:")
print(f"  Session    : {full_sid[:8]}...")
print(f"  Changed    : {', '.join(changes.keys())}")
for k, v in changes.items():
    if k == "fwc_eom":
        print(f"  {k:12s}: [redacted]")
    else:
        print(f"  {k:12s}: {v}")
print("\nOriginal entry preserved. Reports will show corrected values.\n")
AMENDEOF
  exit $?
fi

if [[ -z "$FROM_STATE" ]] && [[ -z "$TYPE" || -z "$HUMAN" || -z "$GH" || -z "$DESC" ]]; then
  cat <<'USAGE'
Usage: log-ghost-hours.sh --type <unlock|speed|methodology-note> --hugr <mins> --gh <mins> --desc "description"
       log-ghost-hours.sh --from-state [state.json] [--source claude-cli] [--project name] [--tags "tag1,tag2"]

Required (unless provided via --from-state):
  --type        unlock | speed | methodology-note
  --hugr        minutes the hugr (human+AI) spent (alias: --human)
  --gh          estimated minutes this would take solo
  --desc        what was accomplished (max 280 chars)

Optional:
  --from-state [path]  read session fields (including silent fwc_eom) from advance.sh state JSON.
                       Works only at the flow's log step and clears the state, so it logs once
  --subtype            restoration | bypass | augmentation (required for unlock)
  --confidence         low | medium | high | review
  --tags               comma-separated tags
  --backlog            months this task waited (decimal allowed)
  --fwc                felt weight of completion (1-10)
  --blind-score-file   private file holding only the agent's silent FW-C estimate (1-10)
  --fwc-source         operator (default). agent-blind and eom-blind are refused on rows
                       dated 2026-12-26 or later; --amend still takes them on older rows
  --note               verbatim reflection (max 1000 chars)
  --project            project name
  --source             agent source (default: claude-cli)

Amend mode:
  --amend              session-id (prefix or full) to amend with validated changes
USAGE
  exit 1
fi

python3 - "$TYPE" "$HUMAN" "$GH" "$DESC" "$SOURCE" "$SUBTYPE" "$GH_CONF" "$TAGS" \
  "$BACKLOG" "$FWC" "$NOTE" "$PROJECT" "$BLIND_SCORE_FILE" "$FWC_SOURCE" "$WRITER" \
  "$FROM_STATE" "$STATE_FILE" <<'PYEOF'
import importlib.util
import json
import sys

if sys.platform != "win32":
    import fcntl

(
    type_,
    human,
    gh,
    desc,
    source,
    subtype,
    gh_conf,
    tags_str,
    backlog,
    fwc,
    note,
    project,
    blind_score_file,
    fwc_source,
    writer_path,
    from_state,
    state_file,
) = sys.argv[1:]

state_tags = []
state_blind_score = None
state_handle = None
if from_state:
    try:
        # Held open and locked until the state is cleared, so a second run waits and then finds
        # the flow finished. Opened for writing so a state that cannot be cleared logs nothing.
        state_handle = open(state_file, "r+", encoding="utf-8")
        if sys.platform != "win32":
            fcntl.flock(state_handle.fileno(), fcntl.LOCK_EX)
        state = json.load(state_handle)
    except OSError as exc:
        print(f"Error: Failed to read state file: {exc.strerror}", file=sys.stderr)
        sys.exit(1)
    except ValueError:
        print("Error: Failed to parse state file.", file=sys.stderr)
        sys.exit(1)

    if not isinstance(state, dict) or state.get("step") != "log":
        print(
            "Error: Nothing logged: the guided flow is not at its log step. Either this entry is "
            "already logged, or advance.sh still has questions to ask.",
            file=sys.stderr,
        )
        sys.exit(1)

    if not type_ and state.get("type"):
        type_ = str(state["type"])
    if not human and state.get("human_mins") is not None:
        human = str(state["human_mins"])
    if not gh and state.get("gh_mins") is not None:
        gh = str(state["gh_mins"])
    if not desc and state.get("desc"):
        desc = str(state["desc"])
    if not subtype and state.get("subtype"):
        subtype = str(state["subtype"])
    if not gh_conf and state.get("gh_confidence"):
        gh_conf = str(state["gh_confidence"])
    if not backlog and state.get("backlog") is not None:
        backlog = str(state["backlog"])
    if not fwc and state.get("fwc") is not None:
        fwc = str(state["fwc"])
    state_blind_score = state.get("fwc_eom")
    if not note and state.get("note"):
        note = str(state["note"])
    if not project and state.get("project"):
        project = str(state["project"])

    raw_tags = state.get("tags")
    if isinstance(raw_tags, list):
        state_tags = [str(t).strip() for t in raw_tags if str(t).strip()]
    elif isinstance(raw_tags, str) and raw_tags.strip():
        state_tags = [t.strip() for t in raw_tags.split(",") if t.strip()]

missing = [name for name, val in (("type", type_), ("hugr", human), ("gh", gh), ("desc", desc)) if not val]
if missing:
    print(f"Error: Missing required field(s): {', '.join(missing)}", file=sys.stderr)
    sys.exit(1)

spec = importlib.util.spec_from_file_location("ghost_hours_writer", writer_path)
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)

cli_tags = [t.strip() for t in tags_str.split(",") if t.strip()] if tags_str else []
merged_tags = list(dict.fromkeys(state_tags + cli_tags))
tags = merged_tags or None

try:
    fwc_eom = w.read_blind_score(blind_score_file) if blind_score_file else state_blind_score
    entry = w.build_session_entry(
        type_=type_,
        human_mins=int(human),
        gh_mins=int(gh),
        desc=desc,
        source=source,
        subtype=subtype or None,
        gh_confidence=gh_conf or None,
        tags=tags,
        backlog_months=float(backlog) if backlog else None,
        fwc=int(fwc) if fwc else None,
        note=note or None,
        project=project or None,
        fwc_eom=fwc_eom,
        fwc_source=fwc_source or None,
    )
    result = w.log_entry(entry)
except ValueError:
    print(
        "Error: Invalid numeric value for --fwc, --hugr, --gh, or --backlog.",
        file=sys.stderr,
    )
    sys.exit(1)
except w.GhostHoursError as exc:
    print(f"Error: {exc}", file=sys.stderr)
    sys.exit(1)

if state_handle is not None:
    try:
        state_handle.seek(0)
        state_handle.write(json.dumps({"step": "done"}) + "\n")
        state_handle.truncate()
        state_handle.close()
    except OSError as exc:
        print(
            f"WARNING: The session is logged, but its state file could not be cleared: {exc.strerror}. "
            "Run advance.sh --reset before logging again.",
            file=sys.stderr,
        )

if type_ in ("speed", "unlock"):
    w.increment_session_count()

ratio = int(gh) / max(int(human), 1)
gh_hrs = int(gh) / 60.0
hh_hrs = int(human) / 60.0

print("\nLogged to Ghost Hours:")
print(f"  Session ID : {result['session_id'][:8]}...")
if type_ == "unlock":
    sub = f" ({subtype})" if subtype else ""
    print(f"  Type       : UNLOCK{sub}")
elif type_ == "speed":
    print(f"  Type       : SPEED -- {ratio:.1f}x leverage ratio")
else:
    print(f"  Type       : {type_.upper()}")
print(f"  Hugr       : {hh_hrs:.1f}h")
print(f"  Ghost      : {gh_hrs:.1f}h")
if backlog:
    print(f"  Backlog    : {backlog} months")
if fwc:
    print(f"  FW-C       : {fwc}/10")
if result.get("gh_confidence") == "review":
    print(f"  NOTE       : Ratio >{w.GH_REVIEW_THRESHOLD}x, tagged for review")
print(f"  Desc       : {desc}\n")
PYEOF
