#!/usr/bin/env bash
# mark-closed.sh -- Write atomic per-session and latest closure markers for closing-time.
#
# Per-session marker: ${CLOSING_TIME_STATE:-$HOME/.closing-time/state}/closing-time/<session_id>.json
# Usage: mark-closed.sh <session_id>
#
# Copyright 2026 Dustin Pollock. Licensed under Apache 2.0.
set -euo pipefail
umask 077

STATE_DIR="${CLOSING_TIME_STATE:-$HOME/.closing-time/state}"
PER_SESSION_DIR="$STATE_DIR/closing-time"
SESSION_ID="${1:-}"

if [[ -z "$SESSION_ID" && -f "$STATE_DIR/current-session-id.txt" ]]; then
  SESSION_ID="$(cat "$STATE_DIR/current-session-id.txt")"
fi

if [[ -z "$SESSION_ID" ]]; then
  echo "ERROR: no session_id provided and $STATE_DIR/current-session-id.txt missing" >&2
  echo "Pass session_id as first argument." >&2
  exit 1
fi

# The ID names the marker file. Same rule as SAFE_SESSION_ID_RE in cli-close.py; the C
# locale keeps A-Z to ASCII.
if ! (LC_ALL=C; [[ "$SESSION_ID" =~ ^[A-Za-z0-9][A-Za-z0-9_.-]{0,159}$ ]]); then
  echo "ERROR: unsafe session ID; refused without repeating it. No marker written." >&2
  exit 1
fi

mkdir -p "$PER_SESSION_DIR"

TS="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
PER_SESSION_FILE="$PER_SESSION_DIR/${SESSION_ID}.json"
LEGACY_FILE="$STATE_DIR/closing-time-completed.json"

python3 - "$SESSION_ID" "$TS" "$PER_SESSION_FILE" "$LEGACY_FILE" <<'PYEOF'
import json
import os
from pathlib import Path
import sys
import tempfile

sid, ts, per_session, legacy = sys.argv[1:5]
payload = json.dumps({"session_id": sid, "closed_at": ts}, indent=2) + "\n"

for raw_target in (per_session, legacy):
    target = Path(raw_target)
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix="closing-time-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, target)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
PYEOF

echo "closed: $SESSION_ID at $TS"
