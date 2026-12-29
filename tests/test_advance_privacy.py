"""Regression tests for advance.sh silent fwc_eom / x-private redaction and log handoff.

Intent: Stop Ghost Hours from exposing the silent fwc_eom score (or any
x-private* state field) before retro step 5, while keeping the log step able
to write the full entry including fwc_eom.
"""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ADVANCE_SCRIPT = ROOT / "scripts" / "advance.sh"
LOG_SCRIPT = ROOT / "scripts" / "log-ghost-hours.sh"


class AdvancePrivacyTests(unittest.TestCase):
    def _run(self, script: Path, args: list[str], env: dict[str, str]) -> str:
        proc = subprocess.run(
            ["bash", str(script), *args],
            cwd=ROOT,
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
        return proc.stdout

    def _give_blind_score(self, score: int, temp: Path, env: dict[str, str]) -> str:
        path = temp / "silent-score"
        path.write_text(f"{score}\n", encoding="utf-8")
        return self._run(ADVANCE_SCRIPT, ["--blind-score-file", str(path)], env)

    def _make_env(self, temp: Path) -> tuple[dict[str, str], Path, Path]:
        home = temp / "home"
        ghost_dir = home / ".ghost-hours"
        ghost_dir.mkdir(parents=True)
        log_path = ghost_dir / "log.jsonl"
        config_path = ghost_dir / "config.json"
        config_path.write_text(
            json.dumps(
                {
                    "participant_id": "test-participant",
                    "sessions_logged": 0,
                    "event_label": None,
                    "event_label_asked": False,
                    "log_path": str(log_path),
                }
            ),
            encoding="utf-8",
        )
        env = os.environ.copy()
        env["HOME"] = str(home)
        env["GHOST_HOURS_LOG"] = str(log_path)
        env.pop("GHOST_HOURS_STATE_FILE", None)
        state_file = home / ".claude" / "state" / "ghost-hours" / "current.json"
        return env, log_path, state_file

    def test_full_entry_never_emits_fwc_eom_or_x_private_and_logs_fwc_eom(self):
        with tempfile.TemporaryDirectory() as tmp:
            env, log_path, state_file = self._make_env(Path(tmp))

            # Drive advance.sh through a complete unlock entry with distinct scores:
            # silent fwc_eom=9, user fwc=6. Neither "9" nor "fwc_eom" nor any
            # x-private field may appear in relayed outputs or desc stdout.
            outputs: list[tuple[str, str]] = []
            outputs.append(("reset", self._run(ADVANCE_SCRIPT, ["--reset"], env)))
            outputs.append(("start", self._run(ADVANCE_SCRIPT, ["--start"], env)))

            # Inject top-level and nested x-private fields into state to verify redaction.
            state = json.loads(state_file.read_text(encoding="utf-8"))
            state["x-private"] = "secret-marker-alpha"
            state["x-private-note"] = {"nested": "secret-marker-beta"}
            state_file.write_text(json.dumps(state, indent=2), encoding="utf-8")

            outputs.append(("summary", self._give_blind_score(9, Path(tmp), env)))
            steps = [
                ("fwc", "6"),
                ("note", "Solid step forward"),
                ("type", "no"),
                ("gh_estimate", "gh=240,human=30"),
                ("gh_confidence", "high"),
                ("backlog", "2"),
                ("desc", "Fixed auth bug in login flow"),
            ]
            for name, answer in steps:
                outputs.append((name, self._run(ADVANCE_SCRIPT, ["--answer", answer], env)))

            desc_out = dict(outputs)["desc"]
            self.assertIn("STEP:log", desc_out)
            self.assertIn("OUTPUT:READY_TO_LOG", desc_out)

            # Parse the public JSON emitted by desc and verify redaction.
            json_start = desc_out.index("{")
            public_state = json.loads(desc_out[json_start:])
            self.assertNotIn("fwc_eom", public_state)
            self.assertFalse(any(k.startswith("x-private") for k in public_state))
            self.assertEqual(public_state["fwc"], 6)
            self.assertEqual(public_state["type"], "unlock")
            self.assertEqual(public_state["subtype"], "augmentation")
            self.assertEqual(public_state["desc"], "Fixed auth bug in login flow")

            # Verify no step output after --start leaks fwc_eom, the blind score 9,
            # or any x-private value.
            for name, out in outputs:
                self.assertNotIn("secret-marker-alpha", out, f"x-private leaked at {name}")
                self.assertNotIn("secret-marker-beta", out, f"x-private nested leaked at {name}")
                self.assertNotIn("x-private", out, f"x-private key leaked at {name}")
                if name != "start":
                    self.assertNotIn("fwc_eom", out, f"fwc_eom key leaked at {name}")
                    self.assertNotIn("9", out, f"silent fwc_eom score leaked at {name}")

            # Verify state file on disk still retains fwc_eom for the log step.
            disk_state = json.loads(state_file.read_text(encoding="utf-8"))
            self.assertEqual(disk_state["fwc_eom"], 9)

            # Run log-ghost-hours.sh --from-state and verify the logged entry has fwc_eom=9
            # while the printed summary does not expose fwc_eom.
            log_out = self._run(
                LOG_SCRIPT,
                ["--from-state", "--source", "claude-cli", "--project", "demo", "--tags", "program-a"],
                env,
            )
            self.assertNotIn("fwc_eom", log_out)
            self.assertNotIn("9/10", log_out)
            self.assertIn("FW-C       : 6/10", log_out)

            done_out = self._run(ADVANCE_SCRIPT, ["--answer", "logged"], env)
            self.assertIn("STEP:done", done_out)
            self.assertNotIn("fwc_eom", done_out)
            self.assertNotIn("9", done_out)

            entries = [
                json.loads(line)
                for line in log_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertEqual(len(entries), 1)
            entry = entries[0]
            self.assertEqual(entry["fwc_eom"], 9)
            self.assertEqual(entry["fwc"], 6)
            self.assertEqual(entry["type"], "unlock")
            self.assertEqual(entry["subtype"], "augmentation")
            self.assertEqual(entry["human_mins"], 30)
            self.assertEqual(entry["gh_mins"], 240)
            self.assertEqual(entry["gh_confidence"], "high")
            self.assertEqual(entry["backlog_months"], 2.0)
            self.assertEqual(entry["note"], "Solid step forward")
            self.assertEqual(entry["desc"], "Fixed auth bug in login flow")
            self.assertEqual(entry["project"], "demo")
            self.assertEqual(entry["tags"], ["program-a"])

    def test_speed_entry_from_state_omits_null_subtype_and_note(self):
        with tempfile.TemporaryDirectory() as tmp:
            env, log_path, _ = self._make_env(Path(tmp))

            self._run(ADVANCE_SCRIPT, ["--reset"], env)
            self._run(ADVANCE_SCRIPT, ["--start"], env)
            self._give_blind_score(8, Path(tmp), env)
            self._run(ADVANCE_SCRIPT, ["--answer", "3"], env)
            self._run(ADVANCE_SCRIPT, ["--answer", "yes"], env)
            self._run(ADVANCE_SCRIPT, ["--answer", "gh=60,human=20"], env)
            self._run(ADVANCE_SCRIPT, ["--answer", "medium"], env)
            self._run(ADVANCE_SCRIPT, ["--answer", "0"], env)
            desc_out = self._run(ADVANCE_SCRIPT, ["--answer", "Cleaned up build flags"], env)

            self.assertNotIn("fwc_eom", desc_out)
            self.assertNotIn("8", desc_out)

            self._run(LOG_SCRIPT, ["--from-state", "--source", "claude-cli"], env)

            entries = [
                json.loads(line)
                for line in log_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertEqual(len(entries), 1)
            entry = entries[0]
            self.assertEqual(entry["type"], "speed")
            self.assertNotIn("subtype", entry)
            self.assertNotIn("note", entry)
            self.assertEqual(entry["fwc"], 3)
            self.assertEqual(entry["fwc_eom"], 8)


if __name__ == "__main__":
    unittest.main()
