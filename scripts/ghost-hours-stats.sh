#!/usr/bin/env bash
# ghost-hours-stats.sh -- Aggregate Ghost Hours report across time windows.
#
# Leaves out Infinitary sessions inside a window a methodology note tags exclude-export.
# Sessions tagged regime:R6 are counted, but their minutes stay out of every total and ratio:
# human_mins there is card time, a small part of the paired time other rows store.
#
# Usage:
#   ghost-hours-stats.sh                   # all-time
#   ghost-hours-stats.sh --week            # last 7 days
#   ghost-hours-stats.sh --month           # last 30 days
#   ghost-hours-stats.sh --since YYYY-MM-DD
#
# Copyright 2026 Dustin Pollock. Licensed under Apache 2.0.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
WRITER="$SCRIPT_DIR/ghost_hours_writer.py"
FILTER="all"
SINCE=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --week)  FILTER="week"; shift ;;
    --month) FILTER="month"; shift ;;
    --since)
      if [[ $# -lt 2 ]]; then
        echo "Error: --since requires YYYY-MM-DD." >&2
        exit 1
      fi
      FILTER="since"
      SINCE="$2"
      shift 2
      ;;
    *)
      echo "Unknown arg: $1" >&2
      exit 1
      ;;
  esac
done

python3 - "$FILTER" "$SINCE" "$WRITER" <<'PYEOF'
from collections import Counter
from datetime import date, datetime, timedelta
import importlib.util
import sys

filter_mode, since_str, writer_path = sys.argv[1], sys.argv[2], sys.argv[3]

spec = importlib.util.spec_from_file_location("ghost_hours_writer", writer_path)
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)

CARD_TIME_TAG = "regime:R6"
logged = w.read_log()
# Read from the logged rows too, because an amendment can replace a session's whole tag list.
card_time_ids = {
    e["session_id"] for e in logged if CARD_TIME_TAG in (e.get("tags") or []) and e.get("session_id")
}

try:
    entries, excluded = w.split_export_excluded(w.apply_amendments(logged))
except w.ValidationError as exc:
    print(f"Error: {exc}", file=sys.stderr)
    sys.exit(1)
sessions = [e for e in entries if e.get("type") in ("speed", "unlock")]


today = datetime.now().date()
cutoff = None
if filter_mode == "week":
    cutoff = today - timedelta(days=7)
    label = "Last 7 Days"
elif filter_mode == "month":
    cutoff = today - timedelta(days=30)
    label = "Last 30 Days"
elif filter_mode == "since":
    try:
        cutoff = date.fromisoformat(since_str)
    except ValueError:
        print(f"Error: Invalid date '{since_str}'. Expected YYYY-MM-DD.", file=sys.stderr)
        sys.exit(1)
    label = f"Since {since_str}"
else:
    label = "All Time"

if cutoff is not None:
    sessions = [e for e in sessions if (d := w.entry_day(e)) is not None and d >= cutoff]
    excluded = [e for e in excluded if (d := w.entry_day(e)) is not None and d >= cutoff]
left_out = f"{len(excluded)} Infinitary session(s) inside an exclude-export window"

if not sessions:
    print(f"No sessions found for: {label}")
    if excluded:
        print(f"Left out: {left_out}")
    sys.exit(0)

speed = [e for e in sessions if e["type"] == "speed"]
unlock = [e for e in sessions if e["type"] == "unlock"]



def is_card_time(entry: dict) -> bool:
    return CARD_TIME_TAG in (entry.get("tags") or []) or entry.get("session_id") in card_time_ids


def paired_figures(rows: list) -> tuple:
    """Return (hugr minutes, ghost minutes, ratio text) over the rows measured in paired time."""
    paired = [e for e in rows if not is_card_time(e)]
    hh = sum(e.get("human_mins", 0) for e in paired)
    gh = sum(e.get("gh_mins", 0) for e in paired)
    return hh, gh, f"{gh / max(hh, 1):.1f}x" if paired else "n/a"


card_time_count = sum(1 for e in sessions if is_card_time(e))
speed_hh, speed_gh, speed_leverage = paired_figures(speed)
unlock_hh, unlock_gh, unlock_cr = paired_figures(unlock)
total_hh, total_gh, overall_leverage = paired_figures(sessions)


def fmt(mins: int) -> str:
    hours = mins / 60.0
    if hours >= 8:
        return f"{hours:.0f}h ({hours / 8:.1f} work-days)"
    return f"{hours:.1f}h"


print()
print("  ======================================")
print(f"   GHOST HOURS -- {label}")
print("  ======================================")
print()
print("  TOTAL")
print(f"  Sessions:   {len(sessions)}")
print(f"    Speed:    {len(speed)}")
print(f"    Unlock:   {len(unlock)}")
if excluded:
    print(f"  Left out:   {left_out}")
print(f"  Hugr:       {fmt(total_hh)}")
print(f"  Ghost:      {fmt(total_gh)}")
print(f"  Leverage:   {overall_leverage}")
if card_time_count:
    print(f"  Left out:   {card_time_count} Regime R6 session(s), measured in card time, from hours and ratios")
print()

if speed:
    print("  SPEED")
    print(f"  HH: {fmt(speed_hh)} | GH: {fmt(speed_gh)} | Leverage: {speed_leverage}")
    print()

if unlock:
    subtypes = Counter(e.get("subtype", "unclassified") for e in unlock)
    print("  UNLOCK")
    print(f"  HH: {fmt(unlock_hh)} | GH: {fmt(unlock_gh)} | CR: {unlock_cr}")
    print("  Subtypes:")
    for st, count in subtypes.most_common():
        print(f"    {st}: {count}")
    print()

backlog_entries = [e for e in sessions if e.get("backlog_months")]
if backlog_entries:
    total_bm = sum(e["backlog_months"] for e in backlog_entries)
    total_bw = sum(e.get("backlog_weight", 0) for e in backlog_entries)
    print("  BACKLOG")
    print(f"  Sessions:   {len(backlog_entries)}")
    print(f"  Cleared:    {total_bm:.1f} months ({total_bm / 12:.1f} years)")
    print(f"  Weight:     {total_bw:.2f}")
    print()

fwc_entries = [e for e in sessions if e.get("fwc")]
if fwc_entries:
    fwc_values = [e["fwc"] for e in fwc_entries]
    avg = sum(fwc_values) / len(fwc_values)
    c5 = sum(1 for v in fwc_values if v >= 5)
    c8 = sum(1 for v in fwc_values if v >= 8)
    c10 = sum(1 for v in fwc_values if v == 10)
    print("  FELT WEIGHT OF COMPLETION")
    print(f"  Sessions:   {len(fwc_values)}")
    print(f"  Average:    {avg:.1f}")
    print(f"  >= 5:       {c5}")
    print(f"  >= 8:       {c8}")
    print(f"  = 10:       {c10}")
    print()
    dist = Counter(fwc_values)
    print("  Distribution:")
    for score in range(1, 11):
        count = dist.get(score, 0)
        print(f"    {score:2d}: {'#' * count} ({count})")
    print()

top = sorted(fwc_entries, key=lambda e: e.get("fwc", 0), reverse=True)[:3]
if top:
    print("  TOP SESSIONS")
    for e in top:
        print(f"    [{e['date']}] FW-C={e['fwc']} | {e['type']} | {e['desc'][:60]}")
    print()

notes = [e for e in sessions if e.get("note")]
print(f"  QUALITATIVE: {len(notes)} sessions with notes")

sources = Counter(e.get("source", "unknown") for e in sessions)
print("  SOURCES:")
for src, count in sources.most_common():
    print(f"    {src}: {count}")
print()
PYEOF
