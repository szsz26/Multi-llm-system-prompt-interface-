"""History you can trust: daily backups, restore, search, and the private save folder."""

import argparse
import asyncio
import os
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from cockpit import backup
from cockpit.domain import AnalysisKind, CockpitError


def make(tmp_path, monkeypatch, demo=False):
    from cockpit.cli import make_app

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return make_app(argparse.Namespace(home=str(tmp_path / "data"), demo=demo, mode="plain"))


def test_snapshot_is_consistent_private_and_checked(harness, tmp_path):
    h = harness(providers=["claude", "openai"])
    h.send("What is the capital of Bolivia?", fresh=True)
    snap = backup.snapshot(h.store.db, h.store.path, "manual")
    assert snap.path.parent == h.store.path.parent / "backups" and oct(snap.path.stat().st_mode & 0o777) == "0o600"
    assert backup.integrity_ok(snap.path) == (True, "ok")
    con = sqlite3.connect(snap.path)
    assert con.execute("SELECT prompt FROM rounds").fetchone()[0] == "What is the capital of Bolivia?"
    assert not list(snap.path.parent.glob("*.part"))  # never a half-written file left behind


def test_daily_backup_runs_once_a_day_and_keeps_the_newest(harness, tmp_path):
    h = harness(providers=["claude"])
    h.send("q", fresh=True)
    now = datetime.now(timezone.utc)
    assert backup.auto_backup(h.store.db, h.store.path, keep=3, now=now)
    assert backup.auto_backup(h.store.db, h.store.path, keep=3, now=now + timedelta(hours=2)) is None  # same day
    for _ in range(4):  # pretend several days passed
        snaps = backup.list_snapshots(h.store.path)
        old = snaps[-1].path.with_name(snaps[-1].path.name.replace(snaps[-1].path.name.split("-")[1], "20200101"))
        os.rename(snaps[-1].path, old)
        backup.auto_backup(h.store.db, h.store.path, keep=3)
    assert len([s for s in backup.list_snapshots(h.store.path) if s.kind == "auto"]) == 3


def test_optional_copy_to_a_chosen_folder(harness, tmp_path):
    h = harness(providers=["claude"])
    h.send("q", fresh=True)
    drive = tmp_path / "Google Drive" / "Cockpit backups"
    snap = backup.auto_backup(h.store.db, h.store.path, keep=5, copy_to=str(drive))
    assert (drive / snap.path.name).exists() and backup.integrity_ok(drive / snap.path.name)[0]
    assert not list(drive.glob("*-wal")) and not (drive / "test.db").exists()  # a snapshot, never the live database


def test_restore_brings_history_back_and_keeps_a_safety_copy(harness, tmp_path):
    h = harness(providers=["claude"])
    h.send("first question", fresh=True)
    snap = backup.snapshot(h.store.db, h.store.path, "manual")
    h.send("second question")
    assert len(h.store.list_rounds(h.ctx.chat.id)) == 2
    safety = backup.restore(snap.path, h.store.db, h.store.path)
    assert [r.prompt for r in h.store.list_rounds(h.ctx.chat.id)] == ["first question"]
    assert safety.kind == "pre-restore"
    assert len(sqlite3.connect(safety.path).execute("SELECT * FROM rounds").fetchall()) == 2  # nothing lost
    bad = tmp_path / "bad.db"
    bad.write_bytes(b"not a database at all")
    with pytest.raises(CockpitError):
        backup.restore(bad, h.store.db, h.store.path)
    assert [r.prompt for r in h.store.list_rounds(h.ctx.chat.id)] == ["first question"]  # unchanged


def test_upgrade_keeps_a_copy_of_the_old_database(tmp_path):
    from cockpit.store import Store

    s = Store(tmp_path / "c.db")
    s.set_meta("schema_version", "1")
    s.close()
    import cockpit.store as st

    real = dict(st.MIGRATIONS)
    st.MIGRATIONS[2] = lambda db: None  # stand-in migration
    try:
        Store(tmp_path / "c.db")
    finally:
        st.MIGRATIONS.clear()
        st.MIGRATIONS.update(real)
    assert [x.kind for x in backup.list_snapshots(tmp_path / "c.db")] == ["pre-upgrade"]


def test_search_finds_prompts_answers_and_comparisons_everywhere(harness):
    h = harness(providers=["claude", "openai"])
    h.send("What does Banco BISA charge for transfers?", fresh=True)
    h.run(h.engine.analyze(h.refresh(), AnalysisKind.ADJUDICATE, judge="claude"))
    other = h.chat("Second topic")
    h.send("Tell me about Sucre", ctx=other, fresh=True)
    hits = h.store.search("bisa")
    kinds = {x["kind"] for x in hits}
    assert {"prompt", "answer"} <= kinds and all(x["chat"] == "c1" for x in hits)
    assert "[BISA]" in next(x for x in hits if x["kind"] == "prompt")["snippet"]
    assert h.store.search("mostly agree")[0]["kind"] == "comparison"
    assert [x["chat"] for x in h.store.search("Sucre") if x["kind"] == "prompt"] == ["Second topic"]
    assert h.store.search("Sucre", chat_id=h.ctx.chat.id) == []
    h.send("A new question about Potosí", ctx=other)  # the index keeps up by itself
    assert h.store.search("potosi")  # accents don't matter
    assert h.store.search("") == []
    h.store.search('"; DROP TABLE rounds; -- AND OR NEAR(')  # odd input is treated as words, never as a query
    assert h.store.list_rounds(h.ctx.chat.id)


def test_saved_copies_move_out_of_documents_once(tmp_path, monkeypatch):
    docs = tmp_path / "home" / "Documents" / "LLM Cockpit"
    docs.mkdir(parents=True)
    (docs / "main.md").write_text("old copy")
    app = make(tmp_path, monkeypatch)
    new = tmp_path / "data" / "saved"
    assert (new / "main.md").read_text() == "old copy" and not docs.exists()
    from cockpit.cli import saved_root

    assert saved_root(app) == new
    docs.mkdir(parents=True)
    (docs / "later.md").write_text("x")
    make(tmp_path, monkeypatch)
    assert (docs / "later.md").exists()  # moved only once; never touched again
    assert [s.kind for s in backup.list_snapshots(app.config.db_path)] == ["auto"]  # daily backup on start


def test_deleted_chat_disappears_from_search(harness):
    h = harness(providers=["claude"])
    h.send("Top secret merger plan", fresh=True)
    assert h.store.search("merger")
    h.store.delete_chat(h.ctx.chat.id)
    assert h.store.search("merger") == []
    assert not h.store.db.execute("SELECT 1 FROM search_fts WHERE body LIKE '%merger%'").fetchone()


def test_restore_refuses_while_a_round_is_running_and_newer_backups(harness, tmp_path):
    from cockpit.domain import RunStatus

    h = harness(providers=["claude"])
    h.send("q", fresh=True)
    snap = backup.snapshot(h.store.db, h.store.path, "manual")
    run = h.store.run_for(h.engine.round(h.refresh()).id, "claude")
    h.store.set_run_status(run.id, RunStatus.RUNNING)
    with pytest.raises(CockpitError, match="still running"):
        backup.restore(snap.path, h.store.db, h.store.path)
    h.store.set_run_status(run.id, RunStatus.COMPLETE)
    newer = tmp_path / "newer.db"
    con = sqlite3.connect(snap.path)
    con.execute("UPDATE meta SET value = '99' WHERE key = 'schema_version'")
    con.commit()
    con.close()
    with pytest.raises(CockpitError, match="newer Cockpit"):
        backup.restore(snap.path, h.store.db, h.store.path)


def test_restore_command_reopens_the_database(tmp_path, monkeypatch):
    from cockpit.cli import main

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    base = ["--demo", "--home", str(tmp_path / "data"), "--plain"]
    assert main([*base, "blast", "first question"]) == 0
    assert main([*base, "backup"]) == 0
    from cockpit.backup import list_snapshots

    snap = [s for s in list_snapshots(tmp_path / "data" / "demo.db") if s.kind == "manual"][-1]
    assert main([*base, "blast", "second question"]) == 0
    assert main([*base, "restore", str(snap.path), "--yes"]) == 0
    from cockpit.store import Store

    assert [r.prompt for r in Store(tmp_path / "data" / "demo.db").list_rounds(1)] == ["first question"]
    assert main([*base, "backup", "list"]) == 0
