#!/usr/bin/env bash
# ghost-hours-share.sh -- Export de-identified Ghost Hours data to a local JSON file.
#
# Uses an explicit field allow-list: strips descriptions, notes, projects, all tag
# values, timestamps, seat labels, session IDs, and any local extension keys.
# Retrospection scores are folded into their session rows before session_id is dropped.
# Exports a score an agent gave (fwc_eom, or an agent-supplied fwc) only on sessions that
# already have a look-back.
# Leaves out Infinitary sessions inside a window a methodology note tags exclude-export,
# and Regime R6 sessions, whose minutes run on a different clock (SPEC.md, "Regime R6").
#
# Usage:
#   ghost-hours-share.sh                           # interactive preview (y / p / n)
#   ghost-hours-share.sh --yes                     # skip prompt, save under <log-dir>/share/
#   ghost-hours-share.sh --yes --output PATH       # write export to an explicit path
#   ghost-hours-share.sh --yes --no-save-config    # do not persist a missing config.json
#
# Copyright 2026 Dustin Pollock. Licensed under Apache 2.0.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
WRITER="$SCRIPT_DIR/ghost_hours_writer.py"
AUTO_YES=""
OUTPUT_PATH=""
NO_SAVE_CONFIG=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --yes)            AUTO_YES="true"; shift ;;
    --no-save-config) NO_SAVE_CONFIG="true"; shift ;;
    --output)
      if [[ $# -lt 2 ]]; then
        echo "Error: --output requires a file path." >&2
        exit 1
      fi
      OUTPUT_PATH="$2"
      shift 2
      ;;
    *)
      echo "Unknown arg: $1" >&2
      exit 1
      ;;
  esac
done

# Load script into a variable instead of piping via stdin so interactive input()
# reads from the caller's terminal or piped stdin.
PY_CODE=$(cat <<'PYEOF'
from datetime import datetime
import importlib.util
import json
from pathlib import Path
import sys

auto_yes, output_path_arg, no_save_config, writer_path = sys.argv[1:5]

spec = importlib.util.spec_from_file_location("ghost_hours_writer", writer_path)
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)

# Persist a newly generated participant_id when config.json is absent so repeat exports
# stay linked to one pseudonym, unless caller explicitly requested --no-save-config.
persist_config = no_save_config != "true"
config = w.load_config(persist=persist_config)
raw_entries = w.read_log()

R6_TAG = "regime:R6"


def split_r6(raw, resolved):
    """Split resolved entries into (kept entries, R6 sessions), dropping R6 look-backs."""
    # apply_amendments keeps one row per non-amendment entry, in order. The logged row is
    # checked too, because an amendment can replace the tag list or the type.
    logged = [e for e in raw if e.get("type") != "amendment"]
    kept, held = [], []
    for before, after in zip(logged, resolved):
        tagged = R6_TAG in (before.get("tags") or []) or R6_TAG in (after.get("tags") or [])
        is_r6 = tagged and before.get("type") in ("speed", "unlock")
        (held if is_r6 else kept).append(after)
    held_ids = {e["session_id"] for e in held if e.get("session_id")}
    kept = [
        e for e in kept
        if e.get("type") != "retrospection" or e.get("session_id") not in held_ids
    ]
    return kept, held


def export_day(entry):
    day = w.entry_day(entry)
    if day is None:
        print(
            f"Error: {entry.get('type')} row {entry.get('session_id')} has an unreadable date; "
            "nothing exported.",
            file=sys.stderr,
        )
        sys.exit(1)
    return day.isoformat()


def usable_retrospections(rows):
    """Keep each session's first look-back: a later one was scored after the reveal."""
    usable, seen = [], set()
    for row in rows:
        sid = row.get("session_id")
        fwr = row.get("fwr")
        if isinstance(fwr, bool) or not isinstance(fwr, int) or not 1 <= fwr <= 10:
            print(f"WARNING: Skipping retrospection of '{sid}': fwr is not 1-10.", file=sys.stderr)
            continue
        if sid and sid in seen:
            print(
                f"WARNING: Skipping a later retrospection of '{sid}'; the first one stands.",
                file=sys.stderr,
            )
            continue
        seen.add(sid)
        usable.append(row)
    return usable


try:
    entries, r6_held = split_r6(raw_entries, w.apply_amendments(raw_entries))
    entries, excluded = w.split_export_excluded(entries)
except w.ValidationError as exc:
    print(f"Error: {exc}", file=sys.stderr)
    sys.exit(1)

left_out = []
if excluded:
    left_out.append(f"Left out: {len(excluded)} Infinitary session(s) inside an exclude-export window")
if r6_held:
    left_out.append(f"Left out: {len(r6_held)} Regime R6 session(s), measured in card time")

records = [e for e in entries if e.get("type") in ("speed", "unlock", "methodology-note")]
session_count = sum(1 for e in records if e["type"] != "methodology-note")
retros = usable_retrospections(e for e in entries if e.get("type") == "retrospection")

if not records:
    print("No sessions to export.")
    for line in left_out:
        print(line)
    sys.exit(0)

# Strict allow-list is the privacy boundary: only de-identified schema fields survive.
KEEP_FIELDS = {
    "date",
    "type",
    "entry_class",
    "subtype",
    "human_mins",
    "gh_mins",
    "gh_confidence",
    "backlog_months",
    "backlog_weight",
    "fwc",
    "fwc_source",
    "schema_version",
}
RETRO_KEEP = {"date", "type", "fwr", "fwr_source", "schema_version"}

participant_id = config.get("participant_id", "unknown")

# Fold retrospection scores only when exactly one speed/unlock row owns that session_id.
session_id_counts = {}
for item in records:
    if item.get("type") in ("speed", "unlock") and item.get("session_id"):
        sid = item["session_id"]
        session_id_counts[sid] = session_id_counts.get(sid, 0) + 1

retro_by_session = {}
warned_ambiguous = set()
for retro in retros:
    sid = retro.get("session_id")
    if not sid:
        continue
    count = session_id_counts.get(sid, 0)
    if count > 1:
        if sid not in warned_ambiguous:
            print(
                f"WARNING: Skipping retrospection fold for shared session_id '{sid}' "
                f"({count} matching speed/unlock rows).",
                file=sys.stderr,
            )
            warned_ambiguous.add(sid)
        continue
    retro_by_session[sid] = retro

x_suppressed_tags = 0
x_suppressed_projects = 0
export_entries = []
matched_retro_sids = set()

for item in records:
    if item.get("tags"):
        x_suppressed_tags += 1
    if item.get("project"):
        x_suppressed_projects += 1
    stripped = {k: v for k, v in item.items() if k in KEEP_FIELDS}
    if stripped.get("fwc_source") == "eom-blind":
        stripped["fwc_source"] = "agent-blind"
    stripped["participant_id"] = participant_id
    stripped["date"] = export_day(item)

    retro = retro_by_session.get(item.get("session_id")) if item.get("type") in ("speed", "unlock") else None
    if retro is not None:
        stripped["fwr"] = retro["fwr"]
        # The agent's score stays blind until a look-back has revealed it.
        if item.get("fwc_eom") is not None:
            stripped["fwc_eom"] = item["fwc_eom"]
        if retro.get("fwr_source"):
            stripped["fwr_source"] = retro["fwr_source"]
        matched_retro_sids.add(item["session_id"])
    elif item.get("fwc_source") in w.AGENT_FWC_SOURCES:
        # Often the same number as the withheld fwc_eom, so it is held back with it.
        stripped.pop("fwc", None)
        stripped.pop("fwc_source", None)
    export_entries.append(stripped)

for retro in retros:
    if retro.get("session_id") in matched_retro_sids:
        continue
    stripped = {k: v for k, v in retro.items() if k in RETRO_KEEP}
    stripped["date"] = export_day(retro)
    stripped["participant_id"] = participant_id
    export_entries.append(stripped)

export_payload = {
    "dataset": "The Ghost Hours Open Dataset 2026",
    "schema_version": w.SCHEMA_VERSION,
    "participant_id": participant_id,
    "export_date": datetime.now().strftime("%Y-%m-%d"),
    "session_count": session_count,
    "retrospection_count": len(retros),
    "x_suppressed_tags": x_suppressed_tags,
    "x_suppressed_projects": x_suppressed_projects,
    "entries": export_entries,
}

export_json = json.dumps(export_payload, indent=2, ensure_ascii=False)
size_bytes = len(export_json.encode("utf-8"))
if size_bytes > 1_000_000:
    print(
        f"WARNING: Export is {size_bytes} bytes (>1MB limit). Consider exporting a date range.",
        file=sys.stderr,
    )

print()
print("=== GHOST HOURS SHARE EXPORT PREVIEW ===")
print(f"Participant: {participant_id[:8]}...")
print(f"Sessions: {session_count}")
print(f"Methodology notes: {len(records) - session_count}")
print(f"Retrospections: {len(retros)}")
for line in left_out:
    print(line)
print(f"Size: {size_bytes:,} bytes")
print()
print("Fields included: participant_id, date, type, entry_class, subtype, human_mins,")
print("  gh_mins, gh_confidence, backlog_months, backlog_weight, fwc, fwc_source,")
print("  fwr, fwr_source, schema_version, and fwc_eom (agent's blind estimate). An agent's")
print("  score, fwc_eom or an agent-supplied fwc, ships only on sessions with a look-back")
print()
print("Fields EXCLUDED: desc, note, fwr_note, project, tags, ts, seat, session_id")
print("  (all tag values are excluded)")
print()
print("Sample de-identified entry:")
hidden = {"fwc_eom"} & export_entries[0].keys()
if export_entries[0].get("fwc_source") in w.AGENT_FWC_SOURCES:
    hidden |= {"fwc", "fwc_source"}
sample = {k: v for k, v in export_entries[0].items() if k not in hidden}
print(json.dumps(sample, indent=2, ensure_ascii=False))
if hidden:
    print(f"({', '.join(sorted(hidden))} in this entry, left out of the sample)")
print()

if auto_yes != "true":
    while True:
        try:
            choice = input("Export this data? ([y]es / [p]rint full payload / [n]o): ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\nCancelled.")
            sys.exit(0)
        if choice in ("p", "print"):
            print(export_json)
            print()
            continue
        if choice in ("y", "yes"):
            break
        print("Cancelled.")
        sys.exit(0)

if output_path_arg:
    export_file = Path(output_path_arg).expanduser()
    export_file.parent.mkdir(parents=True, exist_ok=True)
else:
    share_dir = w.resolve_log_path().parent / "share"
    share_dir.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        share_dir.chmod(0o700)
    export_file = share_dir / f"{datetime.now().strftime('%Y-%m-%d')}-export.json"

export_file.write_text(export_json, encoding="utf-8")
if sys.platform != "win32":
    export_file.chmod(0o600)

print(f"Export saved: {export_file}")
print()
print("No network transmission occurs.")
print("Review the saved file before sharing manually.")
PYEOF
)

python3 -c "$PY_CODE" "$AUTO_YES" "$OUTPUT_PATH" "$NO_SAVE_CONFIG" "$WRITER"
