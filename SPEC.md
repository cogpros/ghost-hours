# Ghost Hours: Open Source Skill Specification

**Version:** 1.0.0
**Author:** Dustin Pollock
**Status:** Stable v1.0 public contract (reviewed and refreshed 2026-12-16).

---

## What This Is

Ghost Hours is an open-source skill and CLI toolkit for recording AI-assisted work sessions in a structured, append-only JSONL log.

It separates sessions into **speed** (faster completion of work you could already do) and **unlock** (work you report could not happen without AI, subdivided into `restoration`, `bypass`, and `augmentation`), pairing self-reported time and leverage estimates with **Felt Weight of Completion (FW-C)** and hindsight **Felt Weight at Retrospection (FW-R)**.

### Claim Boundaries: Two-Tier Framing

To keep empirical claims honest alongside ambitious research questions, this specification separates what the repository establishes from what remains under test:

#### Tier 1: Autoethnographic Substrate (Established Here)
- A contemporaneous, append-only `n=1` autoethnographic log (`ANON-001`) documenting lived AI-assisted work across time, preserving original rows and drift.
- Structured self-reported estimates (`gh_mins`, `backlog_months`), recorded paired durations (`human_mins`), operator classifications (`speed`/`unlock`), and blind three-way felt-weight deltas (`ΔFW-calibration = FW-C - FW-R` and `ΔFW-alignment = FW-C - fwc_eom`).
- **What Tier 1 supports:** existence claims ("this workflow, classification pattern, and blind calibration log occurred in one documented case") and concrete hypothesis generation.

#### Tier 2: Falsifiable Hypotheses Under Test (Unproven)
Each ambitious research thesis stays explicit here with what would disconfirm it:

| Hypothesis | Claim under test | Disconfirmation condition |
|---|---|---|
| **H-Recovery** | Repeated `unlock/restoration` entries transitioning later to `speed` track functional recovery over time. | Independent clinical or functional assessments remain flat or decline while self-reported unlocks shift to `speed`. |
| **H-Process (Freestyle)** | An engineered cognitive-prosthetic process outperforms bare-chat improvisation on the same model (pre-registered in [`experiments/freestyle-reproduction-design.md`](experiments/freestyle-reproduction-design.md)). | Blind-graded outcomes on the pre-registered task battery show the bare-chat arm matches or beats the prosthetic arm (`H0`, published with equal prominence). |
| **H-Calibration** | Blind agent estimates (`fwc_eom`) and completion ratings (`FW-C`) converge toward hindsight ratings (`FW-R`) over longitudinal use. | Accumulated `FW-R` rows show `|FW-C - FW-R|` or `|fwc_eom - FW-R|` failing to narrow or diverging systematically. |

---

## Positioning

**Name:** Ghost Hours
**Tagline:** Measure what AI actually does for you.
**Publisher:** Dustin Pollock
**License:** Apache 2.0 with copyright held by Dustin Pollock
**Repository:** `cogpros/ghost-hours` (GitHub)
**Citation:** Pollock, D. (2026). The Ghost Hours Framework: A Mathematical Model for Measuring AI-Assisted Human Output and the Experience of Capability Expansion. Dustin Pollock.

---

## The Taxonomy

### Session Types

| Type | Definition |
|------|-----------|
| **Speed** | Task could have been completed without AI. AI made it faster. |
| **Unlock** | Task could not have been completed without AI. Knowledge barrier, complexity barrier, or accumulated inaction blocked it. |

### Unlock Subtypes

| Subtype | Definition | Tag |
|---------|-----------|-----|
| **Restoration** | Had the capability, lost it to injury/disability/life event, AI gave it back. | tbi-recovery (or user-defined) |
| **Bypass** | Could have learned it before the disabling event, but the event blocked the learning path. AI routes around the gap. | tbi-recovery (or user-defined) |
| **Augmentation** | Could neither do nor learn this before the event (or no life event is configured). AI grants a new capability. | (none) |

### Why This Distinction Matters

Standard productivity logs focus on speed. Ghost Hours records the operator's distinction between faster execution (`speed`) and capability expansion (`unlock`: `restoration`, `bypass`, `augmentation`). For disability and rehabilitation contexts, logging `restoration` vs `bypass` provides a structured self-report signal for Tier-2 longitudinal hypothesis testing alongside independent clinical measures.

---

## Core Metrics

| Symbol | Name | Measurement type | Definition |
|--------|------|------------------|------------|
| HH | Hugr Hours | Recorded duration (`human_mins`) | Paired human+AI time spent working (stored in minutes, displayed in hours). [Regime R6](#regime-r6-card-time-from-2026-12-26) rows store card time instead. |
| GH | Ghost Hours | Self-reported estimate (`gh_mins`) | Estimated time a human working alone would need for the same output. |
| GH / HH | Leverage ratio | Derived ratio | `GH / HH` across all sessions or across speed sessions. Cumulative ratio is never called CR. |
| CR | Conjure Rate | Derived ratio | `GH / HH` for `unlock` sessions only. |
| BM | Backlog Months | Self-reported estimate | Perceived months the task waited undone. |
| BW | Backlog Weight | Derived (`sqrt(BM / 12)`) | Sub-linear dampening of long backlog estimates (rounded to 4 decimals). |
| FW-C | Felt Weight of Completion | Self-reported 1-10 | Felt weight recorded at session completion. |
| FW-R | Felt Weight at Retrospection | Self-reported 1-10 | Same scale scored later with hindsight. |
| `fwc_eom` | Blind Agent FW-C | Blind agent estimate 1-10 | Computed silently before operator FW-C; revealed only in retro Step 5. |
| `ΔFW-calibration` | Calibration delta | Derived (`FW-C - FW-R`) | Positive = felt heavier at completion than in hindsight. |
| `ΔFW-alignment` | Alignment delta | Derived (`FW-C - fwc_eom`) | Positive = operator rated heavier than the agent's blind guess. |

### FW-C Anchor Points

| Score | Anchor |
|-------|--------|
| 1 | Checked a box. Wouldn't remember it happened. |
| 3 | Plumbing. Had to happen. No emotional weight. |
| 5 | Solid work. Moved things forward. Meaningful. |
| 7 | The compound is working. System building on itself. |
| 8 | Capability milestone. First time doing something real. |
| 10 | New altitude. The trajectory changed. |

These anchors are examples for within-user calibration. Early `ANON-001` data showed ceiling clustering at `FW-C = 10` (36 of 94 rated sessions, 38%, in the initial 31-day window), suggesting possible upper-end compression during initial onboarding.

---

## Data Schema and Contract Boundary

### Public Contract vs Local Extensions

- **`schema/session.schema.json`** (`additionalProperties: false`) is the strict v1.0 contract for entries written by the public tools in this repository (`scripts/ghost_hours_writer.py`, `scripts/log-ghost-hours.sh`).
- Local installations may maintain private extension fields or sidecar record types in a private log outside this schema; `scripts/ghost-hours-share.sh` reads through an explicit allow-list (`KEEP_FIELDS` / `RETRO_KEEP`) and drops all unknown keys and unknown row types so emitted exports always conform to `schema/export.schema.json`.
- **Log location priority:** `GHOST_HOURS_LOG` environment variable > `log_path` in `~/.ghost-hours/config.json` > `~/.ghost-hours/log.jsonl`.

### Session Entry Example

```json
{
  "session_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "schema_version": "1.0",
  "ts": "2026-03-15T04:48:29Z",
  "date": "2026-03-15",
  "type": "unlock",
  "subtype": "restoration",
  "entry_class": "human",
  "human_mins": 120,
  "gh_mins": 2400,
  "gh_confidence": "medium",
  "desc": "Short description of what was accomplished",
  "tags": ["tbi-recovery", "code"],
  "backlog_months": 24.0,
  "backlog_weight": 1.4142,
  "fwc": 8,
  "fwc_source": "operator",
  "fwc_eom": 7,
  "note": "Verbatim reflection in the user's own words",
  "project": "optional-project-name",
  "source": "claude-cli"
}
```

### Required Session Fields

| Field | Type | Description |
|-------|------|-------------|
| `session_id` | UUID v4 string | Unique session identifier used to link retrospections and amendments. |
| `ts` | ISO 8601 UTC | Write timestamp in UTC. |
| `date` | `YYYY-MM-DD` | Local calendar day (canonical day key; never derive from UTC `ts`). |
| `type` | `"speed"`, `"unlock"`, `"methodology-note"` | Session record type. |
| `entry_class` | `"human"`, `"scheduler"`, `"artifact"` | Derived from `source` via `ENTRY_CLASS_MAP` (`agy-cli`, `claude-cli`, `codex-cli`, `grok-cli`, `buzz-stack`, `cli`, `manual` -> `human`; `cron`, `scheduler` -> `scheduler`; unknown -> `artifact`). |
| `human_mins` | integer >= 0 | Recorded paired working minutes; active card minutes on [Regime R6](#regime-r6-card-time-from-2026-12-26) rows. |
| `gh_mins` | integer >= 0 | Estimated solo minutes. |
| `desc` | string (`<= 280` chars) | Concise agent/operator summary. |
| `source` | string | Tool or runtime identifier. |
| `schema_version` | string | `"1.0"`. |

### Optional Session Fields

| Field | Type | Description |
|-------|------|-------------|
| `subtype` | `"restoration"`, `"bypass"`, `"augmentation"` | Required when `type == "unlock"`; forbidden otherwise. |
| `gh_confidence` | `"low"`, `"medium"`, `"high"`, `"review"` | Confidence rating; automatically set to `"review"` when `gh_mins / max(human_mins, 1) > 25`, both when a session is logged and when an amendment changes its minutes or confidence. |
| `tags` | `string[]` | Free-form tags (`condition:` prefix reserved for forward-only regime tags). `exclude-export` and `exclude-window:` on a methodology note [leave sessions out](#export-exclusion-windows), and `regime:R6` marks a session [measured in card time](#regime-r6-card-time-from-2026-12-26). All tags are stripped on export. |
| `backlog_months` | number >= 0 | Perceived backlog in months. `0` means new work; the field is absent when the question was not answered. Rows logged before 2026-12-31 may omit it for new work too. |
| `backlog_weight` | number >= 0 | Derived `round(sqrt(backlog_months / 12), 4)`. |
| `fwc` | integer 1-10 | Felt Weight of Completion. |
| `fwc_source` | `"operator"`, `"agent-blind"`, `"eom-blind"` | Provenance of `fwc`. Exports normalize `"eom-blind"` to `"agent-blind"`. Both agent values appear only on rows dated before 2026-12-26: `log_entry` and `validate_amendment_changes` refuse them on later rows. |
| `fwc_eom` | integer 1-10 | Silent blind agent FW-C estimate (field name retained for compatibility). |
| `note` | string (`<= 1000` chars) | Operator's verbatim reflection. |
| `project` | string | Optional local project label (stripped on export). |
| `seat` | string | Optional local agent seat label (stripped on export). |

### Condition Tagging

Ghost Hours logs one pair's output over time. Some questions test whether the same human produces different outcomes under a different process binding them to the machine (Kasparov, 2010, on freestyle chess: "Weak human + machine + better process was superior to ... a strong human + machine + inferior process.").

- Convention: at most one `condition:<name>` tag per entry (for example `condition:full-stack` vs `condition:bare-chat`), recorded at log time.
- **Forward-only rule:** never backfill `condition:` tags onto historical rows. When adopting condition tagging over an existing log, append one dated `methodology-note` declaring the prior regime and stating that per-entry tagging begins going forward. Keep declared-regime rows analytically distinct from contemporaneously tagged rows.

### Export Exclusion Windows

A pilot can write rows that should not be read as ordinary measurements. A `methodology-note` takes them out of published figures without editing or deleting them:

- Tag the note with `exclude-export` and at least one `exclude-window:YYYY-MM-DD..YYYY-MM-DD` (both days included).
- `speed` and `unlock` rows with `source: "infinitary"` and a `date` inside a window are left out of `ghost-hours-share.sh`, `refresh-dataset.py`, `ghost-hours-stats.sh`, and the `/ghost-hours retro` and `/ghost-hours why` listings, along with any retrospection of those rows. Rows from every other source stay, and so does the note.
- The export preview and the stats report print how many sessions they left out.
- An `exclude-export` note with a missing, malformed, or reversed window, or an `infinitary` session whose date cannot be read while an exclusion window is active, stops the export and the report with an error, so a mistyped tag or date cannot publish excluded rows. Nothing is written.

`split_export_excluded()` in `scripts/ghost_hours_writer.py` applies the rule for all five.

### Regime R6: Card Time (from 2026-12-26)

From 2026-12-26, sessions run through a task-card app (`source: "infinitary"`) are measured on a different clock. The operator hands work to agents and answers their cards, so paired working time no longer describes what the work cost the operator. A private capture tool outside this repository writes these rows and tags each one `regime:R6`.

- **`human_mins` is card time.** It adds up the time from when the operator sees a card to their next answer, capped at 10 minutes per sighting. Each second counts once, even with several cards open. The total is rounded to whole minutes, with a minimum of 1. Agent running time is never included.
- **`gh_mins` is a band, not a point estimate.** The operator picks a time band for doing the work without AI, and the row stores one fixed value for that band:

| Band | `gh_mins` |
|---|---:|
| Under 15 minutes | 9 |
| 15 to 60 minutes | 30 |
| 1 to 4 hours | 120 |
| 4 to 8 hours | 340 |
| 1 to 5 working days | 1,070 |
| 1 to 2 weeks | 3,390 |
| 2 to 6 weeks | 8,310 |
| More than 6 weeks | 14,400 |

- **Rows are a sample.** A row covers one finished piece of work with its subtasks. On a day with four or fewer eligible pieces, all are sampled. Otherwise the three with the most operator engagement are taken with certainty, and one more is drawn at random from the remaining `M`, so it stands for `M` pieces (weight `M`). A `stratum:` tag records which (`certainty`, `random-control`, or `operator-added` for one the operator chose, which belongs in no weighted estimate). A row exists only when the operator gave an FW-C, a session type, and a band.

**R6 minutes cannot be pooled with earlier minutes.** Card time is a small part of paired working time, so the same work gives a much larger `gh_mins / human_mins`. An export strips tags, which would leave the two clocks indistinguishable. `ghost-hours-share.sh` and `refresh-dataset.py` therefore leave out every `speed` and `unlock` row tagged `regime:R6`, with its retrospections, and the preview prints how many. A row logged with the tag stays out even if an amendment later replaces its tags or type. R6 rows stay out until the export schema carries their regime, stratum, and sampling weight, and their ratio is reported separately.

`ghost-hours-stats.sh` reads the local log. It counts R6 sessions and keeps their FW-C, but leaves their minutes out of every hours total and ratio, and prints how many it left out. A row logged with the tag stays out there too, whatever an amendment does to its tags.

### Retrospection and Amendment Records

- **Retrospection (`type: "retrospection"`):** required fields `ts`, `type`, `session_id`, `fwr` (1-10), `fwr_source` (`field-report`, `manual`, `migrated`), `source`, `schema_version`; optional `date`, `fwr_note` (`<= 1000` chars). Keyed by `session_id`. `log_entry` refuses a second retrospection for the same `session_id`: retro reveals the earlier scores, so only the first is blind.
- **Amendment (`type: "amendment"`):** required fields `ts`, `type`, `session_id`, `changes` (non-empty object), `source`, `schema_version`. Original rows stay immutable. `log-ghost-hours.sh --amend` validates merged changes against `validate_amendment_changes` before appending, and `apply_amendments` applies an amendment only when exactly one `speed`/`unlock` row owns that `session_id` (preserving legacy shared-id pairs intact with a stderr warning). `--fwc` sets `fwc_source` to `operator` unless `--fwc-source` is given. `log_entry` refuses a change to `fwc` or `fwc_eom` once the session has a retrospection.

### Concurrency, Limits, Recovery, and Permissions

- **Locking:** `scripts/ghost_hours_writer.py` constructs JSON in Python and appends under an exclusive file lock (`fcntl.flock` on POSIX; best-effort `msvcrt.locking` on Windows). Locking applies across writers using the same lock protocol; entries exceeding `MAX_ENTRY_BYTES` (3500 bytes) emit a stderr warning.
- **Length limits (inclusive):** `desc <= 280` characters and `note` / `fwr_note <= 1000` characters. Both `ghost_hours_writer.py` and `advance.sh` reject over-limit inputs with an error rather than silently truncating.
- **Write failure recovery:** if appending fails, `ghost_hours_writer.py` prints the serialized JSON entry to **stderr** so the user can recover it manually, then raises `WriteError`. The printed copy leaves out `fwc_eom` and `x-private*` fields, so a failed write cannot reveal the blind score. After a failed `--from-state`, the state file still holds the full entry for a retry.
- **Session counter:** `sessions_logged` in `config.json` is advisory. If that file is malformed or cannot be written, the logged row stands, the file is left alone, and a warning on stderr says not to log the session again.
- **Log reading:** `read_log()` skips malformed JSONL lines with a line-numbered stderr warning.
- **Permissions:** `ensure_directory()` creates directories at mode `0700` (fixing drifted permissions with a warning), and files (`log.jsonl`, `config.json`, exports) are written at mode `0600`. Full-disk encryption remains the operator's responsibility.

---

## Commands

### `/ghost-hours log`

Guided logging flow driven by `scripts/advance.sh` (one question per message):

```text
0. Agent triages multi-thread sessions into separate groups; computes silent fwc_eom (never printed).
1. "How heavy was this? (1-10)" -> fwc
2. If fwc >= 5: "Want to say anything about why?" -> note (verbatim, directly after FW-C)
3. "Could this have happened without AI?" -> yes = speed, no = unlock
4. If unlock and event_label is set in config:
     "Is this something you could do before [event_label]?" -> yes = restoration
     else "Could you have learned to do this before [event_label]?" -> yes = bypass, no = augmentation
   (if event_label is unset, unlock defaults to augmentation)
5. Agent presents GH range with reasoning (plus calibration prompt for first 5 sessions).
   User selects GH; ratio > 25x triggers "That's a [N]x ratio. Does that feel right?"
   "How confident is that estimate? (low / medium / high)" -> gh_confidence (writer forces "review" above 25x)
6. "How long was this waiting? (months, or 0 if new)" -> backlog_months (decimals accepted)
7. Agent passes concise desc (<= 280 chars) to advance.sh, then log-ghost-hours.sh --from-state
   logs the row and finishes the flow.
```

- The silent score enters only through a private file: `advance.sh --blind-score-file <path>` at the summary step, or `log-ghost-hours.sh --blind-score-file <path>` for direct logging and `--amend`. Both refuse it as a command-line value and never repeat what they refused, because shell history and process lists would show it before retro.
- `advance.sh` strips `fwc_eom` and any `x-private*` keys from stdout; `log-ghost-hours.sh --from-state` reads `fwc_eom` directly from the mode-`0600` state file, in a state folder that `--start` keeps at mode `0700` (a custom folder that already exists keeps its own mode).
- `log-ghost-hours.sh --from-state` requires the flow's `log` step and holds a lock on the state file. It clears that file once the row is written, so a retry cannot log the entry twice or carry its silent score into another session. A refused or failed write keeps the state.
- `advance.sh` refuses an answer it cannot read instead of guessing: negative numbers, other units (`2 years`, `gh=8h`), ranges of months, an unclear yes/no, or a confidence other than one of low, medium, and high. `not sure` at the backlog step leaves `backlog_months` out.
- Skip/cancel resets `advance.sh` and writes nothing; invalid input exits non-zero without writing a partial entry.

### `/ghost-hours retro`

Double-blind retrospective scoring (one question per message):

```text
1. Show last 10 operator-scored sessions with no retrospection yet, outside any exclude-export window
   (sessions_awaiting_retrospection), with date, session_id prefix, and desc ONLY (hide both fwc and fwc_eom).
2. User picks a session.
3. Show anchor chart and ask: "Knowing what followed, how heavy was this really? (1-10)" -> fwr
4. Ask: "Why?" -> fwr_note (verbatim)
5. Reveal FW-C, FW-R, and blind agent fwc_eom together with ΔFW-calibration and ΔFW-alignment.
6. Append retrospection record via build_retrospection_entry + log_entry.
```

### `/ghost-hours amend`

Appends a validated `amendment` record via `scripts/log-ghost-hours.sh --amend <prefix> <flags>`. Refuses ambiguous prefixes, shared-id targets, or invalid field values before writing.

### `/ghost-hours report` and `/ghost-hours why`

- `scripts/ghost-hours-stats.sh [--week | --month | --since YYYY-MM-DD]` filters by local `date`, applies amendments, leaves out [export exclusion windows](#export-exclusion-windows), and prints overall Leverage, Speed Leverage, Unlock CR and subtypes, backlog totals, FW-C distribution, top 3 sessions, note count, and source counts. Sessions tagged `regime:R6` store card time instead of paired time in `human_mins`: they are counted, but their minutes stay out of every hour total and ratio, and a `Left out` line says how many.
- `/ghost-hours why` displays the last 5 sessions with `fwc >= 5` and their verbatim notes, from the same list as retro (`sessions_awaiting_retrospection`).

### `/ghost-hours share`

Local allow-listed de-identified export via `scripts/ghost-hours-share.sh`:

1. Loads `~/.ghost-hours/config.json` (creating and saving a persistent random UUID `participant_id` if config does not exist, unless `--no-save-config` is passed).
2. Leaves out sessions inside [export exclusion windows](#export-exclusion-windows), [Regime R6](#regime-r6-card-time-from-2026-12-26) sessions, and the retrospections of both.
3. Strips `desc`, `note`, `fwr_note`, `project`, all tag values (including `condition:example`), `seat`, `ts`, `session_id`, and any local extension keys.
4. Retains only `participant_id`, `date`, `type`, `entry_class`, `subtype`, `human_mins`, `gh_mins`, `gh_confidence`, `backlog_months`, `backlog_weight`, `fwc`, `fwc_source` (`eom-blind` mapped to `agent-blind`), `fwr`, `fwr_source`, and `schema_version`, plus top-level `x_suppressed_tags` and `x_suppressed_projects`. `fwc_eom`, and `fwc` with `fwc_source` when an agent supplied that score, are exported only on a session whose retrospection is folded into it, because an agent's score stays blind until then. `date` is written as `YYYY-MM-DD` through `entry_day()`; a row whose date cannot be read stops the export.
5. Folds retrospection rows into unique matching sessions before dropping `session_id`; unmatched/ambiguous retros export as standalone `retrospection` rows without `session_id`. When several share a `session_id`, only the first in the log is exported, because later ones were scored after the reveal. `session_count` counts `speed` and `unlock` rows, and `retrospection_count` counts exported retrospections, folded or standalone.
6. Displays counts, field lists, and a sample de-identified entry without any agent score; interactive mode accepts `p` to print the full JSON payload, exactly as it would be saved, before saving locally to `<log-dir>/share/YYYY-MM-DD-export.json` (or `--output PATH`). Zero network transmission occurs.

`scripts/refresh-dataset.py` stages that export, prints any warning it raised, and checks it against `schema/export.schema.json`. It then writes the new dataset file and the README blocks, and removes prior dataset files last. Any refusal leaves `dataset/` and `README.md` as they were.

### `/ghost-hours setup` and Delayed Event-Label Check

- Setup verifies Python 3 (`scripts/ghost_hours_writer.py`), asks share-reminder preference (`weekly` / `monthly` / `quarterly` / `no`), and saves `~/.ghost-hours/config.json` (`0600`) with `log_path`, `participant_id`, `share_reminder`, `sessions_logged: 0`, `event_label: null`, `recovery_tag: null`, `event_label_asked: false`, `schema_version: "1.0"`, and `setup_date`.
- After `sessions_logged >= 5` and `event_label_asked` is `false`, the skill asks once whether a life event affects capability. If yes, `sanitize_recovery_tag(event_label)` computes `<slug>-recovery` (`<= 50` chars) and saves `event_label`, `recovery_tag`, and `event_label_asked: true` via `save_config`.

---

## Repository Structure

```text
ghost-hours/
  AGENTS.md                    # Rules for agents working in this repository
  SKILL.md                     # Core /ghost-hours agent instructions
  README.md                    # Public overview, generated snapshot, limitations, citation
  SPEC.md                      # This specification
  LICENSE                      # Apache-2.0, Copyright 2026 Dustin Pollock
  scripts/
    ghost_hours_writer.py      # Public JSONL write engine, validator, config, amendment resolver
    log-ghost-hours.sh         # CLI logging (--from-state or flags) and validated --amend
    advance.sh                 # Guided-flow state machine (redacts fwc_eom and x-private*)
    ghost-hours-stats.sh       # Aggregate report (Leverage + Unlock CR)
    ghost-hours-share.sh       # Allow-listed de-identified local exporter
    refresh-dataset.py         # Staged export validator + README/dataset updater
    migrate-legacy-log.py      # [HISTORICAL] Archived pre-1.0 migration script
  schema/
    session.schema.json        # Public v1.0 session/retro/amendment schema
    export.schema.json         # Public v1.0 de-identified export schema
  collection/
    README.md                  # Active CLI closing-time guide + archived variant index
    closing-time/              # Single active CLI close skill (Claude, Grok, agy, Codex)
    closing-time-cli-facts/    # [HISTORICAL] Archived prior variant
    closing-time-autofill/     # [HISTORICAL] Archived alias
    closing-time-buzz-facts/   # [HISTORICAL] Retired Buzz close archive
  dataset/
    ghost-hours-export-*.json  # Shipped de-identified ANON-001 export
  experiments/
    freestyle-reproduction-design.md  # Pre-registered experiment (frozen at 6f11efe)
  references/
    output-scorecard.md        # Post-run flow and schema adherence scorecard
  tests/                       # Automated unit, privacy, amendment, and CLI close suites
  .github/workflows/tests.yml  # CI test workflow
```

---

## Citation

> Ghost Hours is a measurement framework developed by Dustin Pollock.
> If you use Ghost Hours data in published work, please cite:
>
> Pollock, D. (2026). The Ghost Hours Framework: A Mathematical Model
> for Measuring AI-Assisted Human Output and the Experience of
> Capability Expansion. Dustin Pollock.

---

## Historical Snapshot: First 31-Day Report (`ANON-001`)

The fenced block below is preserved verbatim as originally published from the first 31-day window of `ANON-001`. The current cumulative snapshot lives at the top of [`README.md`](README.md).

```
=== THE GHOST HOURS OPEN DATASET 2026 -- SAMPLE REPORT ===
=== Participant: ANON-001 | Period: 2026-02-24 to 2026-03-14 ===

Span: 31 days | Days active: 31 | Sessions: 170

--- AGGREGATE ---
Total sessions:        170
  Speed:                62
  Unlock:              108
Hugr Hours invested:   169.5h  (21.2 work-days)
Ghost Hours conjured:  1,977.8h (247.2 work-days)
Overall Conjure Rate:  11.7x

--- SPEED SESSIONS ---
Sessions: 62
HH: 18.1h | GH: 88.1h | CR: 4.9x

--- UNLOCK SESSIONS ---
Sessions: 108
HH: 151.4h | GH: 1,889.6h

--- BACKLOG ---
Sessions with backlog:       39
Total backlog cleared:       109.3 years
Cumulative Backlog Weight:   50.08

--- FELT WEIGHT OF COMPLETION ---
Sessions with FW-C: 94
Average FW-C: 7.3 / 10

Distribution:
   1:  # (1)
   2:  ### (3)
   3:  ##### (5)
   4:  ########## (10)
   5:  ######### (9)
   6:  ###### (6)
   7:  ############# (13)
   8:  ######## (8)
   9:  ### (3)
  10:  #################################### (36)

FW-C >= 5 (meaningful+):   75 sessions
FW-C >= 8 (milestone+):    47 sessions
FW-C = 10 (new altitude):  36 sessions

--- QUALITATIVE DATA ---
Sessions with verbatim notes: 69

--- SOURCES ---
  claude-cli:       109
  cron-agent:        59
  autonomous-agent:   2

--- MULTI-AGENT ---
3 distinct agents logging to the same file.
59 sessions logged by automated cron agents.
```

**Historical and naming note.** This fenced report is kept verbatim as originally published. Two clarifications apply:
1. **Date-range erratum:** Line 2 prints `Period: 2026-02-24 to 2026-03-14` (19 calendar days), which conflicts with `Span: 31 days | Days active: 31 | Sessions: 170`. The shipped export in `dataset/` verifies that those 170 sessions span `2026-02-12` through `2026-03-14` (31 active days).
2. **Rate label:** The report uses `Conjure Rate (CR)` for overall and speed `GH / HH`. Ghost Hours now reserves `Conjure Rate` for unlock sessions only and calls those figures the **leverage ratio** (`11.7x` overall and `4.9x` for speed).

### Reading the Snapshot Under Tier-1 Boundaries

- **11.7x overall leverage ratio (1,977.8h estimated GH / 169.5h recorded HH):** Summarizes one operator's self-reported counterfactual effort relative to paired working time across 170 logged sessions. It reflects perceived leverage, not independently verified solo productivity.
- **108 unlocks vs 62 speed sessions (63.5% unlocks):** Reflects the operator's session-by-session classification of work they reported needing AI to attempt or finish.
- **109.3 years perceived backlog cleared (cumulative BW 50.08):** Sums self-reported waiting durations across 39 sessions; `sqrt(BM / 12)` dampens multi-year outliers without converting perceived delay into elapsed time saved.
- **Average FW-C 7.3 / 10 (94 rated sessions, 36 rated 10):** Lands between the 7 and 8 anchors on this operator's personal scale, showing strong initial ceiling clustering during onboarding.
- **69 verbatim notes:** Stored locally for qualitative reflection and excluded from de-identified exports.
- **3 logging sources in one JSONL file:** Demonstrates `claude-cli` (109), `cron-agent` (59), and `autonomous-agent` (2) writing to one log; v1.0 separates human vs automated rows explicitly through `entry_class`.

---

## Changelog

- **2026-12-31:** The writer logs each guided flow once and protects score provenance. `log-ghost-hours.sh --from-state` requires the `log` step and clears the state after writing. `--amend --fwc` records the operator as the source, a session takes one retrospection, and `fwc` and `fwc_eom` lock after it. Amendments above 25x are marked `review`, `backlog_months: 0` is kept, and a failed write no longer prints the silent score. `advance.sh` refuses unclear answers instead of guessing. `/ghost-hours retro` and `/ghost-hours why` list only operator-scored sessions without a retrospection. `ghost-hours-stats.sh` keeps `regime:R6` card time out of hours and ratios.
- **2026-12-31:** Public exports hold back two kinds of data. An agent's score (`fwc_eom`, or `fwc` with its `fwc_source` when the source is `agent-blind` or `eom-blind`) ships only on sessions that have a retrospection, and never in the preview's sample entry; exports dated before 2026-12-31 carried both on every row that had them, so later exports show more sessions without `fwc`. [Regime R6](#regime-r6-card-time-from-2026-12-26) sessions stay out until the export can label their clock. `session_count` now counts sessions only (earlier exports counted methodology notes too), repeated retrospections keep the first, dates are normalized, and `refresh-dataset.py` checks `schema/export.schema.json`, passes on export warnings, and removes the prior dataset file last.
- **2026-12-27:** The silent agent score stays off every command line. `advance.sh` and `log-ghost-hours.sh` read it from a private file (`--blind-score-file`) and refuse `--answer "fwc_eom=N"`, `--fwc-eom`, and `--fwc-agent`. A delegated close no longer collects it: `cli-close.py prepare` takes no score, because that close writes no row and nothing read the saved value. The gate on agent-supplied FW-C reads dates with `entry_day()`, and the retired Buzz recorder applies that gate before it saves its binding, so a refused day can still be recorded with the operator's score.
- **2026-12-27:** Hardened export exclusion date checks and delegated blind-score input. `split_export_excluded()` and `ghost-hours-stats.sh` share a calendar-date reader (`entry_day()`) that compares real dates and stops exports and reports if an `infinitary` session has an unreadable date while an exclusion window is active. `cli-close.py prepare` read the silent blind score via `--blind-score-file` instead of `--blind-score` on argv.
- **2026-12-26:** The log takes only the operator's own FW-C. The writer refuses `agent-blind` and `eom-blind` rows dated 2026-12-26 or later, and a delegated CLI close seals the session without a row (`cli-close.py log` is gone). Earlier rows are unchanged.
- **2026-12-26:** Added [export exclusion windows](#export-exclusion-windows): a methodology note tagged `exclude-export` keeps a pilot's rows out of exports, dataset figures, stats, and the retro listing.
- **2026-12-16:** Reviewed and refreshed pre-October docs and scripts: aligned flow order (`note` right after FW-C), updated double-blind `/ghost-hours retro` prompt and hid `fwc` until Step 5, established Two-Tier autoethnographic framing in `SPEC.md`, consolidated active CLI collection into `collection/closing-time/` supporting Claude Code, Grok Build, Antigravity (`agy`) CLI, and Codex with an optional `~/.ghost-hours/local-steps.md` hook, fixed script validation/dry-run/linkage defects, and added the 31-day report date-range erratum.
- **2026-07-01:** v1.0.0. Schema promoted to 1.0: entry_class, fwc_source, fwc_eom, fwr_source, fwr_note, unlock-requires-subtype gate. Session triage and the retro three-number blind reveal added to the flow. Export folds FW-R into session rows and drops session_id (re-identification fix); suppression counters added. Log path configurable via config or GHOST_HOURS_LOG.
- **2026-03-22:** HH renamed from Human Hours to Hugr Hours. The label "human hours" implied solo time, which is what GH measures. Hugr hours = paired time. Internal field `human_mins` unchanged for backwards compatibility.

---

*Measure what changes.*
