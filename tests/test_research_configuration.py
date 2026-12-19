"""Private TOML re-editing with explicit updates, redaction and stale-copy checks."""

import json
import os
import tomllib
from pathlib import Path
from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_control import peer as peer
from test_research_reading import begin, finish

from labmoor import transport
from labmoor.private import Problem
from labmoor.research import configuration, control, records, registration, workspace
from labmoor.snapshot import policy
from labmoor.workbench.service import Service


def copy(capsys, peer, kind, name):
    data = call(capsys, peer.home, "config-copy", "--" + kind, name)["configuration"]
    assert data["kind"] == kind and set(data) == {"kind", "file", "sha256"}
    assert data["file"].startswith("research/configs/") and data["file"].endswith(".local.toml")
    assert not any(
        s in json.dumps(data)
        for s in (peer.host.address, str(peer.home), peer.host.user, peer.host.id)
    )
    path = peer.home / data["file"]
    assert path.is_file() and data["sha256"] == policy.hash_bytes(path.read_bytes())
    if os.name != "nt":
        assert not path.stat().st_mode & 0o077
    return path


def test_host_copy_keeps_explicit_environment_and_deployment_private(capsys, peer):
    home = peer.home
    host = peer.host.id
    old = workspace.host_profile(home, host)
    config = dict(
        old["target"],
        resources={"corpus": "/fixture/音 频"},
        catalog={"first": "/fixture"},
        aliases={"/prefix/current": "/specific"},
        environments={
            "choice": dict(prefix="/prefix/current/test", python="python3.11", cooperative=True)
        },
    )
    workspace.associate(home, host, config, install=old["install"])
    commands = list(peer.commands)
    with patch.object(transport, "_run", side_effect=AssertionError):
        path = copy(capsys, peer, "host", host)
        assert copy(capsys, peer, "host", host) != path
        text = path.read_text("utf-8")
        assert not any(
            s in text
            for s in (
                peer.host.address,
                peer.host.identity_file,
                peer.host.known_hosts,
                old["install"],
                old["binding"],
                "SSH",
            )
        )
        data = tomllib.loads(text)
        assert len(data.pop("labmoor_base")) == 64 and data == config
        path.write_text(
            text.replace("cooperative = true", "cooperative = false")
            .replace("[resources]", '[resources]\nweights="/fixture/new"')
            .replace('"first" = "/fixture"', ""),
            encoding="utf-8",
        )
        preview = registration.register(home, path, host, stage=True)
        changes = preview["changes"]
        assert changes["resources"] == dict(added=1, removed=0, changed=0)
        assert changes["catalog"] == dict(added=0, removed=1, changed=0)
        assert changes["environments"] == dict(added=0, removed=0, changed=1)
        app = Service(home)
        item = app.handle("index", {})["imports"][0]
        assert item["changes"] == changes
        assert not any(
            word in json.dumps(item, ensure_ascii=False)
            for word in (
                "weights",
                "choice",
                "corpus",
                "fixture",
                "prefix",
                "音 频",
                old["install"],
                "labmoor_base",
            )
        )
        with pytest.raises(Problem, match="UNSUPPORTED_OPERATION"):
            app.handle("config-copy", dict(host=item["host"]))
        app.handle("registration", dict(id=item["id"], stamp=item["stamp"], decision="save"))
        after = workspace.host_profile(home, host)
        assert (
            after["install"] == old["install"] and after["target"]["aliases"] == config["aliases"]
        )
        assert not after["target"]["environments"]["choice"]["cooperative"]
        assert "labmoor_base" not in after["target"]
        with pytest.raises(Problem, match="CONFIG_STALE"):
            registration.register(home, path, host)
    assert peer.commands == commands


def test_project_copy_reads_no_program_and_detects_concurrent_change(capsys, peer):
    home = peer.home
    name = peer.input["project"]
    with patch.object(workspace, "select", side_effect=AssertionError):
        path = copy(capsys, peer, "project", name)
    data = tomllib.loads(path.read_text("utf-8"))
    data.pop("labmoor_base")
    assert data == dict(project=name, **workspace.projects(home)[name])
    root = Path(data["root"])
    (root / "另一个.py").write_text("print(1)")
    text = path.read_text("utf-8").replace('"run.py"', '"另一个.py"')
    path.write_text(text, encoding="utf-8")
    before = registration.register(home, path, None)
    assert before["changes"] == dict(files=dict(added=1, removed=1, changed=0), root=False)
    workspace.register(home, name, root, ["run.py", "另一个.py"])
    with (
        patch.object(workspace, "select", side_effect=AssertionError),
        pytest.raises(Problem, match="CONFIG_STALE"),
    ):
        registration.register(home, path, None, confirm=before["confirm"])
    assert workspace.projects(home)[name]["files"] == ["run.py", "另一个.py"]


def test_project_copy_marker_stays_bound_to_review(capsys, peer):
    home = peer.home
    path = copy(capsys, peer, "project", peer.input["project"])
    staged = registration.register(home, path, None, stage=True)
    app = Service(home)
    item = app.handle("index", {})["imports"][0]
    assert staged["confirm"] == item["confirm"]
    source = path.read_text("utf-8")
    path.write_text(
        "\n".join(s for s in source.splitlines() if not s.startswith("labmoor_base")),
        encoding="utf-8",
    )
    with pytest.raises(Problem, match="REGISTRATION_CHANGED"):
        app.handle("registration", dict(id=item["id"], stamp=item["stamp"], decision="save"))
    assert len(app.handle("index", {})["imports"]) == 1


def test_original_job_settings_round_trip_without_authority(capsys, peer):
    peer.input["argv"] += ["汉 字", 'A "quoted" value', "x\\y", ""]
    run = begin(peer)
    finish(peer, run)
    plan, _ = control.existing(peer.home, run)
    count = list(peer.commands)
    path = copy(capsys, peer, "run", run)
    data = tomllib.loads(path.read_text("utf-8"))
    assert data == {k: v for k, v in peer.input.items() if v is not None}
    assert "confirm" not in data and "attempt" not in data and "run" not in data
    new = call(capsys, peer.home, "plan", "--file", path, "--source-run", run)["plan"]
    assert new["snapshot"] == plan["snapshot"] and new["id"] != plan["id"]
    assert new["input"] == plan["input_identity"]
    # A backslash can denote a private path. Only the original ledger can show this argv.
    assert new["settings"] is None
    with records.transaction(peer.home) as db:
        assert records.plan(db, new["id"])["settings"] == peer.input
    assert peer.commands == count and peer.commands.count("submit") == 1


def test_references_and_device_are_retained_only_in_private_settings():
    data = dict(
        references=[dict(name="corpus", kind="dataset"), dict(name="prior", kind="model")],
        gpu_count=1,
        preferred_host="node",
        libraries=True,
        argv=["--seed", "42"],
    )
    assert tomllib.loads(configuration.render("run", data).decode()) == data
    with pytest.raises(Problem, match="FILE_LIMIT"):
        configuration.render("run", dict(argv=["a" * 65536]))


@pytest.mark.parametrize(
    "keys", ((None, None, None), ("node", "example", None), ("../x", None, None))
)
def test_copy_has_no_free_output_path_or_mixed_source(peer, keys):
    with pytest.raises(Problem):
        configuration.copy(peer.home, host=keys[0], project=keys[1], run=keys[2])
    assert not (peer.home / "research" / "configs").exists()


def test_no_overwrite_or_private_count_field(capsys, peer):
    path = copy(capsys, peer, "host", peer.host.id)
    path.write_bytes(b"retained")
    with (
        patch.object(configuration.codec, "identifier", return_value=path.name.split(".")[0]),
        pytest.raises(Problem, match="DESTINATION_EXISTS"),
    ):
        configuration.copy(peer.home, host=peer.host.id, project=None, run=None)
    assert path.read_bytes() == b"retained"
    for invalid in (True, "/internal", 9, 2.5):
        counts = {k: dict(added=invalid, removed=0, changed=0) for k in configuration.GROUPS}
        with pytest.raises(Problem):
            configuration.checked_counts(counts, True)
