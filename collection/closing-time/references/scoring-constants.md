# Closing-Time Scoring Constants

Shared reference for the `closing-time` CLI session-close skill. Read this file during
the measurement phase rather than paraphrasing its anchors or frames.

## FW-C Anchor Chart (Felt Weight of Completion, 1-10)

- 1 = Checked a box. Wouldn't remember it happened.
- 3 = Plumbing. Had to happen. No emotional weight.
- 5 = Solid work. Moved things forward. Meaningful.
- 7 = The compound is working. System building on itself.
- 8 = Capability milestone. First time doing something real.
- 10 = New altitude. The trajectory changed.

## Drift States (4)

- **Stayed on intent:** work shipped matches the opening request
- **Adjacent:** related work with expanded scope
- **Pivoted:** different work than the opening request
- **Snowballed:** started small and expanded substantially

Pivots the operator explicitly called out during the session count as direction changes rather than drift.

## GH Type Ceilings (conversational sanity prompts)

These per-type ceilings guide conversational sanity checks during `closing-time`. If
`gh_mins / hugr_mins` exceeds the ceiling, ask: `"That's [N]x for [type]. Ceiling is [Y]x. Does that feel right?"`
The operator decides; never reject an entry. Separately, the core Ghost Hours writer
(`scripts/ghost_hours_writer.py`) still sets `gh_confidence: "review"` automatically on
any logged entry whose ratio exceeds `25x`.

| Type | Ceiling |
|---|---|
| Speed | 10x HH |
| Restoration | 15x HH |
| Bypass | 50x HH |
| Augmentation | no universal cap (elapsed-with-team frame) |

## GH Counterfactual Frames (by type)

- **Speed:** "If you did this alone, no AI, how long?" (single human person-hours)
- **Restoration:** "If you tried alone now without restored capability, how long including frustration?" (person-hours with friction)
- **Bypass:** "Your time scoping + briefing + reviewing, plus the freelancer's time and wait between sync calls" (solo + hire-and-coordinate)
- **Augmentation:** "Your time scoping + briefing, plus team-elapsed wall-clock including hiring, sync calls, revisions, business-hours response" (solo + team-elapsed)

## Version

v1.1. Cited by `collection/closing-time/SKILL.md`.
