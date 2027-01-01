"""The one disposable repository the refresh tests run in, so none writes to this one."""

from __future__ import annotations

from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
REFRESH_FILES = (
    "scripts/refresh-dataset.py",
    "scripts/ghost-hours-share.sh",
    "scripts/ghost_hours_writer.py",
    "schema/export.schema.json",
)


def make_refresh_repo(target: Path, stats_markers: tuple[str, str], line_markers: tuple[str, str]) -> Path:
    """Copy what a refresh reads into target, with a README holding only its marked blocks."""
    for name in REFRESH_FILES:
        copy = target / name
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, copy)
    (target / "dataset").mkdir()
    (target / "README.md").write_text(
        "# Demo\n\n"
        f"{stats_markers[0]}\nold stats\n{stats_markers[1]}\n\n"
        f"{line_markers[0]}\nold line\n{line_markers[1]}\n",
        encoding="utf-8",
    )
    return target
