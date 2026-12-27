# Collection Protocols

These files wrap Ghost Hours measurement (`../SKILL.md`) into an end-of-session CLI
close workflow.

One term used throughout: **hugr**, the human+agent pair working together.
**HH** (Hugr Hours) is the recorded working time of that pair; **GH** (Ghost Hours)
is the self-reported counterfactual solo time estimate.

## Active CLI Skill

| Skill | Supported CLIs | Modes |
|---|---|---|
| [`closing-time/`](closing-time/SKILL.md) | Claude Code (`claude`), Grok Build (`grok`), Antigravity CLI (`agy`), plus Codex (`codex`) compatibility | Interactive close (one question at a time) and delegated bound close (`cli-close.py`) |

### How the pipeline runs

```text
  bound CLI transcript (claude | grok | agy | codex)
        |
        v
  session-fact-sheet.py -> mechanical timing & activity
        |
        v
  Ghost Hours writer (../../scripts/ghost_hours_writer.py) -> verified v1.0 row
        |
        v
  optional ~/.ghost-hours/local-steps.md (if present on this machine)
        |
        v
  local fact sheet + per-session seal (mark-closed.sh)
```

Every close binds an explicit native session ID and transcript, keeps the agent's blind
FW-C score (`fwc_eom`) separate from operator or agent-proxy ratings, and verifies the
persisted Ghost Hours row before sealing.

### Optional local post-log hook

After logging a Ghost Hours entry, [`closing-time/SKILL.md`](closing-time/SKILL.md)
checks for `~/.ghost-hours/local-steps.md`. If that local file exists, the agent follows
it before sealing. This keeps install-specific workflows out of the public repository.

### Configuration

- **Ghost Hours log:** resolved from `GHOST_HOURS_LOG`, `log_path` in
  `~/.ghost-hours/config.json`, or `~/.ghost-hours/log.jsonl`.
- **Seal and binding state:** defaults to `~/.closing-time/state/` (override with
  `CLOSING_TIME_STATE`).
- **Event adapter:** `closing-time/scripts/adapters/emit-event.sh` delegates to
  `$CLOSING_TIME_UPSTREAM_DIR/emit-event.sh` when executable, or appends locally to
  `~/.closing-time/events.jsonl`.
- **Requirements:** Python 3.10+ (standard library only) and `bash`.

## Archived / Historical Variants

The older split protocols remain in this directory strictly as historical archives and
are superseded by [`closing-time/`](closing-time/SKILL.md):

- [`closing-time-cli-facts/`](closing-time-cli-facts/SKILL.md): superseded by the unified `closing-time` skill.
- [`closing-time-autofill/`](closing-time-autofill/SKILL.md): retired compatibility alias.
- [`closing-time-buzz-facts/`](closing-time-buzz-facts/SKILL.md): retired Buzz daily close archive (its regression tests remain in `tests/` as historical checks).
- Legacy optional scripts inside `closing-time/scripts/` (`sweep.sh`, `secret-scan.sh`, `resolve.sh`, `adapters/log-leverage.sh`, and `config/sweep-paths.conf`) remain archived as optional legacy helpers.

Pollock 2026.
