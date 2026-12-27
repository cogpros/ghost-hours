"""Tests for Antigravity (agy) CLI transcript extraction, close flow, and skill contract."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
EXTRACTOR = ROOT / "collection" / "closing-time" / "scripts" / "session-fact-sheet.py"
CLI_CLOSE = ROOT / "collection" / "closing-time" / "scripts" / "cli-close.py"
CLOSING_SKILL = ROOT / "collection" / "closing-time" / "SKILL.md"

SID = "22222222-2222-4222-8222-222222222222"


def write_jsonl(path: Path, rows: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


def sample_agy_records() -> list[dict]:
    return [
        {
            "type": "USER_INPUT",
            "source": "SYSTEM_NOTIFICATION",
            "created_at": "2026-12-16T10:00:00Z",
            "content": "Background notification that must be ignored",
        },
        {
            "type": "USER_INPUT",
            "source": "USER_EXPLICIT",
            "created_at": "2026-12-16T10:00:00Z",
            "content": "Ship the unified closing-time skill",
        },
        {
            "type": "PLANNER_RESPONSE",
            "created_at": "2026-12-16T10:01:00Z",
            "tool_calls": [
                {"name": "read_file", "args": {"Path": "/tmp/example/SKILL.md"}},
                {"name": "edit_file", "args": {"Path": "/tmp/example/cli-close.py"}},
            ],
        },
        {
            "type": "GENERIC",
            "created_at": "2026-12-16T10:02:00Z",
            "content": "tool result",
        },
        {
            "type": "USER_INPUT",
            "source": "USER_EXPLICIT",
            "created_at": "2026-12-16T10:05:00Z",
            "content": "Run the tests and seal it",
        },
        {
            "type": "PLANNER_RESPONSE",
            "created_at": "2026-12-16T10:06:00Z",
            "tool_calls": [
                {"name": "run_command", "args": {"CommandLine": "python3 -m unittest"}},
            ],
        },
    ]


class AgyExtractorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def run_extractor(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(EXTRACTOR), *map(str, args)],
            env={**os.environ, "HOME": str(self.root)},
            capture_output=True,
            text=True,
        )

    def test_extracts_nested_system_generated_transcript_and_timing(self) -> None:
        transcript = write_jsonl(
            self.root / SID / ".system_generated" / "logs" / "transcript.jsonl",
            sample_agy_records(),
        )
        res = self.run_extractor(
            "--runtime", "agy",
            "--session-id", SID,
            "--transcript", str(transcript),
            "--seat", "antigravity",
            "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        payload = json.loads(res.stdout)
        self.assertEqual(payload["session_id"], SID)
        self.assertEqual(payload["runtime"], "agy")
        self.assertEqual(payload["source"], "agy-cli")
        self.assertEqual(payload["seat"], "antigravity")
        self.assertEqual(payload["intent"], "Ship the unified closing-time skill")
        self.assertEqual(
            payload["user_quotes"],
            ["Ship the unified closing-time skill", "Run the tests and seal it"],
        )
        # 10:00->10:02 (2m agent), 10:02->10:05 (3m human), 10:05->10:06 (1m agent).
        self.assertEqual(payload["human_mins"], 3.0)
        self.assertEqual(payload["agent_mins"], 3.0)
        self.assertEqual(payload["hugr_mins"], 6.0)
        self.assertIn("1 Read", payload["fact_sheet"])
        self.assertIn("1 Edit", payload["fact_sheet"])
        self.assertIn("1 Bash", payload["fact_sheet"])
        self.assertIn("2 unique", payload["fact_sheet"])

    def test_accepts_direct_session_directory_transcript(self) -> None:
        transcript = write_jsonl(self.root / SID / "transcript.jsonl", sample_agy_records())
        res = self.run_extractor(
            "--runtime", "agy",
            "--session-id", SID,
            "--transcript", str(transcript),
            "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["source"], "agy-cli")

    def test_rejects_wrong_id_wrong_format_and_bad_timestamps(self) -> None:
        transcript = write_jsonl(self.root / SID / "transcript.jsonl", sample_agy_records())
        wrong_id = self.run_extractor(
            "--runtime", "agy",
            "--session-id", "other-session",
            "--transcript", str(transcript),
            "--json",
        )
        self.assertNotEqual(wrong_id.returncode, 0)
        self.assertEqual(wrong_id.stdout, "")

        non_agy = write_jsonl(
            self.root / "non-agy" / "transcript.jsonl",
            [
                {"type": "user", "timestamp": "2026-12-16T10:00:00Z", "message": {"content": "hi"}},
                {"type": "assistant", "timestamp": "2026-12-16T10:01:00Z", "message": {"content": "ok"}},
            ],
        )
        wrong_fmt = self.run_extractor(
            "--runtime", "agy",
            "--session-id", "non-agy",
            "--transcript", str(non_agy),
            "--json",
        )
        self.assertNotEqual(wrong_fmt.returncode, 0)
        self.assertEqual(wrong_fmt.stdout, "")

        for bad_ts in (None, "bad-stamp", "2026-12-16T10:00:00"):
            with self.subTest(bad_ts=bad_ts):
                rows = sample_agy_records()
                rows[1]["created_at"] = bad_ts
                bad_path = write_jsonl(self.root / f"ts-{bad_ts}" / "transcript.jsonl", rows)
                res = self.run_extractor(
                    "--runtime", "agy",
                    "--session-id", f"ts-{bad_ts}",
                    "--transcript", str(bad_path),
                    "--json",
                )
                self.assertNotEqual(res.returncode, 0)
                self.assertEqual(res.stdout, "")
                self.assertIn("Conversational timestamp", res.stderr)


class AgyCloseFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.log_path = self.root / "measurements.jsonl"
        self.state_dir = self.root / "state"
        self.env = {
            **os.environ,
            "HOME": str(self.root),
            "GHOST_HOURS_LOG": str(self.log_path),
            "CLOSING_TIME_STATE": str(self.state_dir),
        }
        self.env.pop("CLOSING_TIME_UPSTREAM_DIR", None)
        self.transcript = write_jsonl(
            self.root / SID / ".system_generated" / "logs" / "transcript.jsonl",
            sample_agy_records(),
        )
        self.sheet = self.root / "facts.md"
        self.sheet.write_text(f"Session {SID}\nAGENT-ESTIMATED PER OPERATOR DELEGATION\n", encoding="utf-8")
        self.appraisal = self.root / "appraisal.json"
        self.appraisal.write_text(
            json.dumps(
                {
                    "type": "speed",
                    "gh_mins": 30,
                    "fwc": 7,
                    "desc": "Unified closing-time skill",
                    "note": "Ship the unified closing-time skill",
                }
            ),
            encoding="utf-8",
        )

    def call_close(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(CLI_CLOSE), *map(str, args)],
            env=self.env,
            capture_output=True,
            text=True,
        )

    def test_agy_prepare_log_seal_and_retry(self) -> None:
        prep = self.call_close(
            "prepare",
            "--runtime", "agy",
            "--seat", "antigravity",
            "--session-id", SID,
            "--transcript", str(self.transcript),
            "--blind-score", "4",
        )
        self.assertEqual(prep.returncode, 0, prep.stderr)
        binding_path = Path(prep.stdout.strip())
        self.assertTrue(binding_path.is_file())
        self.assertNotIn("blind_fwc", prep.stdout)

        logged = self.call_close(
            "log",
            "--binding", str(binding_path),
            "--appraisal", str(self.appraisal),
            "--fact-sheet", str(self.sheet),
        )
        self.assertEqual(logged.returncode, 0, logged.stderr)
        self.assertNotIn("fwc_eom", logged.stdout)

        sealed = self.call_close("seal", "--binding", str(binding_path))
        self.assertEqual(sealed.returncode, 0, sealed.stderr)

        rows = [json.loads(line) for line in self.log_path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["source"], "agy-cli")
        self.assertEqual(row["seat"], "antigravity")
        self.assertEqual(row["entry_class"], "human")
        self.assertEqual(row["fwc_source"], "agent-blind")
        self.assertEqual(row["fwc_eom"], 4)
        self.assertEqual(row["fwc"], 7)
        self.assertEqual(row["human_mins"], 6)
        self.assertIn("operator-override-fill", row["tags"])

        # Retrying prepare with a new blind score keeps the original blind score intact.
        retry_prep = self.call_close(
            "prepare",
            "--runtime", "agy",
            "--seat", "antigravity",
            "--session-id", SID,
            "--transcript", str(self.transcript),
            "--blind-score", "9",
        )
        self.assertEqual(retry_prep.returncode, 0, retry_prep.stderr)
        self.assertEqual(json.loads(binding_path.read_text(encoding="utf-8"))["blind_fwc"], 4)
        self.assertEqual(self.call_close("log", "--binding", str(binding_path), "--appraisal", str(self.appraisal), "--fact-sheet", str(self.sheet)).returncode, 0)
        self.assertEqual(self.call_close("seal", "--binding", str(binding_path)).returncode, 0)

        marker = self.state_dir / "closing-time" / f"{SID}.json"
        self.assertTrue(marker.is_file())
        events = [
            json.loads(line)
            for line in (self.root / ".closing-time" / "events.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        self.assertEqual(len(events), 1)


class ClosingTimePublicSkillContractTests(unittest.TestCase):
    def test_closing_time_skill_has_local_steps_hook_and_no_private_content(self) -> None:
        text = CLOSING_SKILL.read_text(encoding="utf-8")
        for host in ("claude", "grok", "agy", "codex"):
            self.assertIn(f"`{host}`", text)
        self.assertIn("~/.ghost-hours/local-steps.md", text)
        log_pos = text.index("## Phase 3: Measure (Ghost Hours)")
        hook_pos = text.index("## Phase 4: Local Post-Log Steps Hook")
        seal_pos = text.index("## Phase 5: Seal")
        self.assertTrue(log_pos < hook_pos < seal_pos)

        # Public skill keeps install-specific steps externalized and carries no hardcoded user paths.
        self.assertNotIn("/Users/", text)
        self.assertNotIn("/home/", text)
        self.assertNotIn("tax credit", text.lower())


if __name__ == "__main__":
    unittest.main()
