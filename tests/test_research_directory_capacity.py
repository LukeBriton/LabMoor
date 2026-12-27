"""Directory registration and experiment inputs have independent limits."""

from __future__ import annotations

import json
import os
import random
import shlex
import string
import subprocess
import tomllib
import zlib
from unittest.mock import patch

import pytest
from test_research_configuration import copy
from test_research_control import peer as peer
from test_research_survey import linux

from labmoor import transport
from labmoor.private import Problem, decode, digest, encode
from labmoor.research import configuration, registration, survey, workspace
from labmoor.research import survey_frames as frames
from labmoor.workbench.service import Service


def profile(n: int) -> dict:
    return dict(
        root="/fixture",
        resources={f"Weights{i:02d}": f"/fixture/研究 模型/v{i}" for i in range(n)},
        environments={},
        aliases={},
        catalog={},
    )


def test_fifth_registered_directory_is_independent_of_one_job():
    data = profile(5)
    assert survey.validate(data) == digest(data)


def test_replacement_delta_can_include_sixty_four_model_directories():
    delta = configuration.changes({"target": profile(0)}, profile(64), True)
    assert configuration.checked_counts(delta, True)["resources"]["added"] == 64


def test_registered_directories_can_be_staged_reopened_and_reduced(peer, capsys):
    h, name = peer.home, peer.host.id
    app = Service(h)
    old = workspace.host_profile(h, name)
    with patch.object(transport, "_run", side_effect=AssertionError):
        for n in (64, 5, 4):
            path = copy(capsys, peer, "host", name)
            data = tomllib.loads(path.read_text("utf-8"))
            assert data["resources"] == old["target"]["resources"]
            data.update(profile(n))
            path.write_bytes(configuration.render("host", data))
            stage = registration.register(h, path, name, stage=True)
            assert stage["resources"] == n
            item = app.handle("index", {})["imports"][0]
            assert item["resources"] == n and item["changes"] == stage["changes"]
            assert "Weights" not in json.dumps(item) and "fixture" not in json.dumps(item)
            assert workspace.host_profile(h, name) == old
            app.handle("registration", dict(id=item["id"], stamp=item["stamp"], decision="save"))
            new = workspace.host_profile(h, name)
            assert new["install"] == old["install"] and new["target"] == profile(n)
            idx = app.handle("index", {})
            assert len(idx["nodes"][0]["resources"]) == n
            assert len(idx["resources"]) == n
            assert "/fixture" not in json.dumps(idx, ensure_ascii=False)
            old = new
    with pytest.raises(Problem):
        workspace.associate(h, name, profile(65))
    assert workspace.host_profile(h, name) == old


@pytest.mark.parametrize("group", ("aliases", "catalog", "environments"))
def test_other_configuration_limits_and_delta_counts_stay_at_four(group):
    data = profile(64)
    data[group] = {f"name{i}": f"/fixture/{i}" for i in range(5)}
    with pytest.raises(Problem, match="INVALID_SCOPE"):
        survey.validate(data)
    changes = configuration.changes({"target": profile(0)}, data, True)
    with pytest.raises(Problem):
        configuration.checked_counts(changes, True)


def test_one_run_can_reference_the_eighth_but_not_a_ninth_directory(peer):
    names = list(profile(64)["resources"])[-9:]
    refs = [dict(kind="dataset" if i == 0 else "model", name=name) for i, name in enumerate(names)]
    info, _ = workspace.select(
        peer.home,
        workspace.stored(peer.home, "projects", peer.input["project"]),
        peer.input["files"],
    )
    assert workspace.job(dict(peer.input, references=refs[1:]), info["manifest"])
    with pytest.raises(Problem, match="INVALID_RESOURCES"):
        workspace.job(dict(peer.input, references=refs), info["manifest"])


def test_fifth_and_last_path_have_same_boundary_as_the_first():
    for pos in (0, 4, 63):
        data = profile(64)
        data["resources"][f"Weights{pos:02d}"] = "/fixture-sibling/other"
        with pytest.raises(Problem, match="RESOURCE_OUTSIDE_ROOT"):
            survey.validate(data)
    with pytest.raises(Problem, match="RESOURCE_DIRECTORY_LIMIT"):
        survey.validate(profile(65))


def test_last_change_prevents_a_stale_registration(peer, capsys):
    h, name = peer.home, peer.host.id
    path = copy(capsys, peer, "host", name)
    data = tomllib.loads(path.read_text("utf-8"))
    data.update(profile(64))
    path.write_bytes(configuration.render("host", data))
    stage = registration.register(h, path, name)
    data["resources"]["Weights63"] = "/fixture/replacement"
    path.write_bytes(configuration.render("host", data))
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        registration.register(h, path, name, confirm=stage["confirm"])
    assert workspace.host_profile(h, name)["target"]["resources"] == {}


@pytest.mark.parametrize("count", (4, 5, 64))
def test_one_exchange_keeps_original_grant_and_limits_and_legacy_format(peer, count):
    target = profile(count)
    calls = []

    def receive(home, host, grant, action, scope, command, payload, *, timeout):
        calls.append(action)
        wide = count > 4
        assert scope == digest(target)
        assert host == peer.host and grant == "synthetic" and timeout == 35
        assert len(command) < 24000 and "Weights" not in command
        assert command == survey.command(expanded=wide)
        assert len(payload) <= 16384
        req = decode(frames.unpack(payload, frames.REQUEST) if wide else payload)
        assert req["account"] == host.user and req["target"] == target
        return (
            frames.pack(
                encode(dict(request=digest(req), error="ACCOUNT_MISMATCH", data={})) + b"\n",
                frames.REPLY,
            )
            if wide
            else (encode(dict(request=digest(req), error="ACCOUNT_MISMATCH", data={})) + b"\n")
        )

    with (
        patch("labmoor.research.access.exchange", side_effect=receive),
        pytest.raises(Problem, match="ACCOUNT_MISMATCH"),
    ):
        survey.inspect(peer.home, peer.host, "synthetic", target)
    assert calls == ["survey"]


@pytest.mark.parametrize("direction", (frames.REQUEST, frames.REPLY))
def test_frame_limits_and_strict_end(direction):
    size = frames.MAX_REQUEST if direction == frames.REQUEST else frames.MAX_RESPONSE
    cap = frames.INPUT_LIMIT if direction == frames.REQUEST else frames.OUTPUT_LIMIT
    other = frames.REPLY if direction == frames.REQUEST else frames.REQUEST
    packet = frames.pack(b"a" * size, direction)
    assert frames.unpack(packet, direction) == b"a" * size
    for broken in (
        packet[:-1],
        packet + b"\n",
        packet + packet,
        packet + zlib.compress(b"another"),
        direction + zlib.compress(b"a" * (size + 1)),
        direction + zlib.compress(b""),
        direction + b"z" * cap,
        direction + b"bad",
        b"{}",
        b"",
    ):
        with pytest.raises(ValueError):
            frames.unpack(broken, direction)
    with pytest.raises(ValueError):
        frames.unpack(packet, other)
    with pytest.raises(ValueError):
        frames.pack(b"x" * (size + 1), direction)
    with pytest.raises(ValueError):
        frames.pack(random.Random(7).randbytes(cap + 32), direction)


def test_excessive_payload_is_rejected_before_registration():
    data = profile(64)
    rng = random.Random(15)
    for key in data["resources"]:
        parts = ["".join(rng.choices(string.ascii_letters, k=100)) for _ in range(4)]
        data["resources"][key] = "/fixture/" + "/".join(parts)
    with pytest.raises(Problem, match="REQUEST_LIMIT"):
        survey.validate(data)


@linux
def test_real_fixed_reader_returns_all_64_paths_in_one_bounded_reply(tmp_path):
    import pwd

    parent = tmp_path / ("训练模型" * 16)
    parent.mkdir()
    paths = {}
    for i in range(64):
        path = parent / f"version-{i:02d}"
        path.mkdir()
        (path / "never-read.txt").write_bytes(b"not-a-model")
        paths[f"Model{i:02d}"] = str(path)
    data = dict(profile(0), root=str(tmp_path), resources=paths)
    survey.validate(data)
    req = dict(account=pwd.getpwuid(os.getuid()).pw_name, target=data, nonce="test-scope")
    payload = frames.pack(encode(req), frames.REQUEST)
    assert len(encode(req)) > 16384 and len(payload) <= 16384
    command = shlex.split(survey.command(expanded=True))
    assert command[:6] == ["exec", "/usr/bin/python3", "-I", "-S", "-B", "-c"]
    assert len(command) == 7
    response = subprocess.run(
        command[1:], input=payload, capture_output=True, timeout=35, check=True
    )
    assert response.stderr == b""
    raw = response.stdout
    body = frames.unpack(raw, frames.REPLY)
    assert len(raw) <= 65536 < len(body)
    assert b"never-read" not in body and b"not-a-model" not in body
    verified = survey.verify(raw, req)
    assert set(verified["resources"]) == set(paths)
    for name, path in paths.items():
        assert verified["resources"][name]["ok"]
        assert verified["resources"][name]["result"]["path"]["physical"] == path
    for damaged in (raw[:-2], raw + raw, body, raw + b"\n"):
        with pytest.raises(Problem, match="INVALID_OBSERVATION"):
            survey.verify(damaged, req)
    with pytest.raises(Problem, match="INVALID_OBSERVATION"):
        survey.verify(raw, dict(req, nonce="different"))
    changed = decode(body)
    group = changed["data"]["resources"]
    extra = group.pop("Model63")
    with pytest.raises(Problem, match="INVALID_OBSERVATION"):
        survey.verify(frames.pack(encode(changed) + b"\n", frames.REPLY), req)
    group["Model63"] = extra
    extra["result"]["path"]["physical"] = paths["Model00"]
    with pytest.raises(Problem):
        survey.verify(frames.pack(encode(changed) + b"\n", frames.REPLY), req)
    changed.update(data={}, error="SURVEY_RESULT_LIMIT")
    with pytest.raises(Problem, match="SURVEY_RESULT_LIMIT"):
        survey.verify(frames.pack(encode(changed) + b"\n", frames.REPLY), req)
