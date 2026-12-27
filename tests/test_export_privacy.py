"""Regression test for the share export's tag-value and private-field privacy boundary."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SHARE_SCRIPT = ROOT / "scripts" / "ghost-hours-share.sh"


class ExportPrivacyTests(unittest.TestCase):
    def test_condition_tag_and_private_fields_never_occur_in_emitted_export_json(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            home = temp / "home"
            ghost_hours_dir = home / ".ghost-hours"
            ghost_hours_dir.mkdir(parents=True)
            log_path = temp / "input.jsonl"
            config_path = ghost_hours_dir / "config.json"

            rows = [
                {
                    "session_id": "session-privacy-fixture",
                    "ts": "2026-01-02T03:04:05Z",
                    "date": "2026-01-02",
                    "type": "speed",
                    "entry_class": "human",
                    "human_mins": 10,
                    "gh_mins": 20,
                    "desc": "private session summary",
                    "note": "private operator reflection",
                    "project": "private-project-name",
                    "seat": "private-seat-label",
                    "tags": ["condition:example", "other:private"],
                    "x-private-extension": "must-not-export",
                    "fwc": 6,
                    "fwc_source": "operator",
                    "fwc_eom": 5,
                    "source": "manual",
                    "schema_version": "1.0",
                },
                {
                    "type": "retrospection",
                    "schema_version": "1.0",
                    "ts": "2026-01-16T03:04:05Z",
                    "session_id": "session-privacy-fixture",
                    "fwr": 7,
                    "fwr_source": "manual",
                    "fwr_note": "private retro reflection",
                    "source": "manual",
                },
            ]
            log_path.write_text(
                "".join(json.dumps(row) + "\n" for row in rows),
                encoding="utf-8",
            )
            config_path.write_text(
                json.dumps(
                    {
                        "participant_id": "fixture-participant",
                        "log_path": str(log_path),
                    }
                ),
                encoding="utf-8",
            )

            env = os.environ.copy()
            env.update({"HOME": str(home), "GHOST_HOURS_LOG": str(log_path)})
            result = subprocess.run(
                ["bash", str(SHARE_SCRIPT), "--yes"],
                cwd=ROOT,
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )

            export_files = list((log_path.parent / "share").glob("*-export.json"))
            self.assertEqual(len(export_files), 1)
            emitted = json.loads(export_files[0].read_text(encoding="utf-8"))
            emitted_json = json.dumps(emitted)

            for secret in (
                "condition:example",
                "other:private",
                "private session summary",
                "private operator reflection",
                "private retro reflection",
                "private-project-name",
                "private-seat-label",
                "must-not-export",
                "session-privacy-fixture",
            ):
                self.assertNotIn(secret, emitted_json)

            self.assertEqual(emitted["x_suppressed_tags"], 1)
            self.assertEqual(emitted["x_suppressed_projects"], 1)
            self.assertEqual(len(emitted["entries"]), 1)

            entry = emitted["entries"][0]
            self.assertEqual(entry["fwr"], 7)
            self.assertEqual(entry["fwr_source"], "manual")
            for forbidden in (
                "condition",
                "desc",
                "note",
                "fwr_note",
                "project",
                "tags",
                "ts",
                "seat",
                "session_id",
                "x-private-extension",
            ):
                self.assertNotIn(forbidden, entry)

            self.assertIn("all tag values are excluded", result.stdout)


if __name__ == "__main__":
    unittest.main()
