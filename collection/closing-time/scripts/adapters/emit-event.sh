#!/usr/bin/env bash
# Adapter: emit a closing-time completion event to an upstream bus or local JSONL fallback.
# Set CLOSING_TIME_UPSTREAM_DIR to delegate to an executable emit-event.sh; otherwise
# appends to $HOME/.closing-time/events.jsonl.
#
# Copyright 2026 Dustin Pollock. Licensed under Apache 2.0.
set -euo pipefail

UPSTREAM_DIR="${CLOSING_TIME_UPSTREAM_DIR:-}"
UPSTREAM="$UPSTREAM_DIR/emit-event.sh"
if [[ -n "$UPSTREAM_DIR" && -x "$UPSTREAM" ]]; then
  exec "$UPSTREAM" "$@"
fi

mkdir -p "$HOME/.closing-time"
python3 - "$HOME/.closing-time/events.jsonl" "$@" <<'PYEOF'
import datetime
import json
import os
import sys

out_path = sys.argv[1]
args = sys.argv[2:]
record = {
    "ts": datetime.datetime.now().astimezone().isoformat(),
    "source": args[0] if len(args) > 0 else "",
    "type": args[1] if len(args) > 1 else "",
    "subject": args[2] if len(args) > 2 else "",
    "body": args[3] if len(args) > 3 else "",
    "topic": args[4] if len(args) > 4 else "",
}
with open(out_path, "a", encoding="utf-8") as handle:
    handle.write(json.dumps(record) + "\n")
if sys.platform != "win32":
    os.chmod(out_path, 0o600)
PYEOF
