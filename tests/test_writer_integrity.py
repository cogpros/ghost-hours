"""One guided flow logs one row, scores keep their source and their blind, and unclear answers are refused.

Source: the owner's approved 2026-12-31 fix list from the writer audit. Each test names its item.
"""

from __future__ import annotations

import fcntl
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
ADVANCE_SH = SCRIPTS / "advance.sh"
LOG_SH = SCRIPTS / "log-ghost-hours.sh"
STATS_SH = SCRIPTS / "ghost-hours-stats.sh"

spec = importlib.util.spec_from_file_location("ghost_hours_writer_integrity_test", SCRIPTS / "ghost_hours_writer.py")
writer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(writer)

SID = "44444444-4444-4444-8444-444444444444"
SILENT_SCORE = 9
# A finished flow, as advance.sh leaves it at the log step.
LOG_STATE = {
    "step": "log",
    "fwc_eom": SILENT_SCORE,
    "fwc": 6,
    "type": "speed",
    "subtype": None,
    "gh_mins": 60,
    "human_mins": 20,
    "gh_confidence": "high",
    "backlog": 0,
    "note": "First clean export in weeks",
    "desc": "Fixed the export script",
    "tags": "",
}


def session(sid: str = SID, day: str = "2026-12-28", **fields) -> dict:
    row = {
        "session_id": sid,
        "schema_version": "1.0",
        "ts": f"{day}T18:00:00Z",
        "date": day,
        "type": "speed",
        "entry_class": "human",
        "human_mins": 20,
        "gh_mins": 100,
        "gh_confidence": "high",
        "desc": "Fixed the export script",
        "fwc": 6,
        "fwc_source": "operator",
        "fwc_eom": SILENT_SCORE,
        "source": "claude-cli",
    }
    row.update(fields)
    return {key: value for key, value in row.items() if value is not None}


class ScriptTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.log_path = self.home / "log.jsonl"
        self.state_dir = self.home / ".claude" / "state" / "ghost-hours"
        self.state_file = self.state_dir / "current.json"
        self.config = self.home / ".ghost-hours" / "config.json"
        self.config.parent.mkdir(mode=0o700)
        self.env = {**os.environ, "HOME": str(self.home), "GHOST_HOURS_LOG": str(self.log_path)}
        self.env.pop("GHOST_HOURS_STATE_FILE", None)

    def run_sh(self, script: Path, *args: str, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(script), *args], env={**self.env, **env}, capture_output=True, text=True
        )

    def ok(self, script: Path, *args: str) -> str:
        result = self.run_sh(script, *args)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def refused(self, script: Path, *args: str) -> str:
        result = self.run_sh(script, *args)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        return result.stdout + result.stderr

    def set_state(self, **changes) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(json.dumps({**LOG_STATE, **changes}), encoding="utf-8")

    def state(self) -> dict:
        return json.loads(self.state_file.read_text(encoding="utf-8"))

    def write_log(self, *rows: dict) -> None:
        self.log_path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        self.log_path.chmod(0o600)

    def rows(self) -> list[dict]:
        return [json.loads(line) for line in self.log_path.read_text(encoding="utf-8").splitlines()]

    def resolved(self) -> dict:
        return writer.apply_amendments(self.rows())[0]


class FromStateTests(ScriptTestCase):
    """Fix list item 1: --from-state needs the log step and clears the state."""

    def test_a_finished_flow_logs_once_and_its_silent_score_reaches_no_other_session(self) -> None:
        self.set_state()
        self.ok(LOG_SH, "--from-state")
        self.assertNotIn("fwc_eom", self.state())
        self.refused(LOG_SH, "--from-state")
        self.refused(LOG_SH, "--from-state", "--type", "speed", "--hugr", "10", "--gh", "20", "--desc", "Second")
        self.assertEqual([row["fwc_eom"] for row in self.rows()], [SILENT_SCORE])

    def test_an_unfinished_or_unreadable_flow_logs_nothing(self) -> None:
        for state in ({**LOG_STATE, "step": "desc"}, {**LOG_STATE, "step": "done"}, ["log"]):
            with self.subTest(state=state):
                self.set_state()
                self.state_file.write_text(json.dumps(state), encoding="utf-8")
                self.refused(LOG_SH, "--from-state")
                self.assertFalse(self.log_path.exists())

    def test_a_refused_row_keeps_the_answers_for_a_retry(self) -> None:
        self.set_state(note="x" * 1001)
        before = self.state_file.read_bytes()
        self.refused(LOG_SH, "--from-state")
        self.assertEqual(self.state_file.read_bytes(), before)
        self.ok(LOG_SH, "--from-state", "--note", "Shorter")
        self.assertEqual(len(self.rows()), 1)

    def test_the_state_stays_locked_until_its_row_is_written(self) -> None:
        """Without the lock, two runs at once both read the finished flow and both log it."""
        self.set_state()
        self.write_log()
        # The script warns about this mode after it has read the state and before it writes.
        self.log_path.chmod(0o644)
        with open(self.log_path, "a", encoding="utf-8") as log:
            fcntl.flock(log, fcntl.LOCK_EX)
            run = subprocess.Popen(
                ["bash", str(LOG_SH), "--from-state"],
                env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
            )
            self.assertIn("permissions", run.stderr.readline())
            with open(self.state_file, encoding="utf-8") as state, self.assertRaises(BlockingIOError):
                fcntl.flock(state, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run.communicate()
        self.assertEqual(run.returncode, 0)
        self.assertEqual(self.state(), {"step": "done"})
        self.assertEqual(len(self.rows()), 1)

    def test_closing_the_flow_by_hand_drops_the_silent_score(self) -> None:
        self.set_state()
        self.ok(ADVANCE_SH, "--answer", "logged")
        self.assertIsNone(self.state()["fwc_eom"])


class AmendmentTests(ScriptTestCase):
    """Fix list items 2 and 3: score source, review above 25x, and the lock after a look-back."""

    def test_an_amended_fwc_is_the_operators(self) -> None:
        cases = (
            (session(fwc=None, fwc_source=None), (), "operator"),
            (session(day="2026-12-20", fwc_source="agent-blind"), (), "operator"),
            (session(day="2026-12-20"), ("--fwc-source", "agent-blind"), "agent-blind"),
        )
        for row, extra, expected in cases:
            with self.subTest(row=row, extra=extra):
                self.write_log(row)
                self.ok(LOG_SH, "--amend", SID, "--fwc", "7", *extra)
                self.assertEqual((self.resolved()["fwc"], self.resolved()["fwc_source"]), (7, expected))

    def test_an_amendment_above_25x_is_marked_for_review(self) -> None:
        cases = (
            (session(), ("--gh", "1200"), "review"),
            (session(), ("--hugr", "3"), "review"),
            (session(), ("--gh", "500"), "high"),
            (session(gh_mins=1200, gh_confidence="review"), ("--confidence", "high"), "review"),
            (session(gh_mins=1200), ("--desc", "Reworded"), "high"),
        )
        for row, change, expected in cases:
            with self.subTest(change=change):
                self.write_log(row)
                self.ok(LOG_SH, "--amend", SID, *change)
                self.assertEqual(self.resolved()["gh_confidence"], expected)

    def test_a_mistyped_confidence_is_refused_above_25x_too(self) -> None:
        self.write_log(session())
        before = self.log_path.read_bytes()
        high = ("--hugr", "10", "--gh", "600", "--confidence", "fwc_eom=9")
        for args in (("--amend", SID, *high), ("--type", "speed", "--desc", "Fixed the export script", *high)):
            with self.subTest(args=args):
                self.assertIn("Invalid gh_confidence", self.refused(LOG_SH, *args))
                self.assertEqual(self.log_path.read_bytes(), before)

    def test_only_look_backs_and_score_changes_depend_on_the_older_rows(self) -> None:
        """Source: review of this change; reading the whole log on every write let one bad line block them all."""
        self.log_path.write_bytes(b"\xff\xfe damaged line\n")
        writer.log_entry(session(), self.log_path)
        writer.log_entry(writer.build_amendment_entry(SID, {"gh_mins": 200}), self.log_path)
        self.assertEqual(len(self.log_path.read_bytes().splitlines()), 3)

    def test_a_look_back_locks_both_scores_and_nothing_else(self) -> None:
        self.write_log(session(), session("55555555-5555-4555-8555-555555555555"))
        writer.log_entry(writer.build_retrospection_entry(SID, 4), self.log_path)
        before = self.log_path.read_bytes()
        score_file = self.home / "silent-score"
        score_file.write_text("3\n", encoding="utf-8")

        self.assertIn("retrospection", self.refused(LOG_SH, "--amend", SID, "--fwc", "8"))
        self.refused(LOG_SH, "--amend", SID, "--blind-score-file", str(score_file))
        with self.assertRaises(writer.ValidationError):
            writer.log_entry(writer.build_retrospection_entry(SID, 8), self.log_path)
        self.assertEqual(self.log_path.read_bytes(), before)

        self.ok(LOG_SH, "--amend", SID, "--gh", "200")
        self.ok(LOG_SH, "--amend", "55555555", "--fwc", "8")
        writer.log_entry(
            writer.build_retrospection_entry("55555555-5555-4555-8555-555555555555", 8), self.log_path
        )


class ListingAndBacklogTests(ScriptTestCase):
    def test_retro_and_why_list_only_blind_operator_scored_sessions(self) -> None:
        """Fix list item 2: the list SKILL.md gives retro and why."""
        pilot_note = session(
            "note", type="methodology-note", fwc=None, fwc_source=None,
            tags=["exclude-export", "exclude-window:2026-12-10..2026-12-25"],
        )
        rows = [
            pilot_note,
            session("ready"),
            session("looked-back"),
            session("pilot", day="2026-12-20", source="infinitary"),
            session("agent", day="2026-12-20", fwc_source="agent-blind"),
            session("no-source", fwc_source=None),
            session("unscored", fwc=None, fwc_source=None),
            session("scored-later", fwc=None, fwc_source=None),
            writer.build_retrospection_entry("looked-back", 5),
            writer.build_amendment_entry("scored-later", {"fwc": 7, "fwc_source": "operator"}),
        ]
        listed = writer.sessions_awaiting_retrospection(rows)
        self.assertEqual([row["session_id"] for row in listed], ["ready", "scored-later"])

    def test_new_work_is_stored_as_zero_months_and_no_answer_is_left_out(self) -> None:
        """Fix list item 3: explicit 0 months stays distinct from unanswered."""
        base = ("--type", "speed", "--hugr", "20", "--gh", "60", "--desc", "Fixed the export script")
        self.ok(LOG_SH, *base, "--backlog", "0")
        self.ok(LOG_SH, *base)
        for backlog in (0, None):
            self.set_state(backlog=backlog)
            self.ok(LOG_SH, "--from-state")
        self.assertEqual([row.get("backlog_months") for row in self.rows()], [0, None, 0, None])
        self.assertEqual(self.rows()[0]["backlog_weight"], 0)


class FailureTests(ScriptTestCase):
    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root can write a read-only file")
    def test_a_failed_write_prints_the_answers_without_the_silent_score(self) -> None:
        """Fix list item 4."""
        self.write_log(session())
        self.log_path.chmod(0o400)
        self.set_state()
        score_file = self.home / "silent-score"
        score_file.write_text(f"{SILENT_SCORE}\n", encoding="utf-8")
        for args, kept in (
            (("--from-state",), "First clean export in weeks"),
            (("--amend", SID, "--blind-score-file", str(score_file), "--note", "Reworded"), "Reworded"),
        ):
            with self.subTest(args=args):
                printed = self.refused(LOG_SH, *args)
                recovery = next(line for line in printed.splitlines() if line.startswith("{"))
                self.assertIn(kept, recovery)
                self.assertNotIn("fwc_eom", recovery)
        self.assertEqual(self.state()["fwc_eom"], SILENT_SCORE)

    def test_a_malformed_config_neither_fails_a_logged_row_nor_is_overwritten(self) -> None:
        """Fix list item 5: a failure here made callers retry and log the session twice."""
        for content in ("{broken", "[]", '{"sessions_logged": "four"}'):
            with self.subTest(content=content):
                self.log_path.unlink(missing_ok=True)
                self.config.write_text(content, encoding="utf-8")
                self.set_state()
                result = self.run_sh(LOG_SH, "--from-state")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("do not log the session again", result.stderr)
                self.assertEqual(len(self.rows()), 1)
                self.assertEqual(self.config.read_text(encoding="utf-8"), content)


class AdvanceAnswerTests(ScriptTestCase):
    """Fix list item 5: an answer is read as given or refused, never guessed."""

    def answer(self, step: str, text: str) -> dict:
        self.set_state(step=step, note=None, subtype=None, backlog="unset", gh_confidence="unset")
        self.ok(ADVANCE_SH, "--answer", text)
        return self.state()

    def assert_refused(self, step: str, *answers: str) -> None:
        for text in answers:
            with self.subTest(step=step, refused=text):
                self.set_state(step=step)
                before = self.state_file.read_bytes()
                self.refused(ADVANCE_SH, "--answer", text)
                self.assertEqual(self.state_file.read_bytes(), before)

    def test_yes_and_no_steps(self) -> None:
        for text, subtype in (("yeah", "bypass"), ("Yes, easily", "bypass"), ("nope", "augmentation")):
            with self.subTest(text=text):
                self.assertEqual(self.answer("subtype_bypass", text)["subtype"], subtype)
        self.assertEqual(self.answer("subtype_restore", "yeah")["subtype"], "restoration")
        self.assertEqual(self.answer("type", "yeah")["type"], "speed")
        self.assert_refused("subtype_bypass", "clarify please?", "not really")

    def test_a_note_that_starts_like_a_skip_is_kept_word_for_word(self) -> None:
        for note in (
            "no, it was the third try that finally worked",
            "Can\u2019t remember the last time a fix felt this good",
            "Pass rate went from 60 to 100",
        ):
            with self.subTest(note=note):
                self.assertEqual(self.answer("note", note)["note"], note)
        for skip in ("no", "No thanks.", "nah, I'm good", "skip", "can\u2019t remember", ""):
            with self.subTest(skip=skip):
                self.assertIsNone(self.answer("note", skip)["note"])

    def test_felt_weight(self) -> None:
        for text, score in (("7", 7), ("about 8/10", 8), ("6-7", 6), ("hmm...7", 7)):
            with self.subTest(text=text):
                self.assertEqual(self.answer("fwc", text)["fwc"], score)
        self.assert_refused("fwc", "maybe -4", "minus 4", "7.5", ".5", "about .8")

    def test_backlog(self) -> None:
        cases = (
            ("0", 0), ("new", 0), ("0, it's new", 0), ("3", 3), ("about 1.5", 1.5),
            ("~3 months", 3), ("It sat there for 6 months.", 6), ("not sure", None), ("don\u2019t know", None),
        )
        for text, months in cases:
            with self.subTest(text=text):
                self.assertEqual(self.answer("backlog", text)["backlog"], months)
        self.assert_refused(
            "backlog", "2 years", "2yrs", "3 weeks", "about -3 months", "minus 3", "2-3 months",
            "since 2024", "6 months, maybe a year", "a while", "1,000",
        )

    def test_confidence(self) -> None:
        self.assertEqual(self.answer("gh_confidence", "Pretty high")["gh_confidence"], "high")
        self.assert_refused("gh_confidence", "um not sure", "low to medium", "")

    def test_minutes(self) -> None:
        for text in ("gh=360,human=45", "gh=360 min, human=45 min", "human=45 gh=360"):
            with self.subTest(text=text):
                state = self.answer("gh_estimate", text)
                self.assertEqual((state["gh_mins"], state["human_mins"]), (360, 45))
        self.assert_refused("gh_estimate", "gh=8h,human=45", "gh=-60,human=45", "gh=1,200,human=45", "gh=2.5,human=1")
        self.assertEqual(self.answer("gh_sanity", "gh=90")["gh_mins"], 90)
        self.assert_refused("gh_sanity", "gh=8h", "gh=-60")

    def test_the_state_folder_is_private(self) -> None:
        self.state_dir.mkdir(parents=True)
        self.state_dir.chmod(0o755)
        self.ok(ADVANCE_SH, "--start")
        self.assertEqual(self.state_dir.stat().st_mode & 0o777, 0o700)

        custom, shared = self.home / "custom", self.home / "shared"
        shared.mkdir()
        shared.chmod(0o755)
        for folder, mode in ((custom, 0o700), (shared, 0o755)):
            started = self.run_sh(ADVANCE_SH, "--start", GHOST_HOURS_STATE_FILE=str(folder / "current.json"))
            self.assertEqual(started.returncode, 0, started.stderr)
            self.assertEqual(folder.stat().st_mode & 0o777, mode)


class CardTimeStatsTests(ScriptTestCase):
    """Source: the owner's ruling that card-time (regime:R6) rows run on a different clock."""

    def test_card_minutes_stay_out_of_hours_and_ratios_and_are_counted(self) -> None:
        card_time = {"source": "infinitary", "human_mins": 2, "gh_mins": 1070, "tags": ["regime:R6"]}
        self.write_log(
            session("paired-speed", human_mins=60, gh_mins=300),
            session("paired-unlock", type="unlock", subtype="bypass", human_mins=60, gh_mins=600),
            session("card-speed", **card_time),
            session("card-unlock", **{**card_time, "type": "unlock", "subtype": "bypass"}),
            writer.build_amendment_entry("card-unlock", {"tags": ["retagged"]}),
        )
        report = self.ok(STATS_SH)
        self.assertIn("Sessions:   4", report)
        self.assertIn("Leverage:   7.5x", report)
        self.assertIn("HH: 1.0h | GH: 5.0h | Leverage: 5.0x", report)
        self.assertIn("HH: 1.0h | GH: 10h (1.2 work-days) | CR: 10.0x", report)
        self.assertIn("Left out:   2 Regime R6 session(s)", report)

    def test_a_period_with_only_card_time_has_no_ratio(self) -> None:
        self.write_log(session("card", tags=["regime:R6"]))
        self.assertIn("Leverage:   n/a", self.ok(STATS_SH))

    def test_a_report_without_card_time_mentions_none(self) -> None:
        self.write_log(session("paired"))
        report = self.ok(STATS_SH)
        self.assertIn("Leverage:   5.0x", report)
        self.assertNotIn("Left out", report)


if __name__ == "__main__":
    unittest.main()
