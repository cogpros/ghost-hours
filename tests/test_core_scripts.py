"""Unit and integration tests for rewritten core Ghost Hours scripts."""

from __future__ import annotations

import contextlib
from datetime import date, timedelta
import importlib.util
import io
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
WRITER_PATH = SCRIPTS / "ghost_hours_writer.py"
ADVANCE_SH = SCRIPTS / "advance.sh"
LOG_SH = SCRIPTS / "log-ghost-hours.sh"
STATS_SH = SCRIPTS / "ghost-hours-stats.sh"
SHARE_SH = SCRIPTS / "ghost-hours-share.sh"
REFRESH_PY = SCRIPTS / "refresh-dataset.py"


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


writer = load_module("ghost_hours_writer_core_test", WRITER_PATH)
refresh_mod = load_module("refresh_dataset_core_test", REFRESH_PY)


class WriterUnitTests(unittest.TestCase):
    def test_build_session_entry_contract_and_entry_class(self) -> None:
        agy_row = writer.build_session_entry(
            type_="speed",
            human_mins=15,
            gh_mins=90,
            desc="Rewrote core writer",
            source="agy-cli",
            fwc=6,
            fwc_eom=5,
        )
        self.assertEqual(agy_row["entry_class"], "human")
        self.assertEqual(agy_row["fwc_source"], "operator")
        self.assertEqual(agy_row["fwc_eom"], 5)

        cron_row = writer.build_session_entry(
            type_="speed",
            human_mins=1,
            gh_mins=10,
            desc="Scheduled check",
            source="cron",
        )
        self.assertEqual(cron_row["entry_class"], "scheduler")

        unknown_row = writer.build_session_entry(
            type_="speed",
            human_mins=1,
            gh_mins=10,
            desc="Derived record",
            source="external-importer",
        )
        self.assertEqual(unknown_row["entry_class"], "artifact")

        # Ratio strictly above 25x forces gh_confidence="review".
        high_ratio = writer.build_session_entry(
            type_="unlock",
            subtype="bypass",
            human_mins=10,
            gh_mins=300,
            desc="High ratio work",
            gh_confidence="high",
        )
        self.assertEqual(high_ratio["gh_confidence"], "review")

        with self.assertRaises(writer.ValidationError):
            writer.build_session_entry("unlock", 10, 60, "Missing subtype")
        with self.assertRaises(writer.ValidationError):
            writer.build_session_entry("speed", 10, 60, "Bad subtype", subtype="bypass")
        with self.assertRaises(writer.ValidationError):
            writer.build_session_entry("speed", 10, 60, "x" * 281)
        with self.assertRaises(writer.ValidationError):
            writer.build_session_entry("speed", 10, 60, "Bad FW-C", fwc=11)

    def test_recovery_tag_and_backlog_weight(self) -> None:
        self.assertIsNone(writer.sanitize_recovery_tag(""))
        self.assertIsNone(writer.sanitize_recovery_tag("!!!"))
        self.assertEqual(writer.sanitize_recovery_tag("My Incident!"), "my-incident-recovery")
        self.assertLessEqual(len(writer.sanitize_recovery_tag("a" * 80)), 50)

        self.assertEqual(writer.calculate_backlog_weight(0), 0)
        self.assertEqual(writer.calculate_backlog_weight(-3), 0)
        self.assertEqual(writer.calculate_backlog_weight(12), 1.0)
        self.assertEqual(writer.calculate_backlog_weight(1.5), 0.3536)

    def test_retrospection_and_amendment_validation(self) -> None:
        retro = writer.build_retrospection_entry(
            session_id="sid-1",
            fwr=8,
            fwr_source="field-report",
            fwr_note="Still holding up.",
        )
        self.assertEqual(retro["type"], "retrospection")
        self.assertEqual(retro["fwr"], 8)

        with self.assertRaises(writer.ValidationError):
            writer.build_retrospection_entry("sid-1", 0)

        target = writer.build_session_entry(
            type_="unlock",
            subtype="bypass",
            human_mins=20,
            gh_mins=120,
            desc="Initial unlock",
            fwc=7,
        )
        # Changing unlock to speed clears subtype automatically during validation.
        writer.validate_amendment_changes(target, {"type": "speed", "gh_mins": 90})

        for bad_changes in (
            {},
            {"unknown_field": 1},
            {"fwc": 99},
            {"type": "bogus"},
            {"type": "speed", "subtype": "bypass"},
            {"human_mins": -5},
        ):
            with self.subTest(bad_changes=bad_changes):
                with self.assertRaises(writer.ValidationError):
                    writer.validate_amendment_changes(target, bad_changes)

    def test_load_config_persistence_and_partial_config_backfill(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg_path = Path(tmp_dir) / ".ghost-hours" / "config.json"

            # Default persist=False does not create config.json on disk.
            ephemeral = writer.load_config(cfg_path, persist=False)
            self.assertFalse(cfg_path.exists())
            self.assertTrue(ephemeral["participant_id"])

            # persist=True saves once and subsequent loads return the same UUID.
            persisted = writer.load_config(cfg_path, persist=True)
            self.assertTrue(cfg_path.exists())
            self.assertEqual(cfg_path.stat().st_mode & 0o777, 0o600)
            second = writer.load_config(cfg_path, persist=True)
            self.assertEqual(persisted["participant_id"], second["participant_id"])

            # Existing config missing participant_id gets backfilled when persist=True.
            cfg_path.write_text(json.dumps({"log_path": str(Path(tmp_dir) / "log.jsonl")}), encoding="utf-8")
            backfilled = writer.load_config(cfg_path, persist=True)
            self.assertTrue(backfilled.get("participant_id"))
            on_disk = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertEqual(on_disk["participant_id"], backfilled["participant_id"])


class AdvanceStateMachineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state_file = self.root / "state" / "current.json"
        self.log_path = self.root / "log.jsonl"
        self.env = {
            **os.environ,
            "HOME": str(self.root / "home"),
            "GHOST_HOURS_STATE_FILE": str(self.state_file),
            "GHOST_HOURS_LOG": str(self.log_path),
        }

    def advance(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(ADVANCE_SH), *args],
            env=self.env,
            capture_output=True,
            text=True,
        )

    def blind(self, score: int) -> tuple[str, str]:
        path = self.root / "silent-score"
        path.write_text(f"{score}\n", encoding="utf-8")
        return ("--blind-score-file", str(path))

    def test_fwc_five_or_higher_asks_note_before_type(self) -> None:
        self.assertEqual(self.advance("--start").returncode, 0)
        r = self.advance(*self.blind(6))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("STEP:fwc", r.stdout)

        r = self.advance("--answer", "7")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("STEP:note", r.stdout)
        self.assertIn("Want to say anything about why?", r.stdout)

        r = self.advance("--answer", "Cleared a three-month block")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("STEP:type", r.stdout)

        state = json.loads(self.state_file.read_text(encoding="utf-8"))
        self.assertEqual(state["note"], "Cleared a three-month block")

        # FW-C < 5 skips note and moves straight to type.
        self.assertEqual(self.advance("--reset").returncode, 0)
        self.assertEqual(self.advance("--start").returncode, 0)
        self.assertEqual(self.advance(*self.blind(3)).returncode, 0)
        r = self.advance("--answer", "4")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("STEP:type", r.stdout)

    def test_high_ratio_sanity_omits_bogus_review_tag_and_sets_field_on_log(self) -> None:
        for args in (
            ("--start",),
            self.blind(5),
            ("--answer", "4"),
            ("--answer", "yes"),
        ):
            res = self.advance(*args)
            self.assertEqual(res.returncode, 0, res.stderr)

        res = self.advance("--answer", "gh=600,human=10")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("STEP:gh_sanity", res.stdout)

        res = self.advance("--answer", "yes")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("STEP:gh_confidence", res.stdout)

        res = self.advance("--answer", "high")
        self.assertEqual(res.returncode, 0, res.stderr)
        res = self.advance("--answer", "1.5")
        self.assertEqual(res.returncode, 0, res.stderr)
        res = self.advance("--answer", "High leverage refactor")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("STEP:log", res.stdout)
        self.assertNotIn("fwc_eom", res.stdout)

        state = json.loads(self.state_file.read_text(encoding="utf-8"))
        self.assertNotIn("gh_confidence:review", state["tags"])
        self.assertEqual(state["backlog"], 1.5)

        logged = subprocess.run(
            ["bash", str(LOG_SH), "--from-state", str(self.state_file)],
            env=self.env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(logged.returncode, 0, logged.stderr)
        row = json.loads(self.log_path.read_text(encoding="utf-8").splitlines()[0])
        self.assertEqual(row["gh_confidence"], "review")
        self.assertEqual(row["backlog_months"], 1.5)
        self.assertNotIn("gh_confidence:review", row.get("tags", []))

    def test_zero_human_minutes_and_overlong_desc_rejected(self) -> None:
        for args in (("--start",), self.blind(4), ("--answer", "3"), ("--answer", "yes")):
            self.assertEqual(self.advance(*args).returncode, 0)

        zero_res = self.advance("--answer", "gh=60,human=0")
        self.assertNotEqual(zero_res.returncode, 0)
        self.assertIn("positive integer", zero_res.stdout + zero_res.stderr)

        # Advance cleanly to desc and verify >280 chars is rejected without silent truncation.
        for args in (
            ("--answer", "gh=60,human=10"),
            ("--answer", "medium"),
            ("--answer", "0"),
        ):
            self.assertEqual(self.advance(*args).returncode, 0)

        long_desc = self.advance("--answer", "a" * 281)
        self.assertNotEqual(long_desc.returncode, 0)
        self.assertIn("280", long_desc.stdout + long_desc.stderr)

    def test_nope_and_nah_accepted_in_type_and_subtype_restore(self) -> None:
        cfg_dir = self.root / "home" / ".ghost-hours"
        cfg_dir.mkdir(parents=True)
        (cfg_dir / "config.json").write_text(
            json.dumps({"event_label": "the incident", "recovery_tag": "incident-recovery"}),
            encoding="utf-8",
        )
        for neg in ("nope", "nah"):
            with self.subTest(neg=neg):
                self.assertEqual(self.advance("--reset").returncode, 0)
                for args in (("--start",), self.blind(4), ("--answer", "3")):
                    self.assertEqual(self.advance(*args).returncode, 0)
                r_type = self.advance("--answer", neg)
                self.assertEqual(r_type.returncode, 0, r_type.stderr)
                self.assertIn("STEP:subtype_restore", r_type.stdout)
                r_restore = self.advance("--answer", neg)
                self.assertEqual(r_restore.returncode, 0, r_restore.stderr)
                self.assertIn("STEP:subtype_bypass", r_restore.stdout)

        # Substring false positives containing "no" (such as "another") are still rejected.
        self.assertEqual(self.advance("--reset").returncode, 0)
        for args in (("--start",), self.blind(4), ("--answer", "3")):
            self.assertEqual(self.advance(*args).returncode, 0)
        bad = self.advance("--answer", "another day")
        self.assertNotEqual(bad.returncode, 0)


class LogAndStatsScriptTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.log_path = self.root / "log.jsonl"
        self.env = {
            **os.environ,
            "HOME": str(self.home),
            "GHOST_HOURS_LOG": str(self.log_path),
        }

    def run_sh(self, script: Path, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(script), *args],
            env=self.env,
            input=stdin,
            capture_output=True,
            text=True,
        )

    def test_amend_rejects_invalid_changes_and_redacts_fwc_eom(self) -> None:
        created = self.run_sh(
            LOG_SH,
            "--type", "speed",
            "--hugr", "20",
            "--gh", "100",
            "--fwc", "5",
            "--desc", "Initial work",
        )
        self.assertEqual(created.returncode, 0, created.stderr)
        initial_bytes = self.log_path.read_bytes()
        sid = json.loads(self.log_path.read_text(encoding="utf-8").splitlines()[0])["session_id"]

        for bad_args in (
            ("--amend", sid[:8], "--fwc", "99"),
            ("--amend", sid[:8], "--type", "invalid-type"),
            ("--amend", sid[:8], "--subtype", "bypass"),
            ("--amend", sid[:8], "--hugr", "-10"),
        ):
            with self.subTest(bad_args=bad_args):
                bad = self.run_sh(LOG_SH, *bad_args)
                self.assertNotEqual(bad.returncode, 0)
                self.assertEqual(self.log_path.read_bytes(), initial_bytes)

        score_file = self.root / "silent-score"
        score_file.write_text("6\n", encoding="utf-8")
        amended = self.run_sh(
            LOG_SH,
            "--amend", sid[:8],
            "--gh", "240",
            "--blind-score-file", str(score_file),
            "--fwc-source", "operator",
        )
        self.assertEqual(amended.returncode, 0, amended.stderr)
        self.assertIn("[redacted]", amended.stdout)
        self.assertNotIn("fwc_eom     : 6", amended.stdout)

        resolved = writer.apply_amendments(writer.read_log(self.log_path))
        self.assertEqual(len(resolved), 1)
        self.assertEqual(resolved[0]["gh_mins"], 240)
        self.assertEqual(resolved[0]["fwc_eom"], 6)

    def test_methodology_note_skips_session_counter(self) -> None:
        note = self.run_sh(
            LOG_SH,
            "--type", "methodology-note",
            "--hugr", "0",
            "--gh", "0",
            "--desc", "Calibration checkpoint",
        )
        self.assertEqual(note.returncode, 0, note.stderr)
        cfg_path = self.home / ".ghost-hours" / "config.json"
        self.assertFalse(cfg_path.exists())

        speed = self.run_sh(
            LOG_SH,
            "--type", "speed",
            "--hugr", "15",
            "--gh", "60",
            "--desc", "Actual session",
        )
        self.assertEqual(speed.returncode, 0, speed.stderr)
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        self.assertEqual(cfg["sessions_logged"], 1)

    def test_stats_filters_by_local_date_applies_amendments_and_prints_unlock_cr(self) -> None:
        today = date.today()
        recent_day = today.isoformat()
        old_day = (today - timedelta(days=45)).isoformat()
        rows = [
            {
                "session_id": "sid-old",
                "schema_version": "1.0",
                "ts": f"{old_day}T18:00:00Z",
                "date": old_day,
                "type": "speed",
                "entry_class": "human",
                "human_mins": 30,
                "gh_mins": 120,
                "desc": "Old speed session",
                "fwc": 4,
                "fwc_source": "operator",
                "source": "claude-cli",
            },
            {
                "session_id": "sid-recent",
                "schema_version": "1.0",
                # UTC date is tomorrow relative to `date`, verifying local `date` drives filtering.
                "ts": f"{(today + timedelta(days=1)).isoformat()}T02:00:00Z",
                "date": recent_day,
                "type": "unlock",
                "subtype": "bypass",
                "entry_class": "human",
                "human_mins": 60,
                "gh_mins": 300,
                "desc": "Recent unlock session",
                "fwc": 8,
                "fwc_source": "operator",
                "source": "agy-cli",
            },
            {
                "ts": f"{recent_day}T12:00:00Z",
                "type": "amendment",
                "session_id": "sid-recent",
                "changes": {"gh_mins": 600},
                "source": "agy-cli",
                "schema_version": "1.0",
            },
        ]
        self.log_path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

        all_res = self.run_sh(STATS_SH)
        self.assertEqual(all_res.returncode, 0, all_res.stderr)
        self.assertIn("Sessions:   2", all_res.stdout)
        self.assertIn("CR: 10.0x", all_res.stdout)
        self.assertIn("agy-cli: 1", all_res.stdout)

        since_res = self.run_sh(STATS_SH, "--since", recent_day)
        self.assertEqual(since_res.returncode, 0, since_res.stderr)
        self.assertIn("Sessions:   1", since_res.stdout)
        self.assertIn("Unlock:   1", since_res.stdout)
        self.assertIn("Speed:    0", since_res.stdout)

        bad_since = self.run_sh(STATS_SH, "--since", "not-a-date")
        self.assertNotEqual(bad_since.returncode, 0)


class ShareAndRefreshScriptTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.log_path = self.root / "log.jsonl"
        self.env = {
            **os.environ,
            "HOME": str(self.home),
            "GHOST_HOURS_LOG": str(self.log_path),
        }

    def write_synth_log(self) -> None:
        rows = [
            {
                "session_id": "11111111-1111-4111-8111-111111111111",
                "schema_version": "1.0",
                "ts": "2026-12-10T18:00:00Z",
                "date": "2026-12-10",
                "type": "speed",
                "entry_class": "human",
                "human_mins": 30,
                "gh_mins": 150,
                "gh_confidence": "high",
                "desc": "Private speed summary",
                "tags": ["condition:example"],
                "fwc": 5,
                "fwc_source": "operator",
                "fwc_eom": 4,
                "source": "claude-cli",
            },
            {
                "session_id": "22222222-2222-4222-8222-222222222222",
                "schema_version": "1.0",
                "ts": "2026-12-12T18:00:00Z",
                "date": "2026-12-12",
                "type": "unlock",
                "subtype": "bypass",
                "entry_class": "human",
                "human_mins": 60,
                "gh_mins": 600,
                "gh_confidence": "medium",
                "backlog_months": 12.0,
                "backlog_weight": 1.0,
                "desc": "Private unlock summary",
                "note": "Private verbatim note",
                "project": "secret-project",
                "tags": ["other:private"],
                "fwc": 8,
                "fwc_source": "operator",
                "fwc_eom": 7,
                "source": "agy-cli",
            },
            {
                "type": "retrospection",
                "schema_version": "1.0",
                "ts": "2026-12-14T18:00:00Z",
                "session_id": "22222222-2222-4222-8222-222222222222",
                "fwr": 9,
                "fwr_source": "manual",
                "fwr_note": "Private retro note",
                "source": "claude-cli",
            },
        ]
        self.log_path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

    def test_share_persists_participant_id_and_respects_no_save_config(self) -> None:
        self.write_synth_log()
        cfg_path = self.home / ".ghost-hours" / "config.json"

        # --no-save-config with --output leaves both config.json and share/ untouched.
        staged = self.root / "staged.json"
        res0 = subprocess.run(
            ["bash", str(SHARE_SH), "--yes", "--no-save-config", "--output", str(staged)],
            env=self.env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(res0.returncode, 0, res0.stderr)
        self.assertFalse(cfg_path.exists())
        self.assertFalse((self.log_path.parent / "share").exists())
        self.assertTrue(staged.is_file())

        # Default share persists newly generated participant_id across repeat exports.
        out1 = self.root / "exp1.json"
        out2 = self.root / "exp2.json"
        r1 = subprocess.run(
            ["bash", str(SHARE_SH), "--yes", "--output", str(out1)],
            env=self.env,
            capture_output=True,
            text=True,
        )
        r2 = subprocess.run(
            ["bash", str(SHARE_SH), "--yes", "--output", str(out2)],
            env=self.env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertTrue(cfg_path.is_file())
        p1 = json.loads(out1.read_text(encoding="utf-8"))
        p2 = json.loads(out2.read_text(encoding="utf-8"))
        self.assertEqual(p1["participant_id"], p2["participant_id"])
        self.assertEqual(p1["session_count"], 2)
        self.assertEqual(p1["retrospection_count"], 1)
        self.assertEqual(p1["x_suppressed_tags"], 2)
        self.assertEqual(p1["x_suppressed_projects"], 1)
        self.assertEqual(p1["entries"][1]["fwr"], 9)

    def test_share_interactive_print_payload_and_cancel(self) -> None:
        self.write_synth_log()
        out_path = self.root / "interactive.json"

        cancel = subprocess.run(
            ["bash", str(SHARE_SH), "--output", str(out_path)],
            env=self.env,
            input="n\n",
            capture_output=True,
            text=True,
        )
        self.assertEqual(cancel.returncode, 0, cancel.stderr)
        self.assertIn("Sample de-identified entry:", cancel.stdout)
        self.assertIn("Cancelled.", cancel.stdout)
        self.assertFalse(out_path.exists())

        printed = subprocess.run(
            ["bash", str(SHARE_SH), "--output", str(out_path)],
            env=self.env,
            input="p\ny\n",
            capture_output=True,
            text=True,
        )
        self.assertEqual(printed.returncode, 0, printed.stderr)
        self.assertIn('"dataset": "The Ghost Hours Open Dataset 2026"', printed.stdout)
        self.assertIn('"backlog_weight": 1.0', printed.stdout)
        self.assertTrue(out_path.is_file())

    def test_refresh_dataset_stages_cleanly_without_writing_share_dir(self) -> None:
        self.write_synth_log()
        cfg_path = self.home / ".ghost-hours" / "config.json"

        # Against the shipped dataset in dataset/ (1,077 entries), a 2-session log
        # must fail the shrinking check and leave <log-dir>/share/ absent.
        shrink_fail = subprocess.run(
            [sys.executable, str(REFRESH_PY), "--dry-run"],
            env=self.env,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(shrink_fail.returncode, 0)
        self.assertIn("entry count went backwards", shrink_fail.stderr)
        self.assertFalse((self.log_path.parent / "share").exists())
        self.assertFalse(cfg_path.exists())

        # Sandboxed repo verifies clean --dry-run (zero writes) and full write mode.
        sandbox = self.root / "sandbox-repo"
        (sandbox / "scripts").mkdir(parents=True)
        (sandbox / "dataset").mkdir()
        for name in ("refresh-dataset.py", "ghost-hours-share.sh", "ghost_hours_writer.py"):
            shutil.copy2(SCRIPTS / name, sandbox / "scripts" / name)
        readme = sandbox / "README.md"
        readme_before = (
            "# Demo\n\n"
            f"{refresh_mod.STATS_START}\nold stats\n{refresh_mod.STATS_END}\n\n"
            f"{refresh_mod.DATASET_START}\nold line\n{refresh_mod.DATASET_END}\n"
        )
        readme.write_text(readme_before, encoding="utf-8")

        dry = subprocess.run(
            [sys.executable, str(sandbox / "scripts" / "refresh-dataset.py"), "--dry-run"],
            env=self.env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertIn("DRY RUN: validated, nothing written.", dry.stdout)
        self.assertEqual(readme.read_text(encoding="utf-8"), readme_before)
        self.assertEqual(list((sandbox / "dataset").iterdir()), [])
        self.assertFalse((self.log_path.parent / "share").exists())

        live = subprocess.run(
            [sys.executable, str(sandbox / "scripts" / "refresh-dataset.py")],
            env=self.env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(live.returncode, 0, live.stderr)
        self.assertFalse((self.log_path.parent / "share").exists())
        shipped = list((sandbox / "dataset").glob("ghost-hours-export-*.json"))
        self.assertEqual(len(shipped), 1)
        shipped_data = json.loads(shipped[0].read_text(encoding="utf-8"))
        self.assertEqual(shipped_data["participant_id"], "ANON-001")
        self.assertTrue(all(e["participant_id"] == "ANON-001" for e in shipped_data["entries"]))
        self.assertIn("ANON-001", readme.read_text(encoding="utf-8"))

    def test_refresh_validate_rejects_forbidden_field(self) -> None:
        bad_export = {
            "dataset": "The Ghost Hours Open Dataset 2026",
            "schema_version": "1.0",
            "participant_id": "ANON-001",
            "export_date": "2026-12-16",
            "session_count": 1,
            "entries": [{"date": "2026-12-16", "type": "speed", "desc": "leaked"}],
        }
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as ctx:
            refresh_mod.validate(bad_export)
        self.assertEqual(ctx.exception.code, 1)
        self.assertIn("leaks forbidden field", err.getvalue())


if __name__ == "__main__":
    unittest.main()
