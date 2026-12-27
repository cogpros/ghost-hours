#!/usr/bin/env python3
"""Bound-session receipts for CLI closing across Claude Code, Grok Build, agy CLI, and Codex.

Supports prepare and seal steps with strict session binding, exclusive file locks,
blind-score input off the command line (private file or stdin), blind-score retention on
retries, and zero blind-score stdout exposure. A delegated close has no operator scores,
so it writes no Ghost Hours row and its event says so.

Dependencies: Python 3.10+ (standard library only).
Copyright 2026 Dustin Pollock. Licensed under Apache 2.0.
"""

from __future__ import annotations

import argparse
import fcntl
import getpass
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
RUNTIMES = ("agy", "claude", "codex", "grok")
SAFE_SESSION_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,159}")
BLIND_SCORE_RE = re.compile(r"(?:[1-9]|10)")
MAX_SCORE_READ_BYTES = 64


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


def validate_fact_sheet(path: Path, binding: dict) -> None:
    if binding["session_id"] not in path.read_text(encoding="utf-8"):
        raise ValueError("Fact sheet must identify this session")


def read_blind_score(args: argparse.Namespace) -> int:
    """Read the silent blind FW-C (1-10) off argv without echoing the raw value on error."""
    try:
        if args.blind_score_file is not None:
            score_path = Path(args.blind_score_file).expanduser()
            with score_path.open("r", encoding="utf-8") as handle:
                raw = handle.read(MAX_SCORE_READ_BYTES + 1)
        elif sys.stdin.isatty():
            raw = getpass.getpass("Blind FW-C (1-10): ")
        else:
            raw = sys.stdin.read(MAX_SCORE_READ_BYTES + 1)
    except (EOFError, UnicodeDecodeError):
        raise ValueError("Blind score must be an integer from 1 to 10") from None

    if len(raw) > MAX_SCORE_READ_BYTES:
        raise ValueError("Blind score must be an integer from 1 to 10")
    text = raw.strip()
    if not BLIND_SCORE_RE.fullmatch(text):
        raise ValueError("Blind score must be an integer from 1 to 10")
    return int(text)


def cmd_prepare(args: argparse.Namespace, blind_score: int) -> None:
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
    binding.update(identity, blind_fwc=blind_score)
    save_json_atomic(target, binding)
    print(target)


def cmd_seal(args: argparse.Namespace, binding: dict) -> None:
    sheet = Path(args.fact_sheet).expanduser().resolve()
    validate_fact_sheet(sheet, binding)
    binding["fact_sheet"] = str(sheet)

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
            "mode=delegated fwc_mode=unscored "
            f"seat={binding['seat']} runtime={binding['runtime']}"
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
    # Disable option abbreviation so removed --blind-score cannot match --blind-score-file.
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(dest="command", required=True)

    prep = sub.add_parser("prepare", allow_abbrev=False)
    prep.add_argument("--runtime", choices=RUNTIMES, required=True)
    prep.add_argument("--seat", required=True, help="Caller agent seat label")
    prep.add_argument("--session-id", required=True)
    prep.add_argument("--transcript", required=True)
    score_source = prep.add_mutually_exclusive_group(required=True)
    score_source.add_argument(
        "--blind-score-file",
        help="Path to a private file holding the silent blind FW-C (1-10)",
    )
    score_source.add_argument(
        "--blind-score-stdin",
        action="store_true",
        help="Read the silent blind FW-C (1-10) from stdin (hidden prompt on a TTY)",
    )

    seal_cmd = sub.add_parser("seal", allow_abbrev=False)
    seal_cmd.add_argument("--binding", required=True)
    seal_cmd.add_argument("--fact-sheet", required=True)

    args = parser.parse_args()
    sid = args.session_id if args.command == "prepare" else read_json(Path(args.binding))["session_id"]
    if not SAFE_SESSION_ID_RE.fullmatch(sid):
        raise ValueError("Unsafe session ID")

    # Read and validate the blind score before acquiring the lock so bad input or a TTY prompt never holds it.
    blind_score = read_blind_score(args) if args.command == "prepare" else None

    lock_path = state_root() / "closing-time-cli" / f"{sid}.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a", encoding="utf-8") as lock_handle:
        fcntl.flock(lock_handle, fcntl.LOCK_EX)
        if args.command == "prepare":
            cmd_prepare(args, blind_score)
        else:
            cmd_seal(args, read_json(Path(args.binding)))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError) as exc:
        sys.exit(f"Close incomplete: {exc}")
