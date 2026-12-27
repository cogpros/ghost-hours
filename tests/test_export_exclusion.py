"""Export exclusion windows (SPEC.md, "Export Exclusion Windows").

Intent: Infinitary sessions inside a window that a methodology note tags exclude-export
stay out of the export, the refreshed dataset, the stats report and the retro listing.
Source: the owner's decision to bracket the 2026-12-10..2026-12-25 R5-infinitary-pilot.

The note's tags match the ones on the real note. Session rows are invented, because a
real pilot row committed here would publish what the exclusion holds back.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


writer = load_module("ghost_hours_writer_exclusion_test", SCRIPTS / "ghost_hours_writer.py")
refresh_mod = load_module("refresh_dataset_exclusion_test", SCRIPTS / "refresh-dataset.py")

PILOT_TAGS = [
    "regime:R5-infinitary-pilot",
    "exclude-window:2026-12-10..2026-12-25",
    "exclude-primary",
    "exclude-fw-r",
    "exclude-export",
    "hold-from:2026-12-25",
]


def session(sid: str, day: str, source: str, human: int, gh: int) -> dict:
    return {
        "session_id": sid,
        "schema_version": "1.0",
        "ts": f"{day}T18:00:00Z",
        "date": day,
        "type": "speed",
        "entry_class": "human",
        "human_mins": human,
        "gh_mins": gh,
        "desc": f"Session {sid}",
        "fwc": 6,
        "fwc_source": "operator",
        "source": source,
    }


def retrospection(sid: str, fwr: int) -> dict:
    return {
        "type": "retrospection",
        "schema_version": "1.0",
        "ts": "2026-12-26T18:00:00Z",
        "session_id": sid,
        "fwr": fwr,
        "fwr_source": "manual",
        "source": "claude-cli",
    }


def note(sid: str, day: str, tags: list[str]) -> dict:
    return {
        **session(sid, day, "infinitary", 0, 0),
        "type": "methodology-note",
        "tags": tags,
    }


def pilot_note(tags: list[str]) -> dict:
    return note("pilot-note", "2026-12-26", tags)


LOG_ROWS = [
    session("before-window", "2026-12-09", "infinitary", 10, 40),
    session("first-day", "2026-12-10", "infinitary", 100, 9000),
    session("other-tool", "2026-12-15", "claude-cli", 20, 80),
    note("note-in-window", "2026-12-20", ["condition:example"]),
    {
        **session("last-day", "2026-12-25", "infinitary", 100, 9000),
        "type": "unlock",
        "subtype": "augmentation",
    },
    session("after-window", "2026-12-26", "infinitary", 30, 120),
    retrospection("first-day", 9),
    retrospection("other-tool", 7),
    pilot_note(PILOT_TAGS),
]


class ExportExclusionTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.log_path = self.root / "log.jsonl"
        self.env = {
            **os.environ,
            "HOME": str(self.root / "home"),
            "GHOST_HOURS_LOG": str(self.log_path),
        }

    def write_log(self, rows: list[dict]) -> None:
        self.log_path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

    def run_script(self, *command: str) -> subprocess.CompletedProcess:
        return subprocess.run(command, env=self.env, capture_output=True, text=True)

    def test_window_covers_both_end_days_and_only_infinitary_sessions(self) -> None:
        kept, excluded = writer.split_export_excluded(LOG_ROWS)

        self.assertEqual([r["session_id"] for r in excluded], ["first-day", "last-day"])
        self.assertEqual(
            [(r["type"], r["session_id"]) for r in kept],
            [
                ("speed", "before-window"),
                ("speed", "other-tool"),
                ("methodology-note", "note-in-window"),
                ("speed", "after-window"),
                ("retrospection", "other-tool"),
                ("methodology-note", "pilot-note"),
            ],
        )

    def test_window_without_exclude_export_leaves_every_row_in(self) -> None:
        rows = LOG_ROWS[:-1] + [pilot_note(["exclude-window:2026-12-10..2026-12-25"])]
        self.assertEqual(writer.split_export_excluded(rows), (rows, []))

    def test_unreadable_window_stops_export_and_stats(self) -> None:
        for case, window in enumerate((
            [],
            ["exclude-window:2026-12-10"],
            ["exclude-window:2026-12-25..2026-12-10"],
            ["exclude-window:2026-13-01..2026-13-02"],
            ["exclude-window:2026-12-10..2026-12-25", "exclude-window:2027-01-05"],
        )):
            with self.subTest(window=window):
                out = self.root / f"export-{case}.json"
                self.write_log(LOG_ROWS[:-1] + [pilot_note(["exclude-export", *window])])
                share = self.run_script(
                    "bash", str(SCRIPTS / "ghost-hours-share.sh"),
                    "--yes", "--no-save-config", "--output", str(out),
                )
                stats = self.run_script("bash", str(SCRIPTS / "ghost-hours-stats.sh"))
                for result in (share, stats):
                    self.assertEqual(result.returncode, 1)
                    self.assertIn("Error: Methodology note pilot-note", result.stderr)
                self.assertFalse(out.exists())

    def test_date_comparison_handles_time_parts_unpadded_dates_and_whitespace(self) -> None:
        """Source: export-exclusion rule; plain string order fails on time parts, missing zero padding, and whitespace."""
        rows = [
            {**session("unpadded-before", "2026-12-02", "infinitary", 10, 40), "date": "2026-12-2"},
            {**session("unpadded-in", "2026-12-05", "infinitary", 20, 80), "date": "2026-12-5"},
            {**session("padded-ws", "2026-12-15", "infinitary", 20, 80), "date": " 2026-12-15 "},
            {**session("time-part-end", "2026-12-25", "infinitary", 20, 80), "date": "2026-12-25T18:00:00Z"},
            {**session("ts-fallback-end", "2026-12-25", "infinitary", 20, 80), "date": "", "ts": "2026-12-25T23:59:59Z"},
            pilot_note(["exclude-export", "exclude-window:2026-12-05..2026-12-25"]),
        ]
        kept, excluded = writer.split_export_excluded(rows)
        self.assertEqual(
            [r["session_id"] for r in excluded],
            ["unpadded-in", "padded-ws", "time-part-end", "ts-fallback-end"],
        )
        self.assertEqual([r["session_id"] for r in kept], ["unpadded-before", "pilot-note"])

        self.write_log(rows)
        since_mid = self.run_script("bash", str(SCRIPTS / "ghost-hours-stats.sh"), "--since", "2026-12-15")
        self.assertEqual(since_mid.returncode, 0, since_mid.stderr)
        self.assertIn("No sessions found for: Since 2026-12-15", since_mid.stdout)
        self.assertIn("Left out: 3 Infinitary session(s)", since_mid.stdout)

        since_start = self.run_script("bash", str(SCRIPTS / "ghost-hours-stats.sh"), "--since", "2026-12-01")
        self.assertEqual(since_start.returncode, 0, since_start.stderr)
        self.assertIn("Sessions:   1\n", since_start.stdout)
        self.assertIn("Left out:   4 Infinitary session(s)", since_start.stdout)

    def test_unreadable_infinitary_date_stops_export_and_stats_when_window_is_active(self) -> None:
        """Source: export-exclusion rule; an unreadable date must fail closed instead of leaking past an exclusion window."""
        for case, bad_row in enumerate((
            {**session("slash-date", "2026-12-15", "infinitary", 20, 80), "date": "12/15/2026"},
            {**session("impossible-day", "2026-12-15", "infinitary", 20, 80), "date": "2026-02-30"},
            {**session("bad-time", "2026-12-15", "infinitary", 20, 80), "date": "2026-12-15T99:99:99Z"},
            {**session("int-date", "2026-12-15", "infinitary", 20, 80), "date": 20261215},
            {**session("blank-both", "2026-12-15", "infinitary", 20, 80), "date": "", "ts": ""},
        )):
            with self.subTest(sid=bad_row["session_id"]):
                out = self.root / f"bad-date-{case}.json"
                self.write_log([bad_row, pilot_note(PILOT_TAGS)])
                share = self.run_script(
                    "bash", str(SCRIPTS / "ghost-hours-share.sh"),
                    "--yes", "--no-save-config", "--output", str(out),
                )
                stats = self.run_script("bash", str(SCRIPTS / "ghost-hours-stats.sh"))
                for result in (share, stats):
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(f"Error: Session {bad_row['session_id']} has an unreadable date", result.stderr)
                self.assertFalse(out.exists())

    def test_refresh_publishes_no_pilot_row_or_figure(self) -> None:
        self.write_log(LOG_ROWS)
        repo = self.root / "repo"
        (repo / "scripts").mkdir(parents=True)
        for name in ("refresh-dataset.py", "ghost-hours-share.sh", "ghost_hours_writer.py"):
            shutil.copy2(SCRIPTS / name, repo / "scripts" / name)
        readme = repo / "README.md"
        readme.write_text(
            f"{refresh_mod.STATS_START}\n{refresh_mod.STATS_END}\n"
            f"{refresh_mod.DATASET_START}\n{refresh_mod.DATASET_END}\n",
            encoding="utf-8",
        )

        result = self.run_script(sys.executable, str(repo / "scripts" / "refresh-dataset.py"))
        self.assertEqual(result.returncode, 0, result.stderr)

        (dataset,) = (repo / "dataset").glob("ghost-hours-export-*.json")
        export = json.loads(dataset.read_text(encoding="utf-8"))
        self.assertEqual(
            [(e["type"], e["date"], e.get("fwr")) for e in export["entries"]],
            [
                ("speed", "2026-12-09", None),
                ("speed", "2026-12-15", 7),
                ("methodology-note", "2026-12-20", None),
                ("speed", "2026-12-26", None),
                ("methodology-note", "2026-12-26", None),
            ],
        )
        self.assertEqual(export["retrospection_count"], 1)
        figures = readme.read_text(encoding="utf-8")
        self.assertIn("| Sessions | 3 |", figures)
        # (40 + 80 + 120) / (10 + 20 + 30); the pilot rows would lift it to 70.2x.
        self.assertIn("interactive sessions only | 4.0x |", figures)

    def test_stats_leaves_pilot_out_and_says_how_many(self) -> None:
        self.write_log(LOG_ROWS)
        stats = str(SCRIPTS / "ghost-hours-stats.sh")

        everything = self.run_script("bash", stats)
        self.assertEqual(everything.returncode, 0, everything.stderr)
        self.assertIn("Sessions:   3\n", everything.stdout)
        self.assertIn("Leverage:   4.0x", everything.stdout)
        self.assertIn("Left out:   2 Infinitary session(s)", everything.stdout)

        # Drop the one kept row on or after 2026-12-16, so only a pilot row is in range.
        self.write_log([r for r in LOG_ROWS if r["session_id"] != "after-window"])
        pilot_only = self.run_script("bash", stats, "--since", "2026-12-16")
        self.assertEqual(pilot_only.returncode, 0, pilot_only.stderr)
        self.assertIn("No sessions found for: Since 2026-12-16", pilot_only.stdout)
        self.assertIn("Left out: 1 Infinitary session(s)", pilot_only.stdout)

    def test_retro_instruction_reads_a_log_without_pilot_rows(self) -> None:
        self.write_log(LOG_ROWS)
        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        retro = skill.split("## /ghost-hours retro\n", 1)[1].split("\n## ", 1)[0]
        expression = re.search(r"^1\. .*?`(ghost_hours_writer\.[^`]+)`", retro, re.MULTILINE)[1]

        with mock.patch.dict(os.environ, {"GHOST_HOURS_LOG": str(self.log_path)}), \
                contextlib.redirect_stderr(io.StringIO()):
            rows = eval(expression, {"ghost_hours_writer": writer})
        self.assertEqual(
            [r["session_id"] for r in rows if r["type"] in ("speed", "unlock")],
            ["before-window", "other-tool", "after-window"],
        )


if __name__ == "__main__":
    unittest.main()
