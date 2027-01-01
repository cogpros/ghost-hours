"""What a refreshed public dataset may hold, and what its counts and figures mean.

Intent and source, one per test:
- a score an agent gave, blind or as the completion score, is exported only after a
  look-back, and stays out of the sample (owner's ruling, 2026-12-31);
- Regime R6 sessions stay out until the export can label their clock (owner's ruling,
  2026-12-31);
- the rest are the counting, date, schema, warning and write-order bugs an audit of the
  exporter found in December 2026.

Speed rows carry minutes, scores and dates of real sessions in the published 2026-12-06
export, under new ids. R6 rows are invented, because a real one committed here would
publish what the export holds back.
"""

from __future__ import annotations

import contextlib
import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from refresh_sandbox import ROOT, make_refresh_repo


SHARE = ROOT / "scripts" / "ghost-hours-share.sh"


def load_refresh(path: Path):
    spec = importlib.util.spec_from_file_location("refresh_dataset_public_export_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


refresh_mod = load_refresh(ROOT / "scripts" / "refresh-dataset.py")


def session(sid: str, day: str, human: int, gh: int, fwc: int, agent: int, **extra) -> dict:
    return {
        "session_id": sid,
        "schema_version": "1.0",
        "ts": "2026-04-30T18:00:00Z",
        "date": day,
        "type": "speed",
        "entry_class": "human",
        "human_mins": human,
        "gh_mins": gh,
        "desc": f"Session {sid}",
        "fwc": fwc,
        "fwc_source": "operator",
        "fwc_eom": agent,
        "source": "claude-cli",
        **extra,
    }


def look_back(sid: str, fwr: int, day: str = "2026-05-20") -> dict:
    return {
        "type": "retrospection",
        "schema_version": "1.0",
        "ts": f"{day}T18:00:00Z",
        "session_id": sid,
        "fwr": fwr,
        "fwr_source": "manual",
        "source": "claude-cli",
    }


def note(sid: str, day: str, **extra) -> dict:
    row = session(sid, day, 0, 0, 5, 5, type="methodology-note", **extra)
    return {k: v for k, v in row.items() if k not in ("fwc", "fwc_source")}


def r6(sid: str, **extra) -> dict:
    return session(
        sid, "2026-12-27", 3, 1070, 6, 7,
        source="infinitary", tags=["regime:R6", "stratum:certainty", "gh-band:1-5d"], **extra,
    )


MARCH_23 = session("march-23", "2026-03-23", 15, 129, 5, 4)
MARCH_25 = session("march-25", "2026-03-25", 30, 240, 5, 5)
APRIL_14 = session("april-14", "2026-04-14", 35, 130, 1, 5)


class PublicExportTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.log = self.root / "log.jsonl"
        self.out = self.root / "export.json"
        self.env = {**os.environ, "HOME": str(self.root / "home"), "GHOST_HOURS_LOG": str(self.log)}

    def write_log(self, *rows: dict) -> None:
        self.log.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

    def share(self, *rows: dict) -> subprocess.CompletedProcess:
        self.write_log(*rows)
        return subprocess.run(
            ["bash", str(SHARE), "--yes", "--no-save-config", "--output", str(self.out)],
            env=self.env, capture_output=True, text=True,
        )

    def exported(self, *rows: dict) -> tuple[dict, subprocess.CompletedProcess]:
        result = self.share(*rows)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(self.out.read_text(encoding="utf-8")), result

    def make_repo(self) -> Path:
        return make_refresh_repo(
            self.root / "repo",
            (refresh_mod.STATS_START, refresh_mod.STATS_END),
            (refresh_mod.DATASET_START, refresh_mod.DATASET_END),
        )

    def refresh(self, repo: Path) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(repo / "scripts" / "refresh-dataset.py")],
            env=self.env, capture_output=True, text=True,
        )

    def test_agent_score_ships_only_with_a_look_back_and_never_in_the_sample(self) -> None:
        export, result = self.exported(
            MARCH_23,
            MARCH_25,
            session("shared", "2026-04-03", 45, 90, 4, 5),
            session("shared", "2026-04-03", 15, 35, 1, 2),
            note("rule-change", "2026-04-20"),
            look_back("march-23", 7),
            look_back("shared", 6),
        )
        self.assertEqual(
            [(e["type"], e["date"], e.get("fwr"), e.get("fwc_eom")) for e in export["entries"]],
            [
                ("speed", "2026-03-23", 7, 4),
                ("speed", "2026-03-25", None, None),
                ("speed", "2026-04-03", None, None),
                ("speed", "2026-04-03", None, None),
                ("methodology-note", "2026-04-20", None, None),
                ("retrospection", "2026-05-20", 6, None),
            ],
        )
        sample = result.stdout.split("Sample de-identified entry:", 1)[1]
        self.assertIn('"fwr": 7', sample)
        self.assertNotIn('"fwc_eom"', sample)

    def test_an_agent_supplied_completion_score_ships_only_with_a_look_back(self) -> None:
        export, result = self.exported(
            {**MARCH_23, "fwc_source": "agent-blind"},
            {**MARCH_25, "fwc_source": "agent-blind"},
            {**APRIL_14, "fwc_source": "eom-blind"},
            session("operator", "2026-04-30", 45, 90, 4, 5),
            look_back("march-23", 7),
        )
        self.assertEqual(
            [(e["date"], e.get("fwc"), e.get("fwc_source")) for e in export["entries"]],
            [
                ("2026-03-23", 5, "agent-blind"),
                ("2026-03-25", None, None),
                ("2026-04-14", None, None),
                ("2026-04-30", 4, "operator"),
            ],
        )
        sample = result.stdout.split("Sample de-identified entry:", 1)[1]
        self.assertIn('"fwr": 7', sample)
        self.assertNotIn('"fwc', sample)

    def test_an_unusable_look_back_unlocks_no_agent_score(self) -> None:
        export, result = self.exported(MARCH_23, look_back("march-23", None), MARCH_25, look_back("march-25", 11))
        self.assertEqual(
            [(e["type"], e.get("fwr"), e.get("fwc_eom")) for e in export["entries"]],
            [("speed", None, None), ("speed", None, None)],
        )
        self.assertEqual(export["retrospection_count"], 0)
        self.assertIn("Skipping retrospection of 'march-23'", result.stderr)

    def test_r6_sessions_and_their_look_backs_stay_out(self) -> None:
        retagged = {
            "type": "amendment",
            "schema_version": "1.0",
            "ts": "2026-12-28T18:00:00Z",
            "session_id": "r6-retagged",
            "changes": {"tags": ["other:private"], "type": "methodology-note"},
            "source": "claude-cli",
        }
        export, result = self.exported(
            MARCH_23,
            r6("r6-kept-tag"),
            r6("r6-retagged"),
            session("same-day-cli", "2026-12-27", 30, 60, 3, 3),
            note("r6-starts", "2026-12-26", tags=["regime:R6"]),
            retagged,
            look_back("r6-kept-tag", 8, "2026-12-30"),
        )
        self.assertEqual(
            [(e["type"], e["date"], e["human_mins"]) for e in export["entries"]],
            [("speed", "2026-03-23", 15), ("speed", "2026-12-27", 30), ("methodology-note", "2026-12-26", 0)],
        )
        self.assertEqual((export["session_count"], export["retrospection_count"]), (2, 0))
        self.assertIn("Left out: 2 Regime R6 session(s)", result.stdout)

    def test_first_look_back_stands_and_the_count_matches_what_ships(self) -> None:
        export, result = self.exported(
            MARCH_23, look_back("march-23", 7), look_back("march-23", 3, "2026-05-21"),
            look_back("not-in-log", 6), look_back("not-in-log", 2, "2026-05-22"),
        )
        self.assertEqual([(e["type"], e["fwr"]) for e in export["entries"]], [("speed", 7), ("retrospection", 6)])
        self.assertEqual(export["retrospection_count"], 2)
        self.assertIn("Skipping a later retrospection of 'march-23'", result.stderr)

    def test_dates_ship_as_calendar_days_and_an_unreadable_one_stops_the_export(self) -> None:
        export, _ = self.exported(
            {**MARCH_23, "date": "2026-3-23"},
            {**MARCH_25, "date": " 2026-03-25T09:30:00Z "},
            {**APRIL_14, "date": ""},
            {**look_back("not-in-log", 6), "date": "2026-5-2"},
        )
        self.assertEqual(
            [e["date"] for e in export["entries"]],
            ["2026-03-23", "2026-03-25", "2026-04-30", "2026-05-02"],
        )

        self.out.unlink()
        for bad in ({**MARCH_23, "date": "23 March"}, {**look_back("not-in-log", 6), "ts": "unknown"}):
            with self.subTest(type=bad["type"]):
                stopped = self.share(MARCH_25, bad)
                self.assertEqual(stopped.returncode, 1)
                self.assertIn("has an unreadable date; nothing exported", stopped.stderr)
                self.assertFalse(self.out.exists())

    def test_refreshed_figures_count_sessions_only_and_records_add_up(self) -> None:
        repo = self.make_repo()
        self.write_log(
            MARCH_23, MARCH_25, APRIL_14,
            note("later-note", "2026-04-30"),
            look_back("march-23", 7),
            look_back("not-in-log", 6),
        )
        result = self.refresh(repo)
        self.assertEqual(result.returncode, 0, result.stderr)

        (dataset,) = (repo / "dataset").iterdir()
        self.assertEqual(json.loads(dataset.read_text(encoding="utf-8"))["session_count"], 3)
        readme = (repo / "README.md").read_text(encoding="utf-8")
        self.assertIn("5 records (3 sessions + 1 methodology notes + 1 standalone retrospections)", readme)
        # 23 March to 14 April; the note would stretch it to 39 days, the look-back to 59.
        self.assertIn("**23 calendar days**, from **2026-03-23** through\n**2026-04-14**", readme)

    def test_refresh_refuses_a_row_the_schema_forbids_and_writes_nothing(self) -> None:
        repo = self.make_repo()
        readme = (repo / "README.md").read_text(encoding="utf-8")
        self.write_log(MARCH_23, {**MARCH_25, "fwc": 99, "fwc_source": "bogus"})

        result = self.refresh(repo)
        self.assertEqual(result.returncode, 1)
        self.assertIn("export.entries[1].fwc is above 10", result.stderr)
        self.assertIn("export.entries[1].fwc_source is not one of", result.stderr)
        self.assertEqual(list((repo / "dataset").iterdir()), [])
        self.assertEqual((repo / "README.md").read_text(encoding="utf-8"), readme)

    def test_schema_check_covers_every_kind_of_rule(self) -> None:
        good, _ = self.exported(MARCH_23)
        sandboxed = load_refresh(self.make_repo() / "scripts" / "refresh-dataset.py")
        self.assertIsNone(sandboxed.validate(good))

        def broken(entry=None, **top) -> dict:
            bad = copy.deepcopy(good)
            bad.update(top)
            bad["entries"][0].update(entry or {})
            return bad

        no_date = broken()
        del no_date["entries"][0]["date"]
        for name, bad, message in (
            ("const", broken(dataset="Another dataset"), "export.dataset is not"),
            ("type", broken({"human_mins": True}), "human_mins is not of type integer"),
            ("pattern", broken({"date": "2026-03-23\n"}), "date does not match"),
            ("minimum", broken({"fwc": 0}), "fwc is below 1"),
            ("required", no_date, "entries[0] is missing date"),
            ("unknown field", broken({"weight": 4}), "entries[0] has unknown field weight"),
        ):
            err = io.StringIO()
            with self.subTest(rule=name), contextlib.redirect_stderr(err):
                with self.assertRaises(SystemExit):
                    sandboxed.validate(bad)
                self.assertIn(message, err.getvalue())

        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            sandboxed.schema_faults("abc", {"type": "string", "maxLength": 2})

    def test_refresh_passes_on_the_export_warnings_when_it_succeeds(self) -> None:
        repo = self.make_repo()
        self.write_log(MARCH_23)
        with self.log.open("a", encoding="utf-8") as handle:
            handle.write('{"session_id": "cut-off", "type": "spe\n')

        result = self.refresh(repo)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("WARNING: Malformed JSON on line 2, skipping.", result.stderr)

    def test_a_failed_write_keeps_the_dataset_the_readme_links_to(self) -> None:
        repo = self.make_repo()
        prior = repo / "dataset" / "ghost-hours-export-2026-12-06.json"
        prior.write_text('{"entries": []}', encoding="utf-8")
        self.write_log(MARCH_23)
        sandboxed = load_refresh(repo / "scripts" / "refresh-dataset.py")
        write_text = Path.write_text

        for failing in ("dataset", "repo"):
            def full_disk(path, *args, **kwargs):
                if path.parent.name == failing:
                    raise OSError("No space left on device")
                return write_text(path, *args, **kwargs)

            with self.subTest(folder=failing), \
                    mock.patch.dict(os.environ, self.env), \
                    mock.patch.object(sys, "argv", ["refresh-dataset.py"]), \
                    mock.patch.object(Path, "write_text", full_disk), \
                    self.assertRaises(OSError):
                sandboxed.main()
            self.assertEqual(prior.read_text(encoding="utf-8"), '{"entries": []}')

        for _ in range(2):
            result = self.refresh(repo)
            self.assertEqual(result.returncode, 0, result.stderr)
            (only,) = (repo / "dataset").iterdir()
            self.assertEqual(len(json.loads(only.read_text(encoding="utf-8"))["entries"]), 1)


if __name__ == "__main__":
    unittest.main()
