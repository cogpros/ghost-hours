---
name: closing-time
description: >-
  End-of-session close protocol for CLI agents (Claude Code, Grok Build,
  Antigravity agy CLI, and Codex). Binds the current session transcript,
  computes mechanical timing, logs the operator's Ghost Hours scores
  (interactive) or closes unscored (delegated), executes optional
  ~/.ghost-hours/local-steps.md, and writes a verified per-session seal.
  NOT FOR: mid-session checkpoints, pre-close audits of open items, or any
  workflow that reveals the agent's silent FW-C score before retro.
  Cite: Pollock 2026.
user-invocable: true
license: Apache-2.0
metadata:
  version: "3.0.0"
  trigger-phrase: "closing time"
triggers:
  - "closing time"
---

# Closing Time: Unified CLI Session Close

This is the single active CLI collection skill in `ghost-hours`. It supports
**Claude Code (`claude`)**, **Grok Build (`grok`)**, and **Antigravity CLI (`agy`)**,
and retains **Codex (`codex`)** transcript compatibility.

It covers both modes in one skill:
- **Interactive close (default, operator present):** one question per message during
  Ghost Hours appraisal, using operator answers directly.
- **Delegated close (when the operator explicitly delegates the whole close):**
  uses `scripts/cli-close.py` (`prepare`, `seal`) and writes no Ghost Hours row.

From 2026-12-26 the log takes only the operator's own scores. `ghost_hours_writer.py`
refuses a new row whose FW-C came from an agent.

Paths written as `[skill_dir]` refer to this skill's own directory. Measurements write
through the repository's canonical writer (`../../scripts/ghost_hours_writer.py`) to the
log resolved from `GHOST_HOURS_LOG`, `~/.ghost-hours/config.json` (`log_path`), or
`~/.ghost-hours/log.jsonl`. Seal and binding state default to `~/.closing-time/state`
(override with `CLOSING_TIME_STATE`).

## Supported CLI Runtimes

| Host | `--runtime` | Native transcript | Recorded `source` |
|---|---|---|---|
| Claude Code | `claude` | Session JSONL (`<session-id>.jsonl`) | `claude-cli` |
| Grok Build | `grok` | `<session-id>/chat_history.jsonl` + sibling `events.jsonl` | `grok-cli` |
| Antigravity CLI | `agy` | `<session-id>/.system_generated/logs/transcript.jsonl` (or `<session-id>/transcript.jsonl`) | `agy-cli` |
| Codex (compat) | `codex` | Rollout JSONL (`rollout-...-<session-id>.jsonl`) | `codex-cli` |

Identify the actual host, native session ID, and exact transcript path from runtime
context. Never substitute another session's transcript.

## Phase 0: Silent Blind FW-C

Read `[skill_dir]/references/scoring-constants.md`. Before surfacing anything to the
operator, compute your own silent blind FW-C score (1 to 10) for this session.

Never print, mention, or hint at your silent FW-C score anywhere during closing-time.
An interactive close records it as `fwc_eom` (`--fwc-eom` in `log-ghost-hours.sh`), surfaced
only during `/ghost-hours retro` after the operator provides FW-R. A delegated close keeps it
in the private binding (`--blind-score-file` or `--blind-score-stdin` in `cli-close.py`,
never on the command line).

## Phase 1: Bind and Extract Fact Sheet

Extract mechanical timing and activity from the bound session transcript:

- **Delegated mode** (binds session and locks the original blind score across retries):
  Write only the silent integer (`1` to `10`) with your file-write tool to a temporary
  private file (for example
  `${CLOSING_TIME_STATE:-$HOME/.closing-time/state}/closing-time-cli/<native-session-id>.score`),
  pass that path with `--blind-score-file`, and remove the temporary file right after
  `prepare` returns. Never pass the score on the command line or write it with a shell
  command (`echo`, `printf`, or a heredoc), which would record it in shell history.
  Programmatic callers running `cli-close.py` directly without a shell (or interactive
  TTY runs) may pass `--blind-score-stdin` instead.
  ```bash
  python3 "[skill_dir]/scripts/cli-close.py" prepare \
    --runtime <claude|grok|agy|codex> \
    --seat <your-agent-label> \
    --session-id <native-session-id> \
    --transcript <exact-transcript-path> \
    --blind-score-file <score-file-path>
  rm -f <score-file-path>
  ```
  Retain the returned binding path as `BINDING` and keep the session ID for the seal step.
  Read `fact_sheet` from the binding JSON without printing `blind_fwc`.
- **Interactive mode:**
  ```bash
  python3 "[skill_dir]/scripts/session-fact-sheet.py" \
    --runtime <claude|grok|agy|codex> \
    --session-id <native-session-id> \
    --transcript <exact-transcript-path>
  ```

If session identity, transcript binding, or conversational timestamps fail validation,
stop before logging or sealing and report the exact failure. Never fabricate timing.

## Phase 2: Capture, Clarify, and Record Notes

1. Summarize session intent, completed work, decisions, and open threads into your local
   daily notes file (default `~/.closing-time/memory/YYYY-MM-DD.md`, or your configured
   notes target). Append; do not overwrite existing sections.
2. Triage open threads: finish quick authorized loose ends, note blockers or parked
   items, and track remaining work in your task system without duplicating existing items.
3. Save any substantial written creative output in full in your notes directory rather
   than summarizing it away.

## Phase 3: Measure (Ghost Hours)

Use `[skill_dir]/references/scoring-constants.md` and the root taxonomy (`../../SKILL.md`).

### Interactive Appraisal (Operator Present)

Ask **one question per message** and wait for the answer before moving on.

1. Show the mechanical fact sheet (wall clock, idle gaps, mechanical Human, Agent, and
   Hugr time, activity, and auto-classification).
2. Ask: `"Human time mechanical was X min. Edit if you were thinking offline; else accept."`
   Recompute Hugr time (`Human + Agent`) if adjusted.
3. Suggest a drift state from `scoring-constants.md` and ask:
   `"I'd call this drift '[suggestion]'. Confirm or override?"`
4. Ask: `"How heavy was this? (1-10)"` (surface the anchor chart from
   `scoring-constants.md` if needed).
5. If FW-C >= 5, ask: `"Want to say anything about why?"` Record the answer verbatim
   with zero editing or summarizing.
6. If configured augmentation skills fired, confirm:
   `"Auto-classified augmentation because [skills] fired. Confirm or override?"`
   Otherwise ask: `"Could this have happened without AI?"`
   - YES -> `type = "speed"`.
   - NO -> `type = "unlock"`. If `event_label` is set in `~/.ghost-hours/config.json`, ask:
     - `"Is this something you could do before [event_label]?"` (YES -> `restoration` + `recovery_tag`)
     - Otherwise `"Could you have learned to do this before [event_label]?"` (YES -> `bypass` + `recovery_tag`; NO -> `augmentation`)
     Without `event_label`, set `subtype = "augmentation"`.
7. Give a Ghost Hours range with 1-2 sentences of counterfactual reasoning using the
   type's frame from `scoring-constants.md`, and ask: `"Where does that feel right?"`
   If `gh_mins / hugr_mins` exceeds the type ceiling, ask:
   `"That's [N]x for [type]. Ceiling is [Y]x. Does that feel right?"`
8. Ask: `"How long was this waiting? (months, or 0 if new)"`
9. Save the populated fact sheet under `${CLOSING_TIME_STATE:-$HOME/.closing-time/state}/fact-sheets/<session-id>-<YYYYMMDD-HHMMSS>.md`.
10. Log the canonical Ghost Hours v1.0 entry via `../../scripts/log-ghost-hours.sh`:
    ```bash
    bash "[skill_dir]/../../scripts/log-ghost-hours.sh" \
      --type <speed|unlock> \
      --hugr <hugr_mins> \
      --gh <gh_mins> \
      --desc "<summary <= 280 chars>" \
      --source <claude-cli|grok-cli|agy-cli|codex-cli> \
      --fwc <score> \
      --fwc-eom <silent-score> \
      --fwc-source operator \
      [--subtype <restoration|bypass|augmentation>] \
      [--backlog <months>] \
      [--note "<verbatim operator words>"] \
      [--tags "<comma-separated tags>"] \
      [--project <name>]
    ```

### Delegated Close (Explicit Operator Delegation)

Ask no scoring questions and write no Ghost Hours row. An unscored session is a gap in the
log, never a place for an agent's estimate of FW-C, GH, type, or backlog.

1. Save the binding's `fact_sheet` text under
   `${CLOSING_TIME_STATE:-$HOME/.closing-time/state}/fact-sheets/<session-id>-<YYYYMMDD-HHMMSS>.md`
   with an `UNSCORED: DELEGATED CLOSE` heading. Keep the session ID in it, and add no scores.
2. Continue to Phase 4.

If the operator gives FW-C, type, and a time estimate in their own words anyway, switch to
the interactive close: log those answers with its step 10 and use its seal in Phase 5.

## Phase 4: Local Post-Log Steps Hook

After Phase 3, once the Ghost Hours log step has succeeded in an interactive close, check
whether `~/.ghost-hours/local-steps.md` exists on disk.

- **If `~/.ghost-hours/local-steps.md` exists:** read it and follow its instructions
  before sealing the session. A delegated close has no Ghost Hours row, so skip any part of
  a local step that links or checks one, and do the rest.
- **If `~/.ghost-hours/local-steps.md` does not exist:** continue straight to Phase 5.

Keep personal or install-specific post-log rules in `~/.ghost-hours/local-steps.md`,
outside this public repository.

## Phase 5: Seal

Write the per-session seal only after any local post-log steps have succeeded and, in an
interactive close, the Ghost Hours log step has too.

- **Delegated mode:**
  ```bash
  python3 "[skill_dir]/scripts/cli-close.py" seal \
    --binding "$BINDING" \
    --fact-sheet <saved-fact-sheet.md>
  ```
- **Interactive mode:**
  ```bash
  bash "[skill_dir]/scripts/mark-closed.sh" "<native-session-id>"
  bash "[skill_dir]/scripts/adapters/emit-event.sh" \
    closing-time closing_time_emitted "<native-session-id>" \
    "fwc_captured=true gh_entry_id=<session-id>" ghost-hours
  ```

Never push remote git branches automatically without explicit operator approval.
Return a concise completion summary covering runtime, session ID, fact-sheet path,
HH/GH and FW-C (or, when delegated, mechanical time and `unscored`), local post-log step
status (if run), and seal timestamp, keeping the blind score private.

## Rules

- Never display the agent's silent blind FW-C score during closing-time.
- Never batch interactive Ghost Hours questions; keep one question per message.
- Never fabricate timing or operator quotes.
- Never log a score, type, or time estimate the operator did not give.
- In an interactive close, never write a seal before a canonical Ghost Hours entry is persisted.
- If the operator cancels mid-flow, abort without writing a log entry or seal.

## Dependencies

- Python 3.10+ (standard library only), `bash`
- Bundled scripts in `[skill_dir]/scripts/`: `session-fact-sheet.py`, `cli-close.py`,
  `mark-closed.sh`, `adapters/emit-event.sh`
- Core writer in `../../scripts/ghost_hours_writer.py` and `../../scripts/log-ghost-hours.sh`

Pollock 2026.
