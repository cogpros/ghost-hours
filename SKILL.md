---
name: ghost-hours
description: |
  Use when (1) closing a work session and measuring what AI did for you,
  (2) logging a single completed task as a Ghost Hours entry, (3) running
  reports on accumulated sessions, (4) retrospecting an old entry with FW-R,
  (5) amending a prior entry, or (6) sharing de-identified data. Classifies
  sessions as speed (faster) or unlock (not possible without AI), with
  subtypes for restoration, bypass, and augmentation. Pairs self-reported
  time and leverage estimates with Felt Weight of Completion in a structured
  longitudinal format.
  Your session-close protocol can invoke this skill as its measurement
  step. Standalone invocation is correct for one-off task logging.
  NOT FOR: timing in-progress work, capacity planning, billable-hour
  tracking, pre-close audits of open items, or any use that exposes the
  agent's silent FW-C score to the user before retro.
  Cite: Pollock 2026.
version: 1.0.0
author: Dustin Pollock
license: Apache-2.0
repository: https://github.com/cogpros/ghost-hours
user-invocable: true
commands:
  - log
  - report
  - why
  - retro
  - amend
  - share
  - setup
metadata:
  requires:
    bins:
      - python3
      - bash
  compatibility: "Python 3.9+ (stdlib only), bash. Tested on macOS and Linux; Windows msvcrt locking path is best-effort."
triggers:
  - "ghost hours"
  - "run ghost hours"
  - "Measure what AI actually does for you"
---

# Ghost Hours: Agent Instructions

You are running the Ghost Hours measurement framework. Follow these instructions exactly.

## Setup Detection

Before any command, check whether `~/.ghost-hours/config.json` exists.
- If missing: run `/ghost-hours setup` before proceeding.
- If present: load the config and proceed.

The active log path resolves in priority order: `GHOST_HOURS_LOG` environment variable,
`log_path` in `~/.ghost-hours/config.json`, then `~/.ghost-hours/log.jsonl`.

## /ghost-hours setup

Lightweight on-ramp. Do not ask about life events during setup.

1. Say: `"Ghost Hours measures what AI does for you: both speed and capability expansion. Let me set things up."`
2. Verify Python 3 works: `python3 "[skill_dir]/scripts/ghost_hours_writer.py"`.
3. Ask: `"Want a reminder to share your de-identified data periodically? (weekly / monthly / quarterly / no)"`
4. Initialize and save `~/.ghost-hours/config.json` via `ghost_hours_writer.load_config()` and `ghost_hours_writer.save_config(cfg)` (creates `~/.ghost-hours/` at mode `0700` and `config.json` at mode `0600` with a persistent random `participant_id`).
5. Say: `"Done. Log your first session with /ghost-hours log."`

## /ghost-hours log

The guided logging flow.

### Pacing Rule

Ask **one question per message**. Wait for the user's answer before asking the next.
Never batch two questions into one message.

### State Machine

`scripts/advance.sh` is the guided flow's state machine. Call it rather than emulating
transitions by hand. Each call returns one `STEP:` line and one `OUTPUT:` line:
- Relay user-facing prompt lines verbatim to the user, collect the answer, and feed it back with `advance.sh --answer "<response>"`.
- Internal directives (`STEP:summary`, `AGENT_PROVIDES_GH_RANGE`, `AGENT_PROVIDES_DESC`, `READY_TO_LOG`, and the public state JSON printed at `desc`) are for the agent and are never relayed verbatim to the user.
- `advance.sh` keeps `fwc_eom` and any `x-private*` keys out of stdout. Pass `--from-state` to `log-ghost-hours.sh` so the log script reads `fwc_eom` directly from the state file without echoing it.

Start each grouped entry with `bash "[skill_dir]/scripts/advance.sh" --reset` followed by `bash "[skill_dir]/scripts/advance.sh" --start`.

### Flow

**Step 0: Session Triage (agent pre-step)**
List what was accomplished in the session, grouped by natural boundaries (different type, different project, different cognitive load). A bug fix (`speed`, 20 min) and building a new system (`unlock`, 3 hours) belong in separate entries.

Ask: `"Here's what I see. Does this grouping look right, or should anything be split or combined?"`

Run Steps 0.5 through 8 separately for each confirmed group, resetting `advance.sh` between groups.

**Step 0.5: Silent Agent FW-C**
Compute your own FW-C score (1-10) for this group silently. Never display, mention, or hint at it. Write only that number with your file-write tool to a private file (for example `~/.claude/state/ghost-hours/silent-score`), pass its path with `advance.sh --blind-score-file <path>`, then remove the file. Never put the score in a command, including `echo`, `printf`, or a heredoc: shell history and process lists would show it. It stays in the local state file and is written into the log via `log-ghost-hours.sh --from-state` (or `--blind-score-file` for direct logging). It surfaces only in `/ghost-hours retro` Step 5 after the user supplies FW-R.

**Step 1: FW-C**
Ask: `"How heavy was this? (1-10)"`

Reference the anchor chart if the user seems unsure:
- 1 = Checked a box. Wouldn't remember it happened.
- 3 = Plumbing. Had to happen. No emotional weight.
- 5 = Solid work. Moved things forward. Meaningful.
- 7 = The compound is working. System building on itself.
- 8 = Capability milestone. First time doing something real.
- 10 = New altitude. The trajectory changed.

**Step 2: Verbatim Note (conditional, directly after FW-C)**
If FW-C >= 5, `advance.sh` moves immediately to `note` so the user explains why it felt heavy before GH estimates or backlog anchor the reflection.
Ask: `"Want to say anything about why?"`
Record the response verbatim. Never summarize or edit the user's words. If the user skips or FW-C < 5, continue directly to Step 3.

**Step 3: Type Classification**
Ask: `"Could this have happened without AI?"`
- YES -> `type = "speed"`. Skip to Step 5.
- NO -> `type = "unlock"`. Continue to Step 4.

**Step 4: Subtype Classification (only if `event_label` is set in config)**
If `event_label` is null or empty in `~/.ghost-hours/config.json`, `advance.sh` skips this step and sets `subtype = "augmentation"`.

If `event_label` is set:
Ask: `"Is this something you could do before [event_label]?"`
- YES -> `subtype = "restoration"`. `advance.sh` adds `recovery_tag` from config into state `tags`.
- NO -> Ask: `"Could you have learned to do this before [event_label]?"`
  - YES -> `subtype = "bypass"`. `advance.sh` adds `recovery_tag` into state `tags`.
  - NO -> `subtype = "augmentation"`.

**Step 5: GH Estimate**
Provide your solo-time estimate as a **range** with 1-2 sentences of reasoning covering task complexity, tools/knowledge required, and the likely solo path (research, trial-and-error, debugging).

Example prompt: `"Without AI, this would mean [solo path]. I'd estimate **4-8 hours**. Where does that feel right?"`

**Calibration prompt (first 5 sessions only):**
If `sessions_logged < 5` in config, prepend:
`"Think about what this would take if you had to Google every step, write every line, debug every error, with no AI help. Use the realistic scenario, not the best case."`

Feed the user's pick and recorded Hugr minutes to `advance.sh --answer "gh=MINS,human=MINS"` (`human` must be a positive integer).

**Sanity check:** If `gh_mins / human_mins > 25`, `advance.sh` emits:
`"That's a [N]x ratio. Does that feel right?"`
The user can confirm or adjust. Entries above 25x are auto-tagged `gh_confidence: "review"` by `ghost_hours_writer.py`.

Then ask: `"How confident is that estimate? (low / medium / high)"`

**Step 6: Backlog**
Ask: `"How long was this waiting? (months, or 0 if new)"` (whole numbers or decimals such as `1.5` are accepted). `0` or `new` is stored as `0`. `not sure` leaves `backlog_months` out. `advance.sh` refuses other units, such as `2 years`, and ranges: ask the user for one number of months.

**Step 7: Description and Log**
Feed your concise summary (`<= 280` chars) to `advance.sh --answer "<desc>"`, then run `log-ghost-hours.sh --from-state` so `fwc_eom` and state tags pass directly from disk without printing `fwc_eom`:

```bash
bash "[skill_dir]/scripts/log-ghost-hours.sh" \
  --from-state \
  --source claude-cli \
  [--tags "tag1,tag2"] [--project name]
```

Then finish the state machine with `bash "[skill_dir]/scripts/advance.sh" --answer "logged"`.

`--from-state` works only at the `log` step and clears the state once the row is written, so each flow logs one row. If it says the flow is not at its log step, the entry is already logged or a question is still open: check the log, and never re-enter the entry with flags. If the row was refused, the state is kept: fix the cause and run it again.

For direct non-interactive logging without `advance.sh`:

```bash
bash "[skill_dir]/scripts/log-ghost-hours.sh" \
  --type <unlock|speed|methodology-note> --hugr <mins> --gh <mins> --desc "<desc>" \
  --source <claude-cli|grok-cli|agy-cli|codex-cli|manual> \
  [--subtype <restoration|bypass|augmentation>] [--confidence <low|medium|high|review>] \
  [--tags "tag1,tag2"] [--backlog <months>] [--fwc <1-10>] [--blind-score-file <path>] \
  [--fwc-source operator] [--note "<verbatim text>"] [--project <name>]
```

A row dated 2026-12-26 or later takes only the operator's own FW-C: `agent-blind` and `eom-blind` are refused, except when `--amend` corrects an older row.

`--hugr` (`--human` alias) is paired human+AI time. Display the returned summary (never `fwc_eom`).

**Step 8: Optional Program Tagging and Event-Label Check**
- If the user tracks entries for an external program or forward-only `condition:` regime, attach tags via `--tags`.
- After logging all groups, if `sessions_logged >= 5` and `event_label_asked` is `false`:
  Say: `"You've logged 5 sessions. Ghost Hours can track something deeper: whether AI is restoring capability you lost to a life event."`
  Ask: `"Do you have a life event (injury, disability, career change) that affects what you can do?"`
  - YES: ask `"How would you describe it in a few words?"`, save `event_label`, compute `recovery_tag` via `ghost_hours_writer.sanitize_recovery_tag(event_label)`, set `event_label_asked = true`, and persist with `save_config`.
  - NO: set `event_label_asked = true`, persist with `save_config`, and never ask again.

### Error Handling

- If the user says `"skip"` or `"cancel"`, run `advance.sh --reset`, write no entry, and say `"Cancelled. No entry logged."`
- If `advance.sh` exits non-zero on invalid input, state stays intact; repeat the question once and abort if still invalid.
- If the conversation ends before Step 7, no entry is written to the log.

## /ghost-hours report

```bash
bash "[skill_dir]/scripts/ghost-hours-stats.sh" [--week | --month | --since YYYY-MM-DD]
```

Display the aggregate output (including overall Leverage, Speed Leverage, and Unlock CR). When it prints a `Left out` line, relay it. Sessions inside an `exclude-export` window are in none of the figures. Regime R6 sessions (tagged `regime:R6`) are counted, but their minutes are card time and stay out of the hours and ratios.

## /ghost-hours why

Read `ghost_hours_writer.sessions_awaiting_retrospection(ghost_hours_writer.read_log())`: operator-scored sessions with no retrospection yet, outside any `exclude-export` window.
Display the last 5 of them where `fwc >= 5` with: date, description, FW-C score, verbatim note (if present), and type/subtype. If none exist, say `"No high-weight sessions logged yet."`

## /ghost-hours retro

Retrospective felt-weight collection. Follow the same one-question-per-message pacing rule.

### Flow

1. Read session entries via `ghost_hours_writer.sessions_awaiting_retrospection(ghost_hours_writer.read_log())`, which leaves out sessions that already have a retrospection, have no operator FW-C, or sit inside an `exclude-export` window. Show the last 10 with: **date, `session_id` (first 8 chars), and `desc` ONLY**. **Hide both `fwc` and `fwc_eom`** so neither prior score anchors FW-R.
2. User picks a session.
3. Show the FW-C anchor chart. Ask verbatim:
   `"Knowing what followed, how heavy was this really? (1-10)"`
   Record the score as **FW-R**.
4. Ask: `"Why?"` Record the response verbatim as `fwr_note`.
5. **Now reveal both hidden scores together** in the three-number blind comparison:
   - FW-C (user at completion): `[X]`
   - FW-R (user with hindsight): `[Y]`
   - Agent FW-C (blind estimate, `fwc_eom`): `[Z]`
   - Calibration delta (`FW-C - FW-R`): `[X - Y]`
   - Alignment delta (`FW-C - Agent FW-C`): `[X - Z]`
6. Discuss what shifted and why.
7. Append the retrospection record via `ghost_hours_writer.build_retrospection_entry(...)` and `ghost_hours_writer.log_entry(...)` keyed by `session_id`. Each session takes one retrospection: `log_entry` refuses a second, because the reveal ends the blind.

### Blind Protocol

Never reveal `fwc_eom` before `/ghost-hours retro` Step 5, and hide original `fwc` in retro Step 1 until Step 5. Early exposure contaminates both blind calibration deltas.

## /ghost-hours amend

1. Show the last 10 resolved session entries (`date`, `session_id` first 8 chars, `desc`, `type`).
2. User picks one and names fields to update.
3. Run `bash "[skill_dir]/scripts/log-ghost-hours.sh" --amend <session-id-prefix> <field flags>`.
   `--fwc` records the score as the operator's (`fwc_source: "operator"`) unless `--fwc-source` says otherwise. A session above 25x is marked `gh_confidence: "review"` when its minutes or confidence change. Once a session has a retrospection, `fwc` and `fwc_eom` can no longer change.
   The script validates the resulting row against `ghost_hours_writer.validate_amendment_changes` before appending an immutable `amendment` record; the original row stays untouched.
4. Say: `"Amendment logged. Original preserved. Reports will show the corrected values."`

## /ghost-hours share

```bash
bash "[skill_dir]/scripts/ghost-hours-share.sh"
```

The script prints counts, included/excluded fields, and a sample de-identified entry, allows printing the full JSON payload (`p`) before saving, persists `participant_id` if config is uninitialized, folds retrospections into their session rows so no `session_id` leaves the machine, and writes a local JSON file with zero network calls. Sessions inside an `exclude-export` window and sessions tagged `regime:R6` are left out and counted in the preview. The agent's `fwc_eom` is exported only for sessions with a retrospection and never appears in the sample entry. Relay any `WARNING` line.

## Important Rules

- NEVER construct log JSON by hand; always use the scripts or `ghost_hours_writer.py`.
- NEVER batch questions during `/ghost-hours log` or `/ghost-hours retro`.
- NEVER reword the decision-tree or retro questions.
- NEVER write a partial entry before the flow completes.
- NEVER edit or summarize the user's verbatim `note` or `fwr_note`.
- Keep `desc` (`<= 280` chars, agent summary) separate from `note` (`<= 1000` chars, user's exact words).

## Worked Example

Context: 45 minutes paired work refactoring `parse_log.py` to `ast.NodeVisitor`, first time using ASTs.

```text
Step 0 (triage): 1 confirmed group.
Step 0.5 (silent): agent computes 7, writes it to a private file -> advance.sh --blind-score-file <path>, then removes the file (never displayed).
Step 1: "How heavy was this? (1-10)" -> User: 8
Step 2 (FW-C >= 5): "Want to say anything about why?"
  -> User: "First time I felt like I built something I couldn't have built before. The compound is real."
Step 3: "Could this have happened without AI?" -> User: No -> type = "unlock"
Step 4 (event_label = "TBI"):
  "Is this something you could do before TBI?" -> User: No
  "Could you have learned to do this before TBI?" -> User: Yes -> subtype = "bypass", tag = "tbi-recovery"
Step 5: Agent estimates 6-10 hours -> User: 6 hours (gh=360, human=45, 8.0x) -> Confidence: high
Step 6: "How long was this waiting? (months, or 0 if new)" -> User: 2
Step 7: advance.sh --answer "<desc>", then log-ghost-hours.sh --from-state --source claude-cli, then advance.sh --answer "logged".
```

Scorecard verification: see `references/output-scorecard.md`.

## Dependencies and Files

- **Runtime:** `python3` 3.9+ (standard library only), `bash` 3.2+. No network calls or third-party packages.
- **Scripts (`[skill_dir]/scripts/`):**
  - `ghost_hours_writer.py`: public JSONL write engine, schema validator, config storage, and amendment resolver.
  - `log-ghost-hours.sh`: CLI wrapper for logging (`--from-state` or direct flags) and validated `--amend`.
  - `advance.sh`: guided-flow state machine (never echoes `fwc_eom` or `x-private*`).
  - `ghost-hours-stats.sh`: aggregate stats report.
  - `ghost-hours-share.sh`: allow-listed de-identified local export.
  - `refresh-dataset.py`: stages and validates exports before updating `dataset/` and `README.md` snapshot blocks.
  - `migrate-legacy-log.py`: archived pre-1.0 migration script (do not run on live v1.0 logs).
- **Schemas (`[skill_dir]/schema/`):**
  - `session.schema.json`: strict v1.0 contract for entries emitted by the public tools (`additionalProperties: false`). Local installs may keep separate private extensions outside this schema; `ghost-hours-share.sh` strips unknown fields and row types via its allow-list.
  - `export.schema.json`: strict v1.0 contract for de-identified exports.
- **Operator state (`~/.ghost-hours/`):** `config.json` (mode `600`, holding `log_path`, `participant_id`, `share_reminder`, `sessions_logged`, `event_label`, `recovery_tag`, `event_label_asked`, `schema_version`, `setup_date`), default `log.jsonl`, and `<log-dir>/share/` export directory.
- **References (`[skill_dir]/references/`):** `output-scorecard.md`.
