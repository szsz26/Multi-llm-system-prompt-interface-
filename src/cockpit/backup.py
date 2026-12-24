"""Backups and restore for the Cockpit database.

* Snapshots use SQLite's own online backup, so they are consistent even while Cockpit is running.
* Each snapshot is written to a temporary name, checked with `PRAGMA integrity_check`, then renamed:
  a half-written or damaged file never looks like a backup.
* Automatic snapshots: at most once a day, and always before a database upgrade. The newest
  `keep` automatic ones are kept; manual and pre-upgrade snapshots are never pruned automatically.
* Optional: a copy of each snapshot to a folder you choose (`backup_copy_to`, e.g. a Google Drive or
  iCloud folder). Off by default - conversations can be confidential. The live database is never
  placed in such a folder, and no sign-in tokens are ever in it (Cockpit never stores them).
"""

from __future__ import annotations

import os
import shutil
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .domain import CockpitError

AUTO_EVERY = timedelta(hours=24)


@dataclass
class Snapshot:
    path: Path
    kind: str  # auto | manual | pre-upgrade | pre-restore
    created: datetime
    size: int


def backup_dir(db_path: Path) -> Path:
    return Path(db_path).parent / "backups"


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")


def integrity_ok(path: Path) -> tuple[bool, str]:
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            res = con.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            con.close()
    except sqlite3.Error as e:
        return False, str(e)
    return res == "ok", res


def snapshot(source: sqlite3.Connection, db_path: Path, kind: str = "manual") -> Snapshot:
    """Consistent copy of the live database into the backups folder (private, checked, atomic)."""
    folder = backup_dir(db_path)
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    final = folder / f"cockpit-{_stamp()}-{kind}.db"
    tmp = final.with_suffix(".db.part")
    fd = os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    os.close(fd)
    dst = sqlite3.connect(str(tmp))
    try:
        source.backup(dst)
        dst.execute("PRAGMA journal_mode = DELETE")  # one self-contained file, no -wal next to it
    finally:
        dst.close()
    ok, detail = integrity_ok(tmp)
    if not ok:
        tmp.unlink(missing_ok=True)
        raise CockpitError(f"backup failed its integrity check ({detail}); your database was not changed")
    os.replace(tmp, final)
    return Snapshot(final, kind, datetime.now(timezone.utc), final.stat().st_size)


def list_snapshots(db_path: Path) -> list[Snapshot]:
    out = []
    for p in sorted(backup_dir(db_path).glob("cockpit-*.db")):
        parts = p.stem.split("-")  # cockpit-YYYYmmdd-HHMMSS-micro-kind
        try:
            created = datetime.strptime(f"{parts[1]}{parts[2]}", "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
            kind = "-".join(parts[4:]) or "manual"
        except (IndexError, ValueError):
            continue
        out.append(Snapshot(p, kind, created, p.stat().st_size))
    return out


def prune(db_path: Path, keep: int) -> list[Path]:
    autos = [s for s in list_snapshots(db_path) if s.kind == "auto"]
    gone = [s.path for s in autos[:-keep]] if keep > 0 else []
    for p in gone:
        p.unlink(missing_ok=True)
    return gone


def copy_out(snap: Snapshot, folder: str | None, keep: int) -> Path | None:
    """Optional copy to a folder of your choice (Google Drive, iCloud, a USB drive...)."""
    if not folder:
        return None
    dest = Path(folder).expanduser()
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / snap.path.name
    shutil.copy2(snap.path, target)
    os.chmod(target, 0o600)
    copies = sorted(p for p in dest.glob("cockpit-*-auto.db"))
    for p in copies[:-keep] if keep > 0 else []:
        p.unlink(missing_ok=True)
    return target


def auto_backup(source: sqlite3.Connection, db_path: Path, *, keep: int = 14, copy_to: str | None = None,
                now: datetime | None = None) -> Snapshot | None:
    """Daily snapshot (no-op if the newest automatic one is less than a day old)."""
    now = now or datetime.now(timezone.utc)
    autos = [s for s in list_snapshots(db_path) if s.kind == "auto"]
    if autos and now - autos[-1].created < AUTO_EVERY:
        return None
    snap = snapshot(source, db_path, "auto")
    prune(db_path, keep)
    try:
        copy_out(snap, copy_to, keep)
    except OSError:
        pass  # the local snapshot exists; a missing cloud folder must not break Cockpit
    return snap


def restore(source_file: Path, live: sqlite3.Connection, db_path: Path) -> Snapshot:
    """Replace the live database with a backup. A safety snapshot of the current state is taken first."""
    source_file = Path(source_file).expanduser()
    if not source_file.exists():
        raise CockpitError(f"no such backup: {source_file}")
    ok, detail = integrity_ok(source_file)
    if not ok:
        raise CockpitError(f"that backup is damaged ({detail}); nothing was changed")
    con = sqlite3.connect(f"file:{source_file}?mode=ro", uri=True)
    try:
        has_meta = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone()
        if not has_meta:
            raise CockpitError(f"{source_file.name} is not a Cockpit database; nothing was changed")
        from .store import SCHEMA_VERSION

        row = con.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        version = int(row[0]) if row and str(row[0]).isdigit() else 1
        if version > SCHEMA_VERSION:
            raise CockpitError(f"{source_file.name} was made by a newer Cockpit; update Cockpit first. Nothing was changed")
        busy = live.execute("SELECT 1 FROM runs WHERE status IN ('running', 'queued') LIMIT 1").fetchone()
        if busy:
            raise CockpitError("a round is still running (here or in another Cockpit window); restore once it has "
                               "finished. Nothing was changed")
        safety = snapshot(live, db_path, "pre-restore")
        con.backup(live)
    finally:
        con.close()
    return safety
