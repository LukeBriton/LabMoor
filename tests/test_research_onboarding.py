"""The wheel and source tree both support a completely offline first use."""

import base64
import hashlib
import json
import os
import tomllib
from pathlib import Path
from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_control import peer as peer

from labmoor import transport
from labmoor.private import Problem
from labmoor.research import onboarding, records, survey, workspace
from labmoor.workbench import server


def test_first_use_empty_controller_and_local_sources(capsys, tmp_path):
    home = tmp_path / "新建 本机"
    destination = tmp_path / "第 1 项 '研究'"
    with patch.object(transport, "_run", side_effect=AssertionError):
        result = call(capsys, home, "init")["controller"]
        assert result == dict(initialized=True, hosts=0, submitted=False)
        assert call(capsys, home, "init", status=3)["error"]["code"] == "DESTINATION_EXISTS"
        if os.name == "posix":
            assert home.stat().st_mode & 0o077 == 0
        with server.serving(home) as service:
            dashboard = service.app.handle("index", {})
            assert not any(dashboard[k] for k in ("imports", "nodes", "projects", "runs", "plans"))
        args = ["examples", "--directory", destination]
        created = call(capsys, home, *args)["examples"]
        assert created["created"] and not created["registered"]
        assert destination.name not in json.dumps(created, ensure_ascii=False)
        assert not workspace.projects(home)
        data = tomllib.loads((destination / "project.local.toml").read_text(encoding="utf-8"))
        assert Path(data["root"]) == destination / "project"
        assert set(created["configs"]) == {p.name for p in destination.glob("*.toml")}
        source = onboarding.read()
        for name in data["files"]:
            actual = (destination / "project" / name).read_bytes()
            assert source[name] == actual
            assert created["scripts"][name] == hashlib.sha256(actual).hexdigest()
        host = workspace.from_toml(home, destination / "host.local.toml")
        assert survey.validate(host)
        assert not host["environments"]["training"]["cooperative"]
        script = destination / "project" / "linear_fit.py"
        script.write_bytes(b"other content")
        assert call(capsys, home, *args, status=3)["error"]["code"] == "DESTINATION_EXISTS"
        assert script.read_bytes() == b"other content"
        with records.transaction(home) as db:
            assert not records.keys(db)
            assert db.execute("SELECT COUNT(*) FROM research_calls").fetchone() == (0,)


def test_packaged_examples_can_be_planned_without_submission(peer, tmp_path, capsys):
    dest = tmp_path / "recipes"
    home = peer.home
    before = list(peer.commands)
    call(capsys, home, "examples", "--directory", dest)
    args = ["register", "--file", dest / "project.local.toml"]
    review = call(capsys, home, *args)["registration"]
    assert review["files"] == 3
    call(capsys, home, *args, "--confirm", review["confirm"])
    for label, script in [
        ("cpu", "linear_fit.py"),
        ("gpu", "spirals.py"),
        ("dual", "dual_train.py"),
    ]:
        plan = call(capsys, home, "plan", "--file", dest / (label + ".local.toml"))["plan"]
        assert plan["settings"]["files"] == [script]
        assert plan["settings"]["entry"] == script and plan["settings"]["outputs"] == [
            "metrics.json"
        ]
        assert plan["ready"] == (label == "cpu")
        if label == "dual":
            assert plan["settings"]["gpu_count"] == 2
            assert plan["settings"]["dataset_label"] == "合成四分类样本"
        if label == "gpu":
            assert plan["settings"]["gpu_count"] == 1 and plan["choices"][0]["blocked"]
            assert plan["settings"]["checkpoints"] == ["epoch.pt"]
    assert peer.commands == before


def test_new_directory_boundaries(tmp_path):
    home = tmp_path / "operator"
    elsewhere = tmp_path / "new"
    with pytest.raises(Problem, match="CONTROLLER_MISSING"):
        onboarding.examples(home, elsewhere)
    assert not elsewhere.exists()
    onboarding.create(home)
    for forbidden in (home / "ex", tmp_path / ".." / "esc", tmp_path, home):
        with pytest.raises(Problem):
            onboarding.examples(home, forbidden)
    assert not (home / "ex").exists()
    with pytest.raises(Problem, match="PARENT_MISSING"):
        onboarding.create(elsewhere / "new")
    assert not elsewhere.exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlink fixture")
def test_startup_rejects_linked_parents(tmp_path):
    home = tmp_path / "controller"
    onboarding.create(home)
    link = tmp_path / "external"
    link.symlink_to(home, target_is_directory=True)
    with pytest.raises(Problem, match="UNSAFE_PATH"):
        onboarding.examples(home, link / "out")
    with pytest.raises(Problem, match="UNSAFE_PATH"):
        onboarding.create(link / "other")
    assert not (home / "out").exists() and not (home / "other").exists()


@pytest.mark.parametrize("prefix", ["../../", "labmoor-0.1.0.dev0.data/data/"])
def test_wheel_data_must_match_record_even_with_target_install(tmp_path, prefix):
    base = tmp_path / "install"
    info = base / "labmoor-0.1.0.dev0.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text("Name: labmoor\nVersion: 0.1.0.dev0\n")
    folder = base / ("" if prefix.startswith("..") else prefix) / "share/labmoor/research"
    folder.mkdir(parents=True)
    source = onboarding.read()
    rows = []
    for name, raw in source.items():
        (folder / name).write_bytes(raw)
        checksum = base64.urlsafe_b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")
        rows.append(f"{prefix}share/labmoor/research/{name},sha256={checksum},{len(raw)}")
    record = info / "RECORD"
    record.write_text("\n".join(rows))
    assert onboarding.packaged(base) == source
    (folder / "spirals.py").write_bytes(b"print('changed')")
    with pytest.raises(Problem, match="EXAMPLE_CHANGED"):
        onboarding.packaged(base)
    record.write_text("\n".join(rows[:-1]))
    with pytest.raises(Problem, match="EXAMPLES_UNAVAILABLE"):
        onboarding.packaged(base)
