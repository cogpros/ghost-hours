#!/usr/bin/env python3
"""Bound-session receipts for CLI closing across Claude Code, Grok Build, agy CLI, and Codex.

Supports prepare, log, and seal steps with strict session binding, exclusive file locks,
canonical Ghost Hours v1.0 writer validation, blind-score retention on retries, and zero
blind-score stdout exposure.

Dependencies: Python 3.10+ (standard library only).
Copyright 2026 Dustin Pollock. Licensed under Apache 2.0.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import io
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "scripts"))
import ghost_hours_writer as writer  # noqa: E402

SOURCES = {
    "agy": "agy-cli",
    "claude": "claude-cli",
    "codex": "codex-cli",
    "grok": "grok-cli",
}
SAFE_SESSION_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,159}")


def read_json(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save_json_atomic(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".close-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, indent=2)
            handle.write("\n")
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def state_root() -> Path:
    return Path(
        os.environ.get("CLOSING_TIME_STATE", str(Path.home() / ".closing-time/state"))
    ).expanduser()


def active_log_path() -> Path:
    return writer.resolve_log_path()


def run_checked(argv: list, explain: bool = False) -> str:
    result = subprocess.run([str(arg) for arg in argv], text=True, capture_output=True)
    if result.returncode:
        if explain and result.stderr.strip():
            raise ValueError(result.stderr.strip().splitlines()[-1])
        raise ValueError(
            f"{Path(str(argv[0])).name} failed (exit {result.returncode}); no completion receipt"
        )
    return result.stdout


def iter_jsonl(path: Path):
    if path.exists():
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    yield json.loads(line)


def verify_measurement(binding: dict) -> dict:
    found = [
        row
        for row in iter_jsonl(active_log_path())
        if row.get("session_id") == binding["session_id"]
        and row.get("type") in ("speed", "unlock")
    ]
    if len(found) != 1:
        raise ValueError("Expected one canonical measurement for the bound session")
    row = found[0]
    expected = {
        "source": SOURCES[binding["runtime"]],
        "seat": binding["seat"],
        "entry_class": "human",
        "fwc_source": "agent-blind",
        "fwc_eom": binding["blind_fwc"],
    }
    if any(row.get(k) != v for k, v in expected.items()):
        raise ValueError("Measurement attribution or blind-score receipt does not match binding")
    if "operator-override-fill" not in row.get("tags", []):
        raise ValueError("Missing delegated-estimate tag")
    return row


def validate_fact_sheet(path: Path, binding: dict) -> None:
    text = path.read_text(encoding="utf-8")
    if binding["session_id"] not in text or "agent-estimated" not in text.lower():
        raise ValueError("Fact sheet must identify this session and mark agent-estimated appraisal")


def cmd_prepare(args: argparse.Namespace) -> None:
    if not SAFE_SESSION_ID_RE.fullmatch(args.session_id):
        raise ValueError("Unsafe session ID")

    target = state_root() / "closing-time-cli" / f"{args.session_id}.json"
    identity = {
        "session_id": args.session_id,
        "runtime": args.runtime,
        "seat": args.seat,
        "transcript_path": str(Path(args.transcript).expanduser().resolve()),
    }
    if target.exists():
        binding = read_json(target)
        if any(binding.get(k) != v for k, v in identity.items()):
            raise ValueError("Existing close binding belongs to a different runtime or transcript")
        # Preserve the original blind score on retries.
        print(target)
        return

    output = run_checked(
        [
            sys.executable,
            HERE / "session-fact-sheet.py",
            "--runtime",
            args.runtime,
            "--session-id",
            args.session_id,
            "--transcript",
            args.transcript,
            "--seat",
            args.seat,
            "--json",
        ],
        explain=True,
    )
    binding = json.loads(output)
    if any(binding.get(k) != v for k, v in identity.items()):
        raise ValueError("Extractor identity does not match the requested session")
    binding.update(identity, blind_fwc=args.blind_score)
    save_json_atomic(target, binding)
    print(target)


def cmd_log(args: argparse.Namespace, binding: dict) -> None:
    appraisal = read_json(Path(args.appraisal))
    sheet = Path(args.fact_sheet).expanduser().resolve()
    validate_fact_sheet(sheet, binding)

    mins = binding.get("hugr_mins")
    if isinstance(mins, bool) or not isinstance(mins, (int, float)) or not math.isfinite(mins) or mins <= 0:
        raise ValueError("Mechanical timing unavailable; cannot log this close as measured")
    if appraisal.get("type") not in ("speed", "unlock"):
        raise ValueError("Appraisal type must be speed or unlock")
    for key in ("gh_mins", "fwc"):
        if isinstance(appraisal.get(key), bool) or not isinstance(appraisal.get(key), int):
            raise ValueError(f"Appraisal {key} must be an integer")

    note = appraisal.get("note", "")
    if note and not any(note in quote for quote in binding.get("user_quotes", [])):
        raise ValueError("Note is not a verbatim substring of an operator message")

    tags = list(dict.fromkeys(["operator-override-fill"] + list(appraisal.get("tags", []))))
    entry = writer.build_session_entry(
        type_=appraisal["type"],
        human_mins=max(1, round(mins)),
        gh_mins=appraisal["gh_mins"],
        desc=appraisal["desc"],
        source=SOURCES[binding["runtime"]],
        seat=binding["seat"],
        session_id=binding["session_id"],
        fwc_source="agent-blind",
        fwc_eom=binding["blind_fwc"],
        fwc=appraisal["fwc"],
        tags=tags,
        subtype=appraisal.get("subtype"),
        backlog_months=appraisal.get("backlog_months"),
        note=note or None,
        project=appraisal.get("project"),
        gh_confidence=appraisal.get("gh_confidence"),
    )

    existing = [
        row
        for row in iter_jsonl(active_log_path())
        if row.get("session_id") == binding["session_id"]
        and row.get("type") in ("speed", "unlock")
    ]

    def stable_fields(row: dict) -> dict:
        return {k: v for k, v in row.items() if k not in ("ts", "date")}

    if existing:
        if len(existing) != 1 or stable_fields(existing[0]) != stable_fields(entry):
            raise ValueError("Session already logged with different values; refusing duplicate close")
    else:
        # Suppress writer recovery stderr so failed writes never echo the blind score to stdout/stderr.
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                writer.log_entry(entry)
        except writer.GhostHoursError as exc:
            raise ValueError("Canonical measurement write failed; session remains unsealed") from exc

    row = verify_measurement(binding)
    binding["fact_sheet"] = str(sheet)
    binding["measurement_receipt"] = {
        k: row.get(k) for k in ("session_id", "ts", "source", "seat", "fwc_source")
    }
    save_json_atomic(Path(args.binding), binding)
    print(
        json.dumps(
            {
                "session_id": binding["session_id"],
                "logged": True,
                "source": row["source"],
                "fwc": row["fwc"],
                "fwc_source": row["fwc_source"],
            }
        )
    )


def cmd_seal(args: argparse.Namespace, binding: dict) -> None:
    if not binding.get("measurement_receipt"):
        raise ValueError("No successful measurement receipt; session remains unsealed")
    verify_measurement(binding)
    validate_fact_sheet(Path(binding["fact_sheet"]), binding)

    sid = binding["session_id"]
    marker = state_root() / "closing-time" / f"{sid}.json"
    was_sealed = marker.exists()
    if not was_sealed:
        run_checked(["bash", HERE / "mark-closed.sh", sid])
    closed = read_json(marker)
    if closed.get("session_id") != sid or not closed.get("closed_at"):
        raise ValueError("Seal does not match the bound session")

    event_type = "closing_time_cli_facts_emitted"
    event_file = Path.home() / ".closing-time/events.jsonl"
    seen = bool(binding.get("event_emitted", False))
    if was_sealed and not seen:
        seen = any(
            row.get("subject") == sid and row.get("event_type", row.get("type")) == event_type
            for row in iter_jsonl(event_file)
        )
    if not seen:
        body = (
            f"mode=operator-override-fill fwc_mode=agent-estimated "
            f"seat={binding['seat']} runtime={binding['runtime']} gh_entry_id={sid}"
        )
        run_checked(
            [
                "bash",
                HERE / "adapters/emit-event.sh",
                "closing-time",
                event_type,
                sid,
                body,
                "ghost-hours",
            ]
        )

    binding["event_emitted"] = True
    save_json_atomic(Path(args.binding), binding)
    print(
        json.dumps(
            {
                "session_id": sid,
                "seat": binding["seat"],
                "runtime": binding["runtime"],
                "fact_sheet": binding["fact_sheet"],
                "closed_at": closed["closed_at"],
            }
        )
    )


def main() -> None:
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    prep = sub.add_parser("prepare")
    prep.add_argument("--runtime", choices=sorted(SOURCES), required=True)
    prep.add_argument("--seat", required=True, help="Caller agent seat label")
    prep.add_argument("--session-id", required=True)
    prep.add_argument("--transcript", required=True)
    prep.add_argument("--blind-score", type=int, choices=range(1, 11), required=True)

    log_cmd = sub.add_parser("log")
    log_cmd.add_argument("--appraisal", required=True)
    log_cmd.add_argument("--fact-sheet", required=True)
    log_cmd.add_argument("--binding", required=True)

    seal_cmd = sub.add_parser("seal")
    seal_cmd.add_argument("--binding", required=True)

    args = parser.parse_args()
    sid = args.session_id if args.command == "prepare" else read_json(Path(args.binding))["session_id"]
    if not SAFE_SESSION_ID_RE.fullmatch(sid):
        raise ValueError("Unsafe session ID")

    lock_path = state_root() / "closing-time-cli" / f"{sid}.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a", encoding="utf-8") as lock_handle:
        fcntl.flock(lock_handle, fcntl.LOCK_EX)
        if args.command == "prepare":
            cmd_prepare(args)
        else:
            binding = read_json(Path(args.binding))
            if args.command == "log":
                cmd_log(args, binding)
            else:
                cmd_seal(args, binding)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, writer.GhostHoursError) as exc:
        sys.exit(f"Close incomplete: {exc}")
