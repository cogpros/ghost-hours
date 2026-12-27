"""The log takes only the operator's own FW-C on rows dated 2026-12-26 or later.

Source: the owner's 2026-12-26 method ruling, "No model's estimate enters" the log, applied
to the writer every terminal close logs through. Earlier delegated rows are history: they
stay valid, exportable and correctable.
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
LOG_SH = ROOT / "scripts" / "log-ghost-hours.sh"

spec = importlib.util.spec_from_file_location(
    "ghost_hours_writer_operator_scores_test", ROOT / "scripts" / "ghost_hours_writer.py"
)
writer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(writer)


def row(day: str, fwc_source: str, sid: str = "33333333-3333-4333-8333-333333333333") -> dict:
    return {
        "session_id": sid,
        "schema_version": "1.0",
        "ts": f"{day}T18:00:00Z",
        "date": day,
        "type": "speed",
        "entry_class": "human",
        "human_mins": 20,
        "gh_mins": 90,
        "desc": "Fixed the export script",
        "source": "claude-cli",
        "fwc": 6,
        "fwc_source": fwc_source,
        "fwc_eom": 5,
    }


class OperatorScoresOnlyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.log_path = self.home / "log.jsonl"

    def log_sh(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(LOG_SH), *args],
            env={**os.environ, "HOME": str(self.home), "GHOST_HOURS_LOG": str(self.log_path)},
            capture_output=True,
            text=True,
        )

    def test_terminal_log_command_refuses_an_agent_score_and_takes_the_operators(self) -> None:
        session = ("--type", "speed", "--hugr", "20", "--gh", "90", "--desc", "Fixed the export script", "--fwc", "6")
        for source in ("agent-blind", "eom-blind"):
            with self.subTest(source=source):
                refused = self.log_sh(*session, "--fwc-source", source)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn("from 2026-12-26 Ghost Hours takes only the operator's own scores", refused.stderr)
                self.assertFalse(self.log_path.exists())
        logged = self.log_sh(*session, "--fwc-source", "operator")
        self.assertEqual(logged.returncode, 0, logged.stderr)
        rows = [json.loads(line) for line in self.log_path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([entry["fwc_source"] for entry in rows], ["operator"])

    def test_gate_starts_on_its_date(self) -> None:
        writer.log_entry(row("2026-12-25", "agent-blind"), self.log_path)
        before = self.log_path.read_bytes()
        with self.assertRaises(writer.ValidationError):
            writer.log_entry(row("2026-12-26", "agent-blind"), self.log_path)
        self.assertEqual(self.log_path.read_bytes(), before)

    def test_an_unreadable_date_cannot_pass_as_an_earlier_day(self) -> None:
        """Source: a review found that text order let an empty or non-ISO date through the gate."""
        for day in ("", "12/27/2026", " 2026-12-27"):
            with self.subTest(date=day), self.assertRaises(writer.ValidationError):
                writer.log_entry({**row("2026-12-27", "agent-blind"), "date": day}, self.log_path)
        self.assertFalse(self.log_path.exists())
        writer.log_entry({**row("2026-12-25", "agent-blind"), "date": ""}, self.log_path)
        self.assertTrue(self.log_path.exists())

    def test_gate_reads_a_date_the_way_the_export_does(self) -> None:
        """Source: the owner's 2026-12-27 ask that the gate use the shared date reader."""
        for day in ("2026-9-4", " 2026-12-25 ", "2026-12-25T18:00:00Z"):
            with self.subTest(earlier=day):
                writer.refuse_agent_score({**row("2026-12-27", "agent-blind"), "date": day})
        for day in ("2026-12-26T00:30:00", "2027-1-2"):
            with self.subTest(later=day), self.assertRaises(writer.ValidationError):
                writer.refuse_agent_score({**row("2026-12-25", "agent-blind"), "date": day})

    def test_amendment_cannot_turn_a_new_row_into_an_agent_score(self) -> None:
        new, old = "44444444-4444-4444-8444-444444444444", "55555555-5555-4555-8555-555555555555"
        self.log_path.write_text(
            json.dumps(row("2026-12-26", "operator", new)) + "\n" + json.dumps(row("2026-12-25", "operator", old)) + "\n",
            encoding="utf-8",
        )
        before = self.log_path.read_bytes()
        refused = self.log_sh("--amend", new, "--fwc", "4", "--fwc-source", "agent-blind")
        self.assertNotEqual(refused.returncode, 0)
        self.assertEqual(self.log_path.read_bytes(), before)
        corrected = self.log_sh("--amend", old, "--fwc-source", "agent-blind")
        self.assertEqual(corrected.returncode, 0, corrected.stderr)


if __name__ == "__main__":
    unittest.main()
