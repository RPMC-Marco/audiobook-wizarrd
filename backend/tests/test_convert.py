"""Umwandlung an echten kleinen Tondateien: M4B entsteht, Originale landen im Papierkorb, nichts geht verloren."""
import os
import shutil
import subprocess
import threading

import pytest

from abw import config, convert, db

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg fehlt")


def tone(path, seconds, freq):
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={seconds}", "-b:a", "64k", str(path)], check=True)


def make_book(tmp_path, monkeypatch, n=3):
    lib, trash = tmp_path / "lib", tmp_path / "trash"
    folder = lib / "Serie" / "Book 1 - Test"
    folder.mkdir(parents=True)
    for i in range(1, n + 1):
        tone(folder / f"{i:02d} - Kapitel {i}.mp3", 25, 300 + i * 50)
    (folder / "metadata.json").write_text("{}")
    monkeypatch.setattr(config, "LIBRARY_ROOT", {"en": lib, "de": lib})
    monkeypatch.setattr(config, "LIBRARY_TRASH", trash)
    return dict(title="Test: Buch", author="A", lang="en", rel_path="Serie/Book 1 - Test"), folder, trash


def test_convert_builds_m4b_and_moves_originals_to_trash(tmp_path, monkeypatch):
    book, folder, trash = make_book(tmp_path, monkeypatch)
    res = convert.convert(book)
    assert res["files"] == 3
    assert sorted(p.name for p in folder.iterdir()) == ["Test Buch.m4b", "metadata.json"]
    kept = sorted(p.name for p in trash.rglob("*.mp3"))
    assert kept == ["01 - Kapitel 1.mp3", "02 - Kapitel 2.mp3", "03 - Kapitel 3.mp3"]
    out = subprocess.run(["ffprobe", "-v", "error", "-show_chapters", "-print_format", "json", str(folder / "Test Buch.m4b")], capture_output=True, text=True)
    assert out.stdout.count('"title"') == 3 and "Kapitel 2" in out.stdout


def test_single_file_or_existing_m4b_is_refused(tmp_path, monkeypatch):
    book, folder, trash = make_book(tmp_path, monkeypatch, n=2)
    (folder / "schon-da.m4b").write_bytes(b"x")
    with pytest.raises(ValueError):
        convert.convert(book)
    assert len(list(folder.glob("*.mp3"))) == 2 and not trash.exists()


def test_lots_of_ffmpeg_errors_do_not_hang(tmp_path, monkeypatch):
    book, folder, trash = make_book(tmp_path, monkeypatch)
    # ein ffmpeg davor, das beim Zusammenfügen mehr auf stderr schreibt als in eine Pipe passt (wie bei beschädigten MP3)
    shim = tmp_path / "bin" / "ffmpeg"
    shim.parent.mkdir()
    shim.write_text('#!/bin/sh\ncase "$*" in *concat*) head -c 1000000 /dev/zero >&2 ;; esac\n'
                    f'exec {shutil.which("ffmpeg")} "$@"\n')
    shim.chmod(0o755)
    monkeypatch.setenv("PATH", f"{shim.parent}{os.pathsep}{os.environ['PATH']}")
    result = []
    worker = threading.Thread(target=lambda: result.append(convert.convert(book)), daemon=True)
    worker.start()
    worker.join(timeout=60)
    assert not worker.is_alive(), "convert() hängt"
    assert result[0]["files"] == 3


def test_auto_waits_while_busy_or_cpu_high(monkeypatch):
    from abw import db, tasks
    db.init()
    db.set_setting("auto_convert", "1")
    monkeypatch.setattr(convert, "pending_sql", lambda: "SELECT 1 AS id")
    ran = []
    monkeypatch.setattr(convert, "run_job", lambda book_id: ran.append(book_id))
    monkeypatch.setitem(tasks._state["verify"], "running", True)
    monkeypatch.setattr(convert, "cpu_usage", lambda: pytest.fail("misst trotz laufender Prüfung"))
    assert "Ankunftsprüfung" in convert.auto()
    monkeypatch.setitem(tasks._state["verify"], "running", False)
    monkeypatch.setattr(convert, "cpu_usage", lambda: 60.0)
    assert "60 % CPU" in convert.auto()
    assert not ran


def test_cpu_usage_counts_iowait_as_idle(monkeypatch):
    reads = iter([(1000, 800), (2000, 1700)])
    monkeypatch.setattr(convert, "_cpu_times", lambda: next(reads))
    monkeypatch.setattr(convert.time, "sleep", lambda s: None)
    assert convert.cpu_usage() == 10.0


def interrupted(tmp_path, monkeypatch, moved=0):
    """Stand nach einem Neustart mitten in der Umwandlung: Auftrag «running», halbfertige Datei im Ordner."""
    book, folder, _ = make_book(tmp_path, monkeypatch)
    db.init()
    c = db.conn()
    c.execute("DELETE FROM convert_job")
    bid = c.execute("INSERT INTO book(title, lang, rel_path, owned, num_files) VALUES('Test: Buch', 'en', ?, 1, 3)", (book["rel_path"],)).lastrowid
    c.execute("INSERT INTO convert_job(book_id, state, started) VALUES(?, 'running', '2026-01-01')", (bid,))
    (folder / ".abw-teil-Test Buch.m4b").write_bytes(b"halb")
    for f in sorted(folder.glob("*.mp3"))[:moved]:
        f.unlink()
    return c, bid, folder


def test_restart_removes_partial_file_and_book_is_pending_again(tmp_path, monkeypatch):
    c, bid, folder = interrupted(tmp_path, monkeypatch)
    convert.recover()
    assert not list(folder.glob(".abw-teil-*")) and len(list(folder.glob("*.mp3"))) == 3
    assert bid in [r["id"] for r in c.execute(convert.pending_sql())]


def test_restart_while_moving_originals_keeps_partial_file(tmp_path, monkeypatch):
    c, bid, folder = interrupted(tmp_path, monkeypatch, moved=1)
    convert.recover()
    assert (folder / ".abw-teil-Test Buch.m4b").exists()
    assert c.execute("SELECT state FROM convert_job").fetchone()["state"] == "failed"
    c.execute("DELETE FROM convert_job")


def test_restart_with_unreachable_folder_waits_for_next_start(tmp_path, monkeypatch):
    c, bid, folder = interrupted(tmp_path, monkeypatch)
    monkeypatch.setattr(config, "LIBRARY_ROOT", {"en": tmp_path / "weg", "de": tmp_path / "weg"})
    convert.recover()
    assert c.execute("SELECT state FROM convert_job").fetchone()["state"] == "running"
