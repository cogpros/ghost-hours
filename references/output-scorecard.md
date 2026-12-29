# Ghost Hours Output Scorecard

Run after completing a `/ghost-hours log` walkthrough to audit adherence and entry
validity. Every item is a binary YES/NO check.

## Structural Checks (all 4 must be YES)

1. **Valid JSONL session row appended:** The latest `speed` or `unlock` row in the active log (resolved via `ghost_hours_writer.resolve_log_path()`, ignoring trailing `amendment` or `retrospection` lines) parses cleanly as JSON.
2. **Public v1.0 required fields present:** The entry contains all ten required fields from `schema/session.schema.json`: `session_id`, `ts`, `date`, `type`, `entry_class`, `human_mins`, `gh_mins`, `desc`, `source`, and `schema_version` (`fwc` is optional; when present, `fwc_source` is set).
3. **Type and subtype rule holds:** `speed` entries omit `subtype`; `unlock` entries carry `subtype` in `restoration`, `bypass`, or `augmentation`.
4. **Length limits hold:** `len(desc) <= 280` characters and (if present) `len(note) <= 1000` characters.

## Flow Adherence (all 4 must be YES)

5. **One question per message:** No assistant message during `/ghost-hours log` batched two questions.
6. **Note asked immediately after FW-C when FW-C >= 5:** Matches `scripts/advance.sh` ordering before type, GH estimate, or backlog.
7. **GH estimate presented as a range with reasoning:** Included a concrete range and 1-2 sentences naming the solo path; FW-C anchor chart surfaced verbatim if the user hesitated.
8. **Verbatim note preserved:** When `note` is present, it matches the user's exact words without summarizing or editing.

## Calibration Integrity (both must be YES)

9. **Silent agent FW-C never exposed:** The agent never displayed, hinted at, or printed `fwc_eom` during logging, and no command held it (checked via `advance.sh` stdout redaction, `--blind-score-file`, and `log-ghost-hours.sh --from-state`).
10. **High-ratio sanity check fired above 25x:** When `gh_mins / human_mins > 25`, the prompt `"That's a [N]x ratio. Does that feel right?"` ran and `gh_confidence` was recorded as `"review"` (with no bogus `"gh_confidence:review"` string in `tags`).

## Verification Command

Run with Python 3 (stdlib only, no `jq` required, resolves the active log via `ghost_hours_writer.py`):

```bash
python3 - <<'PY'
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("w", Path("scripts/ghost_hours_writer.py"))
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)

entries = [e for e in w.apply_amendments(w.read_log()) if e.get("type") in ("speed", "unlock")]
assert entries, "No session entries found in active log"
last = entries[-1]
w.validate_session_entry(last)
ratio = round(last["gh_mins"] / max(last["human_mins"], 1), 1)
print("OK:", last["session_id"][:8], last["type"], last.get("subtype"), f"desc={len(last['desc'])}ch", f"ratio={ratio}x")
PY
```

## Pass / Fail

- **Pass:** All 4 Structural + all 4 Flow + both Integrity items are YES.
- **Structural fail:** Amend via `scripts/log-ghost-hours.sh --amend` or fix the writer call.
- **Item 9 fail:** Blind calibration is compromised for that session; flag or exclude that row from blind-alignment analysis.
