# AGENTS.md

This repository is public. Keep internal tracker keys, private file paths and personal
details out of files and commit messages.

## Layout

- `collection/closing-time/` is the only active session-close skill. The other
  `collection/closing-time-*` folders are historical archives, as are the legacy helpers
  listed in `collection/README.md`. Add no features to them.
- `schema/` (the public v1.0 contract) and `experiments/freestyle-reproduction-design.md`
  (pre-registered) are frozen. Change one only when the task asks for that change.

## Checks

From the repository root:

```bash
python3 -m unittest discover -s tests -v
python3 tests/test_export_privacy.py
```

Also run `shellcheck -s bash -S warning` on each shell script you edit. CI does not run it.

## Hard rules

- The agent's silent score (`fwc_eom`) is blind. Never print it, pass it as a command-line
  value or repeat it in an error message. Hand it to the scripts in a private file with
  `--blind-score-file <path>`.
- Never hand-edit the generated blocks in `README.md`. Change `scripts/refresh-dataset.py`,
  which writes them. Without `--dry-run` it also replaces `dataset/` with an export of the
  local log, so run it that way only when the task is a dataset refresh.
- A breaking change to the command line or the schema needs a `SPEC.md` Changelog entry in
  the same change.
