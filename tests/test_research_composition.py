"""Form checks are offline observations, never drafts, reservations or approvals."""

import json
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_control import peer as peer
from test_research_gpu_choices import gpu, hardware
from test_research_verification import offline_state

from labmoor import inventory, transport
from labmoor.private import Problem
from labmoor.research import offline, records, workspace
from labmoor.research.exposure import Catalog
from labmoor.workbench.service import Service


def form(peer, **changes):
    app = Service(peer.home)
    app.handle("index", {})
    settings = Catalog(peer.home).settings(dict(peer.input, **changes))
    return app, dict(settings=settings)


def test_read_only_review_matches_cli_and_does_not_issue_authority(peer, tmp_path, capsys):
    app, args = form(peer, argv=[], memory_mib=1024, seconds=0)
    file = tmp_path / "新 计划.toml"
    file.write_text(
        "project='example'\nentry='run.py'\nfiles=['run.py']\nhosts=['worker']\n"
        "outputs=['metrics.json']\ncheckpoints=['epoch.pt']\n"
    )
    before = offline_state(peer.home)
    with (
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(records, "transaction", side_effect=AssertionError),
    ):
        info = app.handle("check-settings", args)
        cli = call(capsys, peer.home, "check-settings", "--file", file)["check"]
        assert info == cli and info["valid"] and not info["network"] and not info["saved"]
        assert info["files"] == 1 and info["bytes"] > 0 and info["nodes"][0]["matches"]
        assert not any(n in json.dumps(info) for n in ("run.py", peer.host.user, peer.host.address))
        assert not app.reviews and offline_state(peer.home) == before
    stamp = info["checked"]
    result = call(capsys, peer.home, "plan", "--file", file, "--checked", stamp)["plan"]
    assert result["snapshot"] == info["snapshot"]
    assert result["settings"]["seconds"] == 0 and result["ready"]
    file.write_text(file.read_text() + "seconds=80\n")
    outcome = call(capsys, peer.home, "plan", "--file", file, "--checked", stamp, status=3)
    assert outcome["error"]["code"] == "CHECKED_INPUT_CHANGED"
    file.write_text(file.read_text() + "gpu_count=1\n")
    check = call(capsys, peer.home, "check-settings", "--file", file, status=3)["check"]
    assert not check["valid"] and check["issues"][0]["code"] == "ENVIRONMENT_REQUIRED"
    assert "submit" not in peer.commands


def test_grouped_validation_never_echoes_rejected_field_values(peer):
    app, args = form(
        peer,
        group="bad group",
        entry="other.py",
        argv=["long" * 150],
        outputs=["plot.exe"],
        checkpoints=["bad.csv"],
        cpu=2**20 + 1,
        memory_mib=0,
        seconds=-1,
        log_bytes=0,
        artifact_bytes=0,
    )
    result = app.handle("check-settings", args)
    assert not result["valid"] and result["checked"] is None
    assert {issue["field"] for issue in result["issues"]} == {
        "group",
        "entry",
        "argv",
        "outputs",
        "checkpoints",
        "cpu",
        "memory_mib",
        "seconds",
        "log_bytes",
        "artifact_bytes",
    }
    assert "plot.exe" not in str(result) and "long" not in str(result)
    private = dict(settings=dict(args["settings"], argv=["/home/entity/private"]))
    assert app.handle("check-settings", private)["issues"][0]["code"] == "PRIVATE_INPUT"
    with pytest.raises(Problem):
        app.handle("check-settings", dict(args, checked="0" * 64))
    for value in (None, True, "untrusted"):
        with pytest.raises(Problem):
            app.handle("save-draft", dict(args, checked=value))


def test_multicore_declaration_valid_even_when_this_host_is_too_small(peer):
    app, args = form(peer, cpu=7)
    check = app.handle("check-settings", args)
    assert check["valid"] and not check["issues"]
    preview = app.handle("plan", dict(args, checked=check["checked"]))
    assert not preview["ready"] and preview["choices"][0]["blocked"] == ["CPU_CAPACITY"]


def test_require_environment_and_data_on_one_registered_candidate(peer):
    peer.input = hardware(peer, [gpu()])
    native = replace(peer.host, id="another", alias="another", mode="native")
    inventory.save(peer.home, native, native.profile)
    target = dict(peer.profile, environments={}, resources={"speech": "/fixture/audio"})
    original = workspace.stored(peer.home, "hosts", peer.host.id)
    workspace.save(peer.home, "hosts", native.id, dict(original, target=target))
    app, args = form(
        peer, hosts=[peer.host.id, native.id], references=[dict(kind="dataset", name="speech")]
    )
    result = app.handle("check-settings", args)
    assert result["nodes"][0]["environment"] and result["nodes"][0]["missing"] == 1
    assert not result["nodes"][1]["environment"] and result["nodes"][1]["missing"] == 0
    assert result["issues"][0]["code"] == "NO_REGISTERED_INPUTS" and not result["valid"]
    assert "/fixture" not in str(result)
    with pytest.raises(Problem, match="NO_REGISTERED_INPUTS"):
        app.handle("save-draft", args)
    target["environments"] = peer.profile["environments"]
    workspace.save(peer.home, "hosts", native.id, dict(original, target=target))
    checked = app.handle("check-settings", args)
    assert checked["valid"] and checked["nodes"][1]["matches"]


@pytest.mark.parametrize("action", ["plan", "save-draft"])
@pytest.mark.parametrize("change", ["settings", "file", "binding", "project"])
def test_changes_after_inspection_are_refused_before_any_save(peer, action, change):
    app, args = form(peer)
    result = app.handle("check-settings", args)
    assert result["valid"]
    if change == "settings":
        args["settings"]["argv"].append("new")
    elif change == "file":
        project = workspace.stored(peer.home, "projects", "example")
        (Path(project["root"]) / "run.py").write_bytes(b"print(17)\n")
    elif change == "project":
        project = workspace.stored(peer.home, "projects", "example")
        workspace.save(peer.home, "projects", "example", dict(project, files=["run.py", "old.py"]))
    else:
        profile = workspace.stored(peer.home, "hosts", peer.host.id)
        workspace.save(peer.home, "hosts", peer.host.id, dict(profile, binding="1" * 64))
    with pytest.raises(Problem, match="CHECKED_INPUT_CHANGED"):
        app.handle(action, dict(args, checked=result["checked"]))
    with offline.view(peer.home) as db:
        assert db.execute("SELECT count(*) FROM research_plans").fetchone() == (0,)
        assert not records.reservations(db)
    assert not list((peer.home / "research" / "snapshots").glob("*"))


def test_review_a_frozen_draft_after_the_live_file_is_gone(peer):
    app, args = form(peer)
    current = app.handle("check-settings", args)
    draft = app.handle("save-draft", dict(args, checked=current["checked"]))
    project = workspace.stored(peer.home, "projects", "example")
    (Path(project["root"]) / "run.py").unlink()
    assert not app.handle("check-settings", args)["valid"]
    frozen = dict(args, baseline=draft["local_source"])
    reviewed = app.handle("check-settings", frozen)
    assert reviewed["valid"] and reviewed["snapshot"] == current["snapshot"]
    assert reviewed["checked"] != current["checked"]
    assert app.handle("plan", dict(frozen, checked=reviewed["checked"]))["ready"]
