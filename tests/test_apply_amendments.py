"""Regression tests for shared session_id handling in amendments and share export."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
SHARE_SCRIPT = SCRIPTS_DIR / "ghost-hours-share.sh"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import ghost_hours_writer as writer  # noqa: E402


class SharedSessionIdTests(unittest.TestCase):
    def test_shared_session_id_legacy_pair_stays_distinct_in_order(self):
        # Legacy mixed-type pair (unlock + speed) and same-type pair sharing session_ids
        # must both survive apply_amendments as distinct rows in log order.
        mixed_sid = "11111111-1111-4111-8111-111111111111"
        same_type_sid = "22222222-2222-4222-8222-222222222222"
        unique_sid = "33333333-3333-4333-8333-333333333333"

        raw_entries = [
            {
                "session_id": same_type_sid,
                "ts": "2026-07-09T14:00:00Z",
                "date": "2026-07-09",
                "type": "unlock",
                "subtype": "restoration",
                "entry_class": "human",
                "human_mins": 346,
                "gh_mins": 2040,
                "desc": "first unlock in legacy pair",
                "source": "claude-cli",
                "schema_version": "1.0",
            },
            {
                "session_id": same_type_sid,
                "ts": "2026-07-09T20:00:00Z",
                "date": "2026-07-09",
                "type": "unlock",
                "subtype": "bypass",
                "entry_class": "human",
                "human_mins": 48,
                "gh_mins": 480,
                "desc": "second unlock in legacy pair",
                "source": "claude-cli",
                "schema_version": "1.0",
            },
            {
                "session_id": mixed_sid,
                "ts": "2026-08-19T18:00:00Z",
                "date": "2026-08-19",
                "type": "unlock",
                "subtype": "restoration",
                "entry_class": "human",
                "human_mins": 218,
                "gh_mins": 3600,
                "desc": "earlier unlock row",
                "source": "claude-cli",
                "schema_version": "1.0",
            },
            {
                "session_id": mixed_sid,
                "ts": "2026-08-20T15:00:00Z",
                "date": "2026-08-20",
                "type": "speed",
                "entry_class": "human",
                "human_mins": 26,
                "gh_mins": 240,
                "desc": "later speed row",
                "source": "claude-cli",
                "schema_version": "1.0",
            },
            {
                "session_id": unique_sid,
                "ts": "2026-08-21T12:00:00Z",
                "date": "2026-08-21",
                "type": "speed",
                "entry_class": "human",
                "human_mins": 15,
                "gh_mins": 90,
                "desc": "unique session",
                "source": "claude-cli",
                "schema_version": "1.0",
            },
        ]

        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            resolved = writer.apply_amendments(raw_entries)

        self.assertEqual(stderr.getvalue(), "")
        self.assertEqual(len(resolved), 5)
        self.assertEqual(
            [(r["date"], r["type"], r["human_mins"], r["gh_mins"]) for r in resolved],
            [
                ("2026-07-09", "unlock", 346, 2040),
                ("2026-07-09", "unlock", 48, 480),
                ("2026-08-19", "unlock", 218, 3600),
                ("2026-08-20", "speed", 26, 240),
                ("2026-08-21", "speed", 15, 90),
            ],
        )
        self.assertIsNot(resolved[0], resolved[1])
        self.assertIsNot(resolved[2], resolved[3])
        self.assertIsNot(resolved[0], raw_entries[0])

    def test_amendment_applies_only_to_unique_session_id_and_warns_on_shared_id(self):
        # An amendment updates its target only when exactly one speed/unlock row
        # carries that session_id; shared ids are left untouched with a stderr warning.
        shared_sid = "44444444-4444-4444-8444-444444444444"
        unique_sid = "55555555-5555-4555-8555-555555555555"
        noted_sid = "66666666-6666-4666-8666-666666666666"

        raw_entries = [
            {
                "session_id": shared_sid,
                "ts": "2026-08-19T18:00:00Z",
                "date": "2026-08-19",
                "type": "unlock",
                "subtype": "restoration",
                "entry_class": "human",
                "human_mins": 218,
                "gh_mins": 3600,
                "desc": "shared row 1",
                "source": "claude-cli",
                "schema_version": "1.0",
            },
            {
                "session_id": shared_sid,
                "ts": "2026-08-20T15:00:00Z",
                "date": "2026-08-20",
                "type": "speed",
                "entry_class": "human",
                "human_mins": 26,
                "gh_mins": 240,
                "desc": "shared row 2",
                "source": "claude-cli",
                "schema_version": "1.0",
            },
            {
                "session_id": unique_sid,
                "ts": "2026-08-21T12:00:00Z",
                "date": "2026-08-21",
                "type": "speed",
                "entry_class": "human",
                "human_mins": 20,
                "gh_mins": 120,
                "desc": "unique target",
                "source": "claude-cli",
                "schema_version": "1.0",
            },
            {
                "session_id": noted_sid,
                "ts": "2026-08-22T12:00:00Z",
                "date": "2026-08-22",
                "type": "speed",
                "entry_class": "human",
                "human_mins": 30,
                "gh_mins": 180,
                "desc": "unique session with co-located methodology-note",
                "source": "claude-cli",
                "schema_version": "1.0",
            },
            {
                "session_id": noted_sid,
                "ts": "2026-08-22T12:05:00Z",
                "date": "2026-08-22",
                "type": "methodology-note",
                "entry_class": "human",
                "human_mins": 0,
                "gh_mins": 0,
                "desc": "migration note sharing id",
                "source": "claude-cli",
                "schema_version": "1.0",
            },
            {
                "ts": "2026-08-25T10:00:00Z",
                "type": "amendment",
                "session_id": shared_sid,
                "changes": {"human_mins": 999},
                "source": "claude-cli",
                "schema_version": "1.0",
            },
            {
                "ts": "2026-08-25T10:01:00Z",
                "type": "amendment",
                "session_id": unique_sid,
                "changes": {"human_mins": 25, "gh_mins": 150},
                "source": "claude-cli",
                "schema_version": "1.0",
            },
            {
                "ts": "2026-08-25T10:02:00Z",
                "type": "amendment",
                "session_id": noted_sid,
                "changes": {"human_mins": 35},
                "source": "claude-cli",
                "schema_version": "1.0",
            },
        ]

        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            resolved = writer.apply_amendments(raw_entries)

        self.assertIn(shared_sid, stderr.getvalue())
        self.assertIn("2 matching speed/unlock rows", stderr.getvalue())
        self.assertEqual(len(resolved), 5)
        self.assertEqual(resolved[0]["human_mins"], 218)
        self.assertEqual(resolved[1]["human_mins"], 26)
        self.assertEqual(resolved[2]["human_mins"], 25)
        self.assertEqual(resolved[2]["gh_mins"], 150)
        self.assertEqual(resolved[3]["human_mins"], 35)
        self.assertEqual(resolved[4]["type"], "methodology-note")
        self.assertEqual(resolved[4]["human_mins"], 0)

    def test_share_export_keeps_legacy_pair_distinct_and_guards_shared_retrospection(self):
        # End-to-end check on ghost-hours-share.sh: legacy shared-id pair ships as
        # two distinct rows, and a retrospection targeting a shared session_id warns
        # and does not attach fwr to either row while unique retros still fold in.
        shared_sid = "77777777-7777-4777-8777-777777777777"
        unique_sid = "88888888-8888-4888-8888-888888888888"

        rows = [
            {
                "session_id": shared_sid,
                "ts": "2026-08-19T18:00:00Z",
                "date": "2026-08-19",
                "type": "unlock",
                "subtype": "restoration",
                "entry_class": "human",
                "human_mins": 218,
                "gh_mins": 3600,
                "desc": "shared unlock",
                "source": "claude-cli",
                "schema_version": "1.0",
            },
            {
                "session_id": shared_sid,
                "ts": "2026-08-20T15:00:00Z",
                "date": "2026-08-20",
                "type": "speed",
                "entry_class": "human",
                "human_mins": 26,
                "gh_mins": 240,
                "desc": "shared speed",
                "source": "claude-cli",
                "schema_version": "1.0",
            },
            {
                "session_id": unique_sid,
                "ts": "2026-08-21T12:00:00Z",
                "date": "2026-08-21",
                "type": "speed",
                "entry_class": "human",
                "human_mins": 15,
                "gh_mins": 90,
                "desc": "unique speed",
                "source": "claude-cli",
                "schema_version": "1.0",
            },
            {
                "ts": "2026-08-25T10:00:00Z",
                "type": "retrospection",
                "session_id": shared_sid,
                "fwr": 8,
                "fwr_source": "manual",
                "source": "claude-cli",
                "schema_version": "1.0",
            },
            {
                "ts": "2026-08-25T10:05:00Z",
                "type": "retrospection",
                "session_id": unique_sid,
                "fwr": 6,
                "fwr_source": "manual",
                "source": "claude-cli",
                "schema_version": "1.0",
            },
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            home = temp / "home"
            gh_dir = home / ".ghost-hours"
            gh_dir.mkdir(parents=True)
            log_path = temp / "input.jsonl"
            log_path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
            (gh_dir / "config.json").write_text(
                json.dumps({"participant_id": "fixture-participant", "log_path": str(log_path)})
            )

            env = os.environ.copy()
            env.update({"HOME": str(home), "GHOST_HOURS_LOG": str(log_path)})
            proc = subprocess.run(
                [str(SHARE_SCRIPT), "--yes"],
                cwd=ROOT,
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )

            self.assertIn(shared_sid, proc.stderr)
            self.assertIn("Skipping retrospection fold", proc.stderr)

            export_files = list((log_path.parent / "share").glob("*-export.json"))
            self.assertEqual(len(export_files), 1)
            exported = json.loads(export_files[0].read_text())

            entries = exported["entries"]
            session_rows = [e for e in entries if e["type"] in ("speed", "unlock")]
            retro_rows = [e for e in entries if e["type"] == "retrospection"]

            self.assertEqual(
                [(e["date"], e["type"], e["human_mins"], e["gh_mins"]) for e in session_rows],
                [
                    ("2026-08-19", "unlock", 218, 3600),
                    ("2026-08-20", "speed", 26, 240),
                    ("2026-08-21", "speed", 15, 90),
                ],
            )
            self.assertNotIn("fwr", session_rows[0])
            self.assertNotIn("fwr", session_rows[1])
            self.assertEqual(session_rows[2].get("fwr"), 6)
            self.assertEqual(session_rows[2].get("fwr_source"), "manual")
            self.assertEqual(len(retro_rows), 1)
            self.assertEqual(retro_rows[0]["fwr"], 8)
            self.assertNotIn("session_id", retro_rows[0])


if __name__ == "__main__":
    unittest.main()
