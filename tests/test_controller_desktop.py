"""Optional, withdrawn Tk windows against real disposable local-CPU ledgers."""

from __future__ import annotations

import hashlib
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from labmoor import __version__
from labmoor.controller import API, SCHEMA, TARGET, desktop, identity, maintenance, store
from labmoor.private import Problem


def center_for(root):
    binding = dict(
        api=API,
        version=__version__,
        build=identity.build(),
        target=TARGET,
        schema=SCHEMA,
        controller_tag=root.id[:16],
        wheel_sha256="0" * 64,
        ok=True,
    )
    return maintenance.Center(root.home, root.id, binding)


@pytest.fixture
def bound(tmp_path):
    return store.initialize(tmp_path / "私有 & 研究", capacity=2)


def wait(window):
    limit = time.monotonic() + 20
    while window.busy:
        assert time.monotonic() < limit
        window.root.update()
        time.sleep(0.01)
    assert window.root.state() == "withdrawn" and not window.root.winfo_ismapped()


def click(window, name, code=""):
    assert window.buttons[name].instate(["!disabled"])
    window.buttons[name].invoke()
    wait(window)
    assert window.error == code


@pytest.fixture
def window(bound):
    pytest.importorskip("tkinter")
    center = center_for(bound)
    try:
        app = desktop.create(center)
    except Problem as exc:
        if exc.code == "MAINTENANCE_UI_UNAVAILABLE" and sys.platform != "win32":
            pytest.skip("Tk display unavailable")
        raise
    try:
        wait(app)
        assert app.error == ""
        yield app
    finally:
        wait(app)
        app.close()


def test_missing_tk_does_not_disable_cli(monkeypatch, bound):
    center = center_for(bound)
    before = bound.db.read_bytes()
    monkeypatch.setitem(sys.modules, "tkinter", None)
    with pytest.raises(Problem, match="MAINTENANCE_UI_UNAVAILABLE") as refusal:
        desktop.run(center)
    assert refusal.value.status == 3
    assert center.overview()["service"] == "STOPPED"
    assert bound.db.read_bytes() == before


def test_tk_refused_outside_main_thread(bound):
    with ThreadPoolExecutor(max_workers=1) as pool:
        work = pool.submit(desktop.run, center_for(bound))
        with pytest.raises(Problem, match="MAINTENANCE_UI_UNAVAILABLE"):
            work.result(timeout=5)
    assert not (bound.home / "runtime.json").exists()


def test_real_initial_status_read_only_and_operator_declines(window, bound, monkeypatch):
    from tkinter import messagebox

    assert window.text["home"].get() == str(bound.home)
    assert window.text["build"].get() == identity.build()
    assert bound.id[:16] in window.text["version"].get()
    visible = "\n".join(v.get() for v in window.text.values())
    assert bound.id not in visible and window._tickets["control"] not in visible
    assert "已停机" in window.text["badge"].get()
    assert len(window.tabs.tabs()) == 3
    assert window.root.bind("<F5>") and window.root.bind("<Control-w>")
    assert window.buttons["start"].bind("<Return>")
    for key in ("restore", "recover", "open", "pair", "pause", "resume", "stop", "export"):
        assert window.buttons[key].instate(["disabled"])
    before = bound.db.read_bytes()
    prompts = []

    def decline(**options):
        prompts.append((options["message"], options["default"], options["detail"]))
        return False

    monkeypatch.setattr(messagebox, "askyesno", decline)
    click(window, "start")
    assert len(prompts) == 1 and prompts[0][:2] == ("启动服务？", messagebox.NO)
    assert "排队 0" in prompts[0][2] and "执行中 0" in prompts[0][2]
    assert bound.db.read_bytes() == before and not (bound.home / "runtime.json").exists()


def test_one_worker_no_duplicate_submissions_or_destroy_while_busy(window):
    worker_ids = []
    started, release = threading.Event(), threading.Event()
    service = window.center

    # A held real Center lock keeps its overview pending without altering its response.
    with service._lock:
        window.buttons["overview"].invoke()
        assert window.busy and all(b.instate(["disabled"]) for b in window.buttons.values())
        pending = window._pending
        assert pending is not None
        window.buttons["overview"].invoke()
        window.close()
        assert window.root.winfo_exists() and window._pending is pending
        assert "等待结果" in window.text["feedback"].get()
    wait(window)
    assert not window.error

    def failure():
        worker_ids.append(threading.get_ident())
        started.set()
        release.wait(timeout=3)
        raise OSError("never expose private user data")

    # Exercise the exception boundary separately, without substituting a backend response.
    first = window._pool.submit(desktop._call, failure)
    assert started.wait(2)
    release.set()
    assert first.result(timeout=3) == ({}, "LOCAL_IO")
    second = window._pool.submit(threading.get_ident).result(timeout=3)
    assert worker_ids == [second] and second != threading.get_ident()


def test_offline_inspection_invalidates_when_either_path_changes(window, tmp_path, monkeypatch):
    from tkinter import filedialog, messagebox

    old = store.initialize(tmp_path / "旧练习根")
    output = tmp_path / "文件 & 备份.lmb"
    monkeypatch.setattr(filedialog, "askdirectory", lambda **kw: str(old.home))
    monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kw: str(output))
    window.tabs.select(1)
    click(window, "choose_source")
    click(window, "choose_output")
    assert not output.exists()
    click(window, "inspect")
    assert old.id[:16] in window.text["origin"].get()
    assert window.buttons["export"].instate(["!disabled"])
    window.fields["source"].set(str(window.center.home))
    assert window.buttons["export"].instate(["disabled"])
    click(window, "inspect")
    window.fields["output"].set(str(tmp_path / "different.lmb"))
    window.fields["output"].set(str(output))
    assert window.buttons["export"].instate(["disabled"])
    click(window, "inspect")
    monkeypatch.setattr(messagebox, "askyesno", lambda **kw: False)
    click(window, "export")
    assert not output.exists()
    monkeypatch.setattr(messagebox, "askyesno", lambda **kw: True)
    click(window, "export")
    assert window.text["checksum"].get() == hashlib.sha256(output.read_bytes()).hexdigest()
    assert window.fields["sha256"].get() == ""
    assert window.buttons["export"].instate(["disabled"])
    click(window, "inspect")
    click(window, "export", "BACKUP_EXISTS")
    assert window.text["checksum"].get() == ""


def test_rehearsal_is_single_use_and_changed_archive_refused(window, tmp_path, monkeypatch):
    from tkinter import messagebox

    package = tmp_path / "历史.lmb"
    target = tmp_path / "恢复"
    window.fields["output"].set(str(package))
    click(window, "inspect")
    monkeypatch.setattr(messagebox, "askyesno", lambda **kw: True)
    click(window, "export")
    digest = window.text["checksum"].get()
    window.tabs.select(2)
    window.fields["file"].set(str(package))
    window.fields["target"].set(str(target))
    assert window.buttons["verify"].instate(["disabled"])
    window.fields["sha256"].set("F" * 64)
    assert window.buttons["verify"].instate(["disabled"])
    window.fields["sha256"].set("0" * 64)
    click(window, "verify", "BACKUP_DIGEST")
    window.fields["sha256"].set(digest)
    click(window, "verify")
    assert window.buttons["restore"].instate(["disabled"])
    for name in ("file", "sha256", "target"):
        click(window, "rehearse")
        assert window.buttons["restore"].instate(["!disabled"]) and not target.exists()
        value = window.fields[name].get()
        window.fields[name].set(value + "changed")
        window.fields[name].set(value)
        assert window.buttons["restore"].instate(["disabled"])
    click(window, "rehearse")
    data = package.read_bytes()
    package.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    click(window, "restore", "BACKUP_DIGEST")
    assert window.buttons["restore"].instate(["disabled"]) and not target.exists()
    package.write_bytes(data)
    click(window, "rehearse")
    click(window, "restore")
    result = identity.load(target)
    assert store.offline(result)["mode"] == "PAUSED"
    assert result.id[:16] in window.text["result"].get()
    assert window.buttons["restore"].instate(["disabled"])
    window.fields["target"].set(str(tmp_path / "新选择"))
    assert "已创建" not in window.text["feedback"].get()
    assert result.id[:16] not in window.text["result"].get()


def test_worker_error_does_not_show_private_path(window, tmp_path):
    missing = tmp_path / "missing-private-folder"
    window.fields["source"].set(str(missing))
    click(window, "inspect", "CONTROLLER_MISSING")
    assert str(missing) not in window.text["feedback"].get()
    assert window.buttons["export"].instate(["disabled"])
    window.fields["source"].set(str(window.center.home))
    click(window, "inspect")
