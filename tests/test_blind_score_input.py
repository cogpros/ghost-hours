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


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
ADVANCE_SH = SCRIPTS / "advance.sh"
LOG_SH = SCRIPTS / "log-ghost-hours.sh"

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


if __name__ == "__main__":
    unittest.main()
