"""The agent's silent FW-C reaches the log scripts from a private file, never as an argument.

Source: the blind protocol (SKILL.md) hides this score from the operator until retro, and the
owner's 2026-12-27 ask to keep it off every command line, where shell history and process
lists would show it.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
ADVANCE_SH = SCRIPTS / "advance.sh"
LOG_SH = SCRIPTS / "log-ghost-hours.sh"
CLI_CLOSE_PY = ROOT / "collection" / "closing-time" / "scripts" / "cli-close.py"
UNRECOGNIZED_REFUSAL = "Error: Unrecognized argument; refused without repeating it."

# 9 appears in no other value these tests pass or expect, so any 9 in an argument is the score.
SCORE = "9"
SESSION = ("--type", "speed", "--hugr", "20", "--gh", "60", "--desc", "Fixed the export script", "--fwc", "6")
# Records its arguments, then becomes the real interpreter.
PYTHON_RECORDER = """#!/bin/sh
for arg in "$@"; do printf '%s\\n' "$arg" >> "$ARGV_LOG"; done
exec "$REAL_PYTHON" "$@"
"""


class BlindScoreInputTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.log_path = self.root / "log.jsonl"
        self.state_file = self.root / "current.json"
        self.argv_log = self.root / "argv.txt"
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        recorder = bin_dir / "python3"
        recorder.write_text(PYTHON_RECORDER, encoding="utf-8")
        recorder.chmod(0o755)
        self.env = {
            **os.environ,
            "HOME": str(self.root),
            "GHOST_HOURS_LOG": str(self.log_path),
            "GHOST_HOURS_STATE_FILE": str(self.state_file),
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "ARGV_LOG": str(self.argv_log),
            "REAL_PYTHON": shutil.which("python3") or sys.executable,
        }

    def run_sh(self, script: Path, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(script), *args], cwd=self.root, env=self.env, capture_output=True, text=True
        )

    def ok(self, script: Path, *args: str) -> str:
        result = self.run_sh(script, *args)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def score_file(self, content: str | bytes = f"{SCORE}\n") -> str:
        path = self.root / "silent-score"
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        return str(path)

    def rows(self) -> list[dict]:
        return [json.loads(line) for line in self.log_path.read_text(encoding="utf-8").splitlines()]

    def assert_score_in_no_argument(self) -> None:
        arguments = self.argv_log.read_text(encoding="utf-8").splitlines()
        self.assertIn(str(self.root / "silent-score"), arguments)
        leaked = [arg for arg in arguments if arg == SCORE or arg.endswith(f"={SCORE}")]
        self.assertEqual(leaked, [])

    def test_guided_flow_logs_the_score_without_an_argument_holding_it(self) -> None:
        self.ok(ADVANCE_SH, "--start")
        self.ok(ADVANCE_SH, "--blind-score-file", self.score_file())
        for answer in ("4", "yes", "gh=60,human=20", "high", "0", "Fixed the export script"):
            self.ok(ADVANCE_SH, "--answer", answer)
        self.ok(LOG_SH, "--from-state")
        self.assertEqual([row["fwc_eom"] for row in self.rows()], [9])
        self.assert_score_in_no_argument()

    def test_direct_log_and_amendment_store_the_score_without_an_argument_holding_it(self) -> None:
        self.ok(LOG_SH, *SESSION, "--blind-score-file", self.score_file())
        self.ok(LOG_SH, *SESSION)
        first, second = self.rows()
        self.assertEqual(first["fwc_eom"], 9)
        self.assertNotIn("fwc_eom", second)
        self.ok(LOG_SH, "--amend", second["session_id"], "--blind-score-file", self.score_file())
        self.assertEqual(self.rows()[2]["changes"], {"fwc_eom": 9})
        self.assert_score_in_no_argument()

    def test_a_score_on_the_command_line_is_refused_and_not_repeated(self) -> None:
        for form in (("--fwc-eom", "9"), ("--fwc-agent", "9"), ("--fwc-eom=9",), ("--fwc-agent=9",)):
            with self.subTest(form=form):
                refused = self.run_sh(LOG_SH, *SESSION, *form)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn("--blind-score-file", refused.stderr)
                self.assertNotIn(SCORE, refused.stdout + refused.stderr)
                self.assertFalse(self.log_path.exists())

        self.ok(ADVANCE_SH, "--start")
        before = self.state_file.read_bytes()
        for answer in ("fwc_eom=9", "9"):
            with self.subTest(answer=answer):
                refused = self.run_sh(ADVANCE_SH, "--answer", answer)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn("--blind-score-file", refused.stdout)
                self.assertNotIn(SCORE, refused.stdout + refused.stderr)
                self.assertEqual(self.state_file.read_bytes(), before)

    def test_a_bad_score_file_is_refused_and_its_content_not_repeated(self) -> None:
        """Source: a review of the delegated close asked for bad scores to fail without an echo."""
        self.ok(ADVANCE_SH, "--start")
        before = self.state_file.read_bytes()
        contents = ("", "0", "11", "-1", "04", "4.5", "4\n5", "secret77", b"\xff\xfe4\n")
        # The last path is the mistake of passing the score itself where its file belongs.
        cases = [(repr(content), content) for content in contents] + [("no such file", None)]
        for name, content in cases:
            path = "77" if content is None else self.score_file(content)
            for script, args in ((ADVANCE_SH, ()), (LOG_SH, SESSION)):
                with self.subTest(case=name, script=script.name):
                    refused = self.run_sh(script, *args, "--blind-score-file", path)
                    printed = refused.stdout + refused.stderr
                    self.assertNotEqual(refused.returncode, 0)
                    self.assertIn("blind score file", printed)
                    self.assertNotIn("Traceback", printed)
                    self.assertNotIn("77", printed)
                    self.assertEqual(self.state_file.read_bytes(), before)
                    self.assertFalse(self.log_path.exists())

    def test_an_empty_path_does_not_drop_the_score_silently(self) -> None:
        refused = self.run_sh(LOG_SH, *SESSION, "--blind-score-file", "")
        self.assertNotEqual(refused.returncode, 0)
        self.assertFalse(self.log_path.exists())

    def test_equals_form_of_blind_score_file_is_refused_without_echoing_value(self) -> None:
        """Source: review follow-up asking log-ghost-hours.sh to refuse --blind-score-file=* without echo."""
        cases = (
            ("--blind-score-file=9", SCORE),
            ("--blind-score-file=/tmp/secret-77", "secret-77"),
            ("--blind-score-file=", None),
        )
        for arg, forbidden in cases:
            with self.subTest(mode="direct", arg=arg):
                refused = self.run_sh(LOG_SH, *SESSION, arg)
                printed = refused.stdout + refused.stderr
                self.assertNotEqual(refused.returncode, 0)
                self.assertEqual(refused.stdout, "")
                self.assertIn("--blind-score-file <path>", refused.stderr)
                self.assertNotIn("Unknown arg", printed)
                if forbidden is not None:
                    self.assertNotIn(forbidden, printed)
                self.assertFalse(self.log_path.exists())

        self.ok(LOG_SH, *SESSION)
        session_id = self.rows()[0]["session_id"]
        before = self.log_path.read_bytes()
        refused = self.run_sh(LOG_SH, "--amend", session_id, "--blind-score-file=9")
        printed = refused.stdout + refused.stderr
        self.assertNotEqual(refused.returncode, 0)
        self.assertEqual(refused.stdout, "")
        self.assertIn("--blind-score-file <path>", refused.stderr)
        self.assertNotIn("Unknown arg", printed)
        self.assertNotIn(SCORE, printed)
        self.assertEqual(self.log_path.read_bytes(), before)

    def test_a_score_file_is_never_taken_as_the_operators_note(self) -> None:
        self.ok(ADVANCE_SH, "--start")
        self.ok(ADVANCE_SH, "--blind-score-file", self.score_file())
        self.ok(ADVANCE_SH, "--answer", "6")
        before = self.state_file.read_bytes()
        self.assertNotEqual(self.run_sh(ADVANCE_SH, "--blind-score-file", self.score_file("3")).returncode, 0)
        self.assertEqual(self.state_file.read_bytes(), before)

    def test_unrecognized_arguments_get_the_same_refusal_without_echo_across_all_three_scripts(self) -> None:
        """Source: review follow-up requiring one non-echoing refusal for unrecognized arguments across cli-close.py, advance.sh, and log-ghost-hours.sh."""
        self.ok(LOG_SH, *SESSION)
        session_id = self.rows()[0]["session_id"]
        log_before = self.log_path.read_bytes()
        self.ok(ADVANCE_SH, "--start")
        state_before = self.state_file.read_bytes()
        ct_state = self.root / "ct-state"
        cli_env = {**self.env, "CLOSING_TIME_STATE": str(ct_state)}

        cli_cases = (
            ("prepare --blind-score-file=9", (
                "prepare", "--runtime", "codex", "--seat", "assistant-b",
                "--session-id", "sid-test-1", "--transcript", str(self.root / "t.jsonl"),
                "--blind-score-file=9",
            ), ("9", "blind-score-file")),
            ("prepare --blind-score=9", (
                "prepare", "--runtime", "codex", "--seat", "assistant-b",
                "--session-id", "sid-test-1", "--transcript", str(self.root / "t.jsonl"),
                "--blind-score=9",
            ), ("9", "blind-score")),
            ("prepare ambiguous --s=9", (
                "prepare", "--runtime", "codex", "--seat", "assistant-b",
                "--session-id", "sid-test-1", "--transcript", str(self.root / "t.jsonl"),
                "--s=9",
            ), ("9", "--s")),
            ("prepare --runtime fwc_eom=9", (
                "prepare", "--runtime", "fwc_eom=9", "--seat", "assistant-b",
                "--session-id", "sid-test-1", "--transcript", str(self.root / "t.jsonl"),
            ), ("9", "fwc_eom")),
            ("prepare --help=9", ("prepare", "--help=9"), ("9",)),
            ("top-level --help=9", ("--help=9",), ("9",)),
            ("top-level fwc_eom=9", ("fwc_eom=9",), ("9", "fwc_eom")),
            ("before subcommand --blind-score=9", (
                "--blind-score=9", "prepare", "--runtime", "codex", "--seat", "assistant-b",
                "--session-id", "sid-test-1", "--transcript", str(self.root / "t.jsonl"),
            ), ("9", "blind-score")),
            ("seal --blind-score=9", (
                "seal", "--binding", str(self.root / "b.json"),
                "--fact-sheet", str(self.root / "f.md"), "--blind-score=9",
            ), ("9", "blind-score")),
        )
        for label, argv, forbidden in cli_cases:
            with self.subTest(script="cli-close.py", case=label):
                refused = subprocess.run(
                    [sys.executable, str(CLI_CLOSE_PY), *argv],
                    cwd=self.root,
                    env=cli_env,
                    capture_output=True,
                    text=True,
                )
                printed = refused.stdout + refused.stderr
                self.assertNotEqual(refused.returncode, 0)
                self.assertEqual(refused.stdout, "")
                self.assertEqual(refused.stderr.strip(), UNRECOGNIZED_REFUSAL)
                self.assertNotIn("unrecognized arguments", printed)
                for token in forbidden:
                    self.assertNotIn(token, printed)
                self.assertFalse(ct_state.exists())

        advance_cases = (
            ("--blind-score=9", ("--blind-score=9",), ("9", "blind-score")),
            ("--blind-score-file=9", ("--blind-score-file=9",), ("9", "blind-score-file")),
            ("--answer=9", ("--answer=9",), ("9",)),
            ("fwc_eom=9", ("fwc_eom=9",), ("9", "fwc_eom")),
            ("--start extra", ("--start", "--blind-score=9"), ("9", "blind-score")),
            ("--reset extra", ("--reset", "--blind-score=9"), ("9", "blind-score")),
            ("--answer extra", ("--answer", "yes", "--blind-score=9"), ("9", "blind-score")),
            ("--blind-score-file extra", ("--blind-score-file", self.score_file(), "--extra=9"), ("9", "extra")),
        )
        for label, argv, forbidden in advance_cases:
            with self.subTest(script="advance.sh", case=label):
                refused = self.run_sh(ADVANCE_SH, *argv)
                printed = refused.stdout + refused.stderr
                self.assertNotEqual(refused.returncode, 0)
                self.assertEqual(refused.stdout, "")
                self.assertEqual(refused.stderr.strip(), UNRECOGNIZED_REFUSAL)
                for token in forbidden:
                    self.assertNotIn(token, printed)
                self.assertEqual(self.state_file.read_bytes(), state_before)

        log_cases = (
            ("direct --blind-score=9", (*SESSION, "--blind-score=9"), ("9", "blind-score")),
            ("direct --blind-score 9", (*SESSION, "--blind-score", "9"), ("9", "blind-score")),
            ("direct --agent-score=9", (*SESSION, "--agent-score=9"), ("9", "agent-score")),
            ("direct positional fwc_eom=9", (*SESSION, "fwc_eom=9"), ("9", "fwc_eom")),
            ("amend --blind-score=9", ("--amend", session_id, "--blind-score=9"), ("9", "blind-score")),
        )
        for label, argv, forbidden in log_cases:
            with self.subTest(script="log-ghost-hours.sh", case=label):
                refused = self.run_sh(LOG_SH, *argv)
                printed = refused.stdout + refused.stderr
                self.assertNotEqual(refused.returncode, 0)
                self.assertEqual(refused.stdout, "")
                self.assertEqual(refused.stderr.strip(), UNRECOGNIZED_REFUSAL)
                self.assertNotIn("Unknown arg", printed)
                for token in forbidden:
                    self.assertNotIn(token, printed)
                self.assertEqual(self.log_path.read_bytes(), log_before)

    def test_advance_refuses_silent_score_and_never_echoes_after_summary(self) -> None:
        """Source: review follow-up requiring advance.sh to refuse fwc_eom=9 without echo or storage after the summary step."""
        cfg_dir = self.root / ".ghost-hours"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        (cfg_dir / "config.json").write_text(
            json.dumps({"event_label": "the incident", "recovery_tag": "incident-recovery"}),
            encoding="utf-8",
        )
        self.ok(ADVANCE_SH, "--start")
        self.ok(ADVANCE_SH, "--blind-score-file", self.score_file())

        # Walk every post-summary step; at each step, refuse silent-score forms without echo or state change.
        journey = (
            ("fwc", "6", ("maybe-77", "0", "11", "-9", "agent=9")),
            ("note", "Added --blind-score-file to the log script", ()),
            ("type", "no", ("maybe-77",)),
            ("subtype_restore", "no", ("maybe-77",)),
            ("subtype_bypass", "yes", ()),
            ("gh_estimate", "gh=600,human=10", ("bad-77",)),
            ("gh_sanity", "yes", ()),
            ("gh_confidence", "high", ()),
            ("backlog", "2", ("agent=9", "-3")),
            ("desc", "Stopped printing fwc_eom", ()),
            ("log", None, ()),
            ("done", None, ()),
        )
        silent_inputs = (
            "fwc_eom=9",
            "fwc-eom=9",
            "fwc_agent=9",
            "--blind-score=9",
            "--blind-score-file=9",
            "(fwc_eom=9)",
            "`fwc_eom=9`",
            "gh=60,human=20,fwc_eom=9",
        )
        for step_name, valid_answer, bad_answers in journey:
            state = json.loads(self.state_file.read_text(encoding="utf-8"))
            self.assertEqual(state["step"], step_name)
            before = self.state_file.read_bytes()

            for payload in silent_inputs:
                with self.subTest(step=step_name, payload=payload):
                    refused = self.run_sh(ADVANCE_SH, "--answer", payload)
                    printed = refused.stdout + refused.stderr
                    self.assertNotEqual(refused.returncode, 0)
                    self.assertEqual(refused.stdout, "")
                    self.assertNotIn(SCORE, printed)
                    self.assertNotIn("fwc_eom", printed)
                    self.assertEqual(self.state_file.read_bytes(), before)

            for bad in bad_answers:
                with self.subTest(step=step_name, bad_answer=bad):
                    refused = self.run_sh(ADVANCE_SH, "--answer", bad)
                    printed = refused.stdout + refused.stderr
                    self.assertNotEqual(refused.returncode, 0)
                    self.assertNotIn("got:", printed)
                    self.assertNotIn("77", printed)
                    self.assertNotIn("agent=9", printed)
                    self.assertEqual(self.state_file.read_bytes(), before)

            if step_name == "log":
                self.ok(LOG_SH, "--from-state")
            elif valid_answer is not None:
                self.ok(ADVANCE_SH, "--answer", valid_answer)

        logged = self.rows()[0]
        self.assertEqual(logged["fwc"], 6)
        self.assertEqual(logged["fwc_eom"], 9)
        self.assertEqual(logged["note"], "Added --blind-score-file to the log script")
        self.assertEqual(logged["backlog_months"], 2.0)
        self.assertEqual(logged["desc"], "Stopped printing fwc_eom")

        # Ordinary text naming blind_score_file without a score is also accepted as a note.
        self.ok(ADVANCE_SH, "--reset")
        self.ok(ADVANCE_SH, "--start")
        self.ok(ADVANCE_SH, "--blind-score-file", self.score_file())
        self.ok(ADVANCE_SH, "--answer", "6")
        self.ok(ADVANCE_SH, "--answer", "Documented blind_score_file handling")
        state = json.loads(self.state_file.read_text(encoding="utf-8"))
        self.assertEqual(state["note"], "Documented blind_score_file handling")

    def test_amend_missing_session_id_and_missing_option_values_do_not_echo_or_store(self) -> None:
        """Source: review follow-up requiring log-ghost-hours.sh --amend with a missing session id not to echo a mistyped score or flag."""
        rows = [
            {
                "session_id": "aaaaaaaa-1111-4111-8111-111111111111",
                "schema_version": "1.0",
                "ts": "2026-12-28T18:00:00Z",
                "date": "2026-12-28",
                "type": "speed",
                "entry_class": "human",
                "human_mins": 20,
                "gh_mins": 60,
                "desc": "Fixed the export script",
                "fwc": 6,
                "fwc_source": "operator",
                "source": "claude-cli",
            },
            {
                "session_id": "9999aaaa-1111-4111-8111-111111111111",
                "schema_version": "1.0",
                "ts": "2026-12-28T18:05:00Z",
                "date": "2026-12-28",
                "type": "speed",
                "entry_class": "human",
                "human_mins": 20,
                "gh_mins": 60,
                "desc": "Second session",
                "fwc": 6,
                "fwc_source": "operator",
                "source": "claude-cli",
            },
            {
                "session_id": "9999bbbb-1111-4111-8111-111111111111",
                "schema_version": "1.0",
                "ts": "2026-12-28T18:10:00Z",
                "date": "2026-12-28",
                "type": "speed",
                "entry_class": "human",
                "human_mins": 20,
                "gh_mins": 60,
                "desc": "Third session",
                "fwc": 6,
                "fwc_source": "operator",
                "source": "claude-cli",
            },
        ]
        self.log_path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        before = self.log_path.read_bytes()

        bad_utf8_state = self.root / "bad-utf8-state.json"
        bad_utf8_state.write_bytes(b"\xff\xfe{\"step\": \"log\"}\n")

        cases = (
            ("amend --blind-score-file=9", ("--amend", "--blind-score-file=9"), ("9", "blind-score-file")),
            ("amend --blind-score=9", ("--amend", "--blind-score=9"), ("9", "blind-score")),
            ("amend --fwc-eom=9", ("--amend", "--fwc-eom=9"), ("9", "fwc-eom")),
            ("amend --blind-score-file path", ("--amend", "--blind-score-file", self.score_file()), ("silent-score", "blind-score-file")),
            ("amend empty sid", ("--amend", "", "--gh", "120"), ()),
            ("amend -9", ("--amend", "-9", "--gh", "120"), ("9",)),
            ("amend fwc_eom=9", ("--amend", "fwc_eom=9", "--gh", "120"), ("9", "fwc_eom")),
            ("amend ambiguous prefix 9999", ("--amend", "9999", "--gh", "120"), ("9999",)),
            ("type missing value before flag", ("--type", "--blind-score-file=9", "--hugr", "20", "--gh", "60", "--desc", "x"), ("9", "blind-score-file")),
            ("hugr missing value before flag", ("--type", "speed", "--hugr", "--blind-score-file=9", "--gh", "60", "--desc", "x"), ("9", "blind-score-file")),
            ("desc missing value before flag", ("--type", "speed", "--hugr", "20", "--gh", "60", "--desc", "--blind-score-file=9"), ("9", "blind-score-file")),
            ("from-state fwc_eom=9", ("--from-state", "fwc_eom=9"), ("9", "fwc_eom")),
            ("from-state non-utf8", ("--from-state", str(bad_utf8_state)), ("Traceback", "bad-utf8-state")),
            ("direct numeric --fwc fwc_eom=9", ("--type", "speed", "--hugr", "20", "--gh", "60", "--desc", "x", "--fwc", "fwc_eom=9"), ("9", "fwc_eom")),
            ("direct numeric --hugr fwc_eom=9", ("--type", "speed", "--hugr", "fwc_eom=9", "--gh", "60", "--desc", "x"), ("9", "fwc_eom")),
            ("direct numeric --gh fwc_eom=9", ("--type", "speed", "--hugr", "20", "--gh", "fwc_eom=9", "--desc", "x"), ("9", "fwc_eom")),
            ("direct numeric --backlog fwc_eom=9", ("--type", "speed", "--hugr", "20", "--gh", "60", "--desc", "x", "--backlog", "fwc_eom=9"), ("9", "fwc_eom")),
            ("amend numeric --fwc fwc_eom=9", ("--amend", "aaaaaaaa", "--fwc", "fwc_eom=9"), ("9", "fwc_eom")),
            ("amend numeric --hugr fwc_eom=9", ("--amend", "aaaaaaaa", "--hugr", "fwc_eom=9"), ("9", "fwc_eom")),
            ("amend numeric --gh fwc_eom=9", ("--amend", "aaaaaaaa", "--gh", "fwc_eom=9"), ("9", "fwc_eom")),
            ("amend numeric --backlog fwc_eom=9", ("--amend", "aaaaaaaa", "--backlog", "fwc_eom=9"), ("9", "fwc_eom")),
            ("direct choice --type fwc_eom=9", ("--type", "fwc_eom=9", "--hugr", "20", "--gh", "60", "--desc", "x"), ("9", "fwc_eom")),
            ("direct choice --subtype fwc_eom=9", ("--type", "unlock", "--subtype", "fwc_eom=9", "--hugr", "20", "--gh", "60", "--desc", "x"), ("9", "fwc_eom")),
            ("direct choice --confidence fwc_eom=9", ("--type", "speed", "--confidence", "fwc_eom=9", "--hugr", "20", "--gh", "60", "--desc", "x"), ("9", "fwc_eom")),
            ("direct choice --fwc-source fwc_eom=9", ("--type", "speed", "--hugr", "20", "--gh", "60", "--desc", "x", "--fwc", "6", "--fwc-source", "fwc_eom=9"), ("9", "fwc_eom")),
            ("amend choice --type fwc_eom=9", ("--amend", "aaaaaaaa", "--type", "fwc_eom=9"), ("9", "fwc_eom")),
            ("amend choice --subtype fwc_eom=9", ("--amend", "aaaaaaaa", "--type", "unlock", "--subtype", "fwc_eom=9"), ("9", "fwc_eom")),
            ("amend choice --confidence fwc_eom=9", ("--amend", "aaaaaaaa", "--confidence", "fwc_eom=9"), ("9", "fwc_eom")),
            ("amend choice --fwc-source fwc_eom=9", ("--amend", "aaaaaaaa", "--fwc-source", "fwc_eom=9"), ("9", "fwc_eom")),
        )
        for label, argv, forbidden in cases:
            with self.subTest(case=label):
                refused = self.run_sh(LOG_SH, *argv)
                printed = refused.stdout + refused.stderr
                self.assertNotEqual(refused.returncode, 0)
                self.assertEqual(refused.stdout, "")
                for token in forbidden:
                    self.assertNotIn(token, printed)
                self.assertEqual(self.log_path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
