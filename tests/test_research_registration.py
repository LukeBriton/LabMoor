"""Explicit offline registration. These cases use only private temporary files."""

import json
from unittest.mock import patch

import pytest
from test_research_access import target
from test_research_cli import call

from labmoor import transport
from labmoor.private import Problem
from labmoor.research import records, registration, workspace
from labmoor.workbench.service import Service


@pytest.fixture
def box(tmp_path):
    home = tmp_path / "controller"
    host = target(home)
    project = tmp_path / "很 长的私有位置"
    project.mkdir()
    (project / "run.py").write_text("print(2)")
    path = tmp_path / "spec.toml"
    path.write_text(
        f"project='alpha'\nroot='{project.as_posix()}'\nfiles=['run.py']\n", encoding="utf-8"
    )
    with patch.object(transport, "_run", side_effect=AssertionError):
        yield Service(home), host, project, path


def stage(app, path):
    receipt = registration.register(app.home, path, None, stage=True)
    idx = app.handle("index", {})
    assert len(idx["imports"]) == 1
    item = idx["imports"][0]
    assert receipt["staged"] == item["id"] and item["confirm"] == receipt["confirm"]
    assert item["expires"] == receipt["expires"] == idx["next_change"]
    return dict(id=item["id"], stamp=item["stamp"], decision="save")


def test_save_reopen_and_typed_body(box, capsys):
    app, host, project, path = box
    request = call(capsys, app.home, "register", "--file", path, "--stage")["registration"]
    listing = Service(app.home).handle("index", {})
    assert not listing["projects"] and len(listing["imports"]) == 1
    item = listing["imports"][0]
    assert item["id"] == request["staged"] and not item["replaces"]
    assert item["files"] == 1 and item["bytes"] == 8
    public = json.dumps([listing, request], ensure_ascii=False)
    assert not any(s in public for s in (project.name, path.name, host.id, host.user, host.address))
    body = dict(id=item["id"], stamp=item["stamp"], decision="save")
    for bad in (
        dict(path=str(path)),
        dict(stamp=request["confirm"]),
        dict(decision="update"),
        dict(decision=True),
        dict(id=None),
        dict(stamp=1),
    ):
        with pytest.raises(Problem):
            app.handle("registration", dict(body, **bad))
        assert not workspace.projects(app.home)
    assert app.handle("registration", body) == {"saved": True}
    assert workspace.projects(app.home)["alpha"]["root"] == str(project)
    with pytest.raises(Problem, match="REGISTRATION_CHANGED"):
        Service(app.home).handle("registration", body)
    assert not app.handle("index", {})["imports"]
    assert stage(app, path)
    assert app.handle("index", {})["imports"][0]["replaces"]


def test_associate_private_host_without_grant(box, capsys):
    app, host, _, path = box
    path.write_text(
        "root='/staging'\n[environments.Existing]\nprefix='/training'\n"
        "cooperative=true\npython='python3.11'\n[resources]\ncorpus='/staging/data'\n"
        "[aliases]\n[catalog]\n"
    )
    args = ["configure", "--host", host.id, "--file", path, "--stage"]
    request = call(capsys, app.home, *args)["registration"]
    idx = app.handle("index", {})
    item = idx["imports"][0]
    assert item["host"] == idx["nodes"][0]["key"] and item["project"] is None
    assert item["cooperative"] == item["resources"] == item["environments"] == 1
    assert not idx["nodes"][0]["configured"]
    assert not any(
        s in json.dumps(item)
        for s in (
            request["binding"],
            host.id,
            host.address,
            host.user,
            "/training",
            "/staging",
            "Existing",
            "corpus",
        )
    )
    app.handle("registration", dict(id=item["id"], stamp=item["stamp"], decision="save"))
    assert workspace.host_profile(app.home, host.id)["target"]["root"] == "/staging"
    assert app.handle("index", {})["nodes"][0]["configured"]


@pytest.mark.parametrize(
    "mode", ("project", "files", "association", "direct", "superseded", "owner")
)
def test_stale_proposal_is_not_confirmation(box, mode):
    app, _, project, path = box
    body = stage(app, path)
    if mode == "files":
        (project / "run.py").write_text("print(4)")
    elif mode == "project":
        # Never follow a redirected root, even for a snapshot that would be rejected later.
        path.write_text("project='beta'\nroot='new-root'\nfiles=['run.py']\n")
    elif mode == "association":
        workspace.register(app.home, "alpha", project, ["run.py"])
    elif mode == "direct":
        fingerprint = registration.register(app.home, path, None)["confirm"]
        registration.register(app.home, path, None, confirm=fingerprint)
    elif mode == "superseded":
        assert stage(app, path)["id"] != body["id"]
    elif mode == "owner":
        with patch("labmoor.execution.ledger.actor", return_value="other"):
            with pytest.raises(Problem):
                app.handle("registration", body)
        assert not workspace.projects(app.home)
        return
    before = workspace.projects(app.home)
    with pytest.raises(Problem, match="REGISTRATION_CHANGED"):
        app.handle("registration", body)
    assert workspace.projects(app.home) == before


def test_expired_or_dismissed(box):
    app, _, _, path = box
    body = stage(app, path)
    expiry = app.handle("index", {})["imports"][0]["expires"]
    with patch("labmoor.execution.codec.now", return_value=expiry):
        assert not app.handle("index", {})["imports"]
        with pytest.raises(Problem, match="REGISTRATION_EXPIRED"):
            app.handle("registration", body)
    fresh = stage(app, path)
    path.unlink()
    assert app.handle("registration", dict(fresh, decision="dismiss")) == {"saved": False}
    assert not app.handle("index", {})["imports"] and not workspace.projects(app.home)


def test_modified_record_or_interrupted_local_save(box):
    app, _, _, path = box
    body = stage(app, path)
    with records.transaction(app.home) as db:
        db.execute("UPDATE research_imports SET body=?", (b"{}",))
    with pytest.raises(Problem, match="REGISTRATION_CHANGED"):
        app.handle("registration", body)
    fresh = stage(app, path)
    with patch.object(registration, "save", side_effect=OSError):
        with pytest.raises(OSError):
            app.handle("registration", fresh)
    with pytest.raises(Problem, match="REGISTRATION_CHANGED"):
        app.handle("registration", fresh)
    assert not workspace.projects(app.home)
