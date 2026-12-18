"""An earlier plan can supply files or comparison context. It supplies no approval."""

from pathlib import Path
from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_control import peer as peer
from test_research_reading import begin, finish

from labmoor.private import Problem, digest
from labmoor.research import control, records, views, workspace
from labmoor.workbench.service import Service


def completed(peer):
    run = begin(peer)
    finish(peer, run)
    return views.detail(peer.home, run)


def current_file(peer):
    return Path(workspace.stored(peer.home, "projects", "example")["root"]) / "run.py"


def test_explicit_reuse_never_merges_archived_and_working_bytes(peer):
    original = completed(peer)
    base = original["source"]
    assert base["mode"] == "frozen" and base["snapshot"] == original["snapshot"]
    app = Service(peer.home)
    current_file(peer).write_text("print('edited')\n")
    before = list(peer.commands)
    frozen = app.handle("plan", dict(settings=original["settings"], baseline=base))
    current = app.handle(
        "plan", dict(settings=original["settings"], baseline=dict(base, mode="current"))
    )
    assert frozen["snapshot"] == original["snapshot"] != current["snapshot"]
    assert current["baseline"]["changed"] and not frozen["baseline"]["changed"]
    assert frozen["ready"] and frozen["attempt"] != original["attempt"]
    assert current["baseline"]["different_inputs"]
    assert peer.commands == before
    # Delete the disposable working file. The submitted content must be exactly the old bytes.
    current_file(peer).unlink()
    with patch.object(workspace, "select", side_effect=AssertionError):
        review = app.handle(
            "review",
            dict(operation="launch", params=dict(plan=frozen["id"], confirm=frozen["confirm"])),
        )
        assert review["plan"]["baseline"]["source"] == base
        peer.events = []
        peer.live = True
        result = app.handle("approve", dict(id=review["id"], digest=review["digest"]))
    assert result["run"] == frozen["run"] != original["run"]
    assert views.detail(peer.home, result["run"])["baseline"]["source"] == base
    assert peer.commands.count("submit") == 2


def test_unfinished_edited_scope_and_tampered_snapshot(peer):
    run = begin(peer)
    previous = views.detail(peer.home, run)
    assert previous["source"]["mode"] == "current"
    base = dict(previous["source"], mode="frozen")
    with pytest.raises(Problem, match="SNAPSHOT_UNAVAILABLE"):
        control.prepare(peer.home, peer.input, baseline=base)
    finish(peer, run)
    for change in (
        dict(snapshot=digest("other")),
        dict(confirm=digest("other")),
        dict(mode="external"),
        dict(path="/"),
    ):
        with pytest.raises(Problem):
            control.prepare(peer.home, peer.input, baseline=dict(base, **change))
    with pytest.raises(Problem, match="FROZEN_FILE_SCOPE"):
        control.prepare(peer.home, dict(peer.input, files=["different.py"]), baseline=base)
    info = workspace.stored(peer.home, "projects", "example")
    workspace.save(peer.home, "projects", "another", info)
    with pytest.raises(Problem, match="PROJECT_CHANGED"):
        control.prepare(peer.home, dict(peer.input, project="another"), baseline=base)
    plan = control.prepare(peer.home, peer.input, baseline=base)
    path = workspace.directory(peer.home, "snapshots") / base["snapshot"]
    path.write_bytes(b"edited")
    before = list(peer.commands)
    with pytest.raises(Problem, match="SNAPSHOT_UNAVAILABLE"):
        control.apply(peer.home, plan["id"], records.plan_digest(plan), "not-checked")
    assert peer.commands == before


def test_registration_revocation_and_changed_project(peer):
    base = completed(peer)["source"]
    project = workspace.stored(peer.home, "projects", "example")
    plan = control.prepare(peer.home, peer.input, baseline=base)
    workspace.save(peer.home, "projects", "example", dict(project, files=["other.py"]))
    with pytest.raises(Problem, match="FROZEN_FILE_SCOPE"):
        control.prepare(peer.home, peer.input, baseline=base)
    workspace.save(peer.home, "projects", "example", dict(project, files=["run.py", "other.py"]))
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        control.apply(peer.home, plan["id"], records.plan_digest(plan), "not-checked")
    assert peer.commands.count("submit") == 1


def test_cli_snapshot_choice_and_plan_review(peer, tmp_path, capsys):
    first = completed(peer)
    current_file(peer).write_text("print('later')\n")
    file = tmp_path / "job.toml"
    file.write_text("project='example'\nentry='run.py'\nfiles=['run.py']\nhosts=['worker']\n")
    args = ("plan", "--file", file)
    old = call(capsys, peer.home, *args, "--source-run", first["run"])["plan"]
    new = call(capsys, peer.home, *args, "--baseline-run", first["run"])["plan"]
    assert old["snapshot"] == first["snapshot"] != new["snapshot"]
    assert new["baseline"]["changed"] and not old["baseline"]["changed"]
    assert peer.commands.count("submit") == 1
