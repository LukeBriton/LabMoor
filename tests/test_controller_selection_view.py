"""Integration boundaries for validation selection, source replay and CLI verification."""

from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Event
from unittest.mock import patch

import pytest
from test_controller_alignment_cli import load
from test_controller_alignment_view import add
from test_controller_cohort_view import member
from test_controller_decisions import approval, draft, project, write
from test_controller_decisions import root as root
from test_controller_decisions import service as service
from test_controller_lifecycle import command
from test_controller_lifecycle import online as online
from test_controller_race_observer import authorize
from test_controller_racing import launch
from test_controller_report_grants import frozen, issue
from test_controller_series_cli import local
from test_controller_watch_store import options

from labmoor.controller import (
    client,
    cohort_view,
    commands,
    operations,
    selection,
    series_cli,
    series_codec,
    series_store,
    store,
)
from labmoor.private import Problem, digest, encode

ACTION = "series-select"
CAPABILITY = "local-selection-1"
# Undeclared step 2 and the other segment both look more attractive than either real choice.
CSV = (
    b"step,split,segment,loss,f1,samples\r\n"
    b"0,val,0,1.0,,7\r\n"
    b"0,test,0,,0.25,7\r\n"
    b"2,val,0,0.1,,7\r\n"
    b"2,test,0,,0.800000123,7\r\n"
    b"5,val,0,1,,7\r\n"
    b"5,test,0,,0.900000123,7\r\n"
    b"0,val,1,0.25,,7\r\n"
    b"5,val,1,0.125,,7\r\n"
    b"5,test,1,,0.5,7"
)
JSONL = (
    b'{"segment":1,"split":"val","step":0,"loss":2}\n'
    b'{"segment":1,"split":"test","step":0,"f1":0.700000123}\n'
    b'{"segment":1,"split":"val","step":5,"loss":1}\n'
    b'{"segment":1,"split":"test","step":5,"f1":0.375}\n'
)
INPUTS = [
    (CSV, "csv", 0),
    (CSV + b"\r\n", "csv", 1),
    (JSONL, "jsonl", 1),
    (JSONL.replace(b"0.375", b"0.25"), "jsonl", 1),
]


def design(ids):
    members = [
        member(key, 10 + i % 2, segment)
        for i, (key, (_, _, segment)) in enumerate(zip(ids, INPUTS, strict=True))
    ]
    return dict(
        axis="fold",
        select="loss",
        measure="f1",
        steps=[0, 5],
        groups=[
            dict(label="参考组", members=members[:2]),
            dict(label="试验组", members=members[2:]),
        ],
    )


def plan(service):
    return design([add(service, data, fmt) for data, fmt, _ in INPUTS])


def call(service, spec, **args):
    return operations.handle(service, ACTION, dict(design=spec, **args))


def test_same_verified_segments_across_restart_without_mutation(root):
    assert CAPABILITY in commands.capabilities()["operator_features"]
    with store.authority(root) as service:
        spec = plan(service)
        before = (service.db.total_changes, set(root.home.iterdir()))
        assert CAPABILITY in operations.handle(service, "health", {})["features"]
        first = call(service, spec)
        assert set(first) == {"preview"}
        preview = first["preview"]
        assert preview["format"] == CAPABILITY and preview["design"] == spec
        assert preview["units"] == [10, 11] and b'"value"' not in encode(preview)
        assert [(s["rows"], s["n"]) for s in preview["sources"]] == [(3, 3)] + [(2, 2)] * 3
        assert preview["digest"] == digest({k: v for k, v in preview.items() if k != "digest"})
        answer = call(service, spec, reviewed=preview["digest"])
        result = answer["result"]
        assert answer["preview"] == preview
        assert result["common"] == [10, 11] and result["verdict"] == "DESCRIPTIVE"
        assert result["groups"][1]["delta_mean"] == -0.0625
        assert result["groups"][1]["rank"] is None
        assert [(c["chosen"], c["tied"]) for c in result["cells"]] == [
            (0, 2),
            (5, 1),
            (5, 1),
            (5, 1),
        ]
        for record, (raw, fmt, _) in zip(result["cells"], INPUTS, strict=True):
            for item in [*record["checks"], record["test"]]:
                offset, length = item["offset"], item["length"]
                row = raw[offset : offset + length]
                assert row == raw.splitlines(keepends=True)[item["line"] - 1]
                assert hashlib.sha256(row).hexdigest() == item["sha256"]
                assert item["status"] == "OK"
        assert b"00000123" not in encode(answer)
        assert b'"samples"' not in encode(answer)
        assert before == (service.db.total_changes, set(root.home.iterdir()))
        first["preview"]["design"]["steps"].reverse()
        assert spec["steps"] == [0, 5]
    with store.authority(root) as service:
        assert call(service, spec, reviewed=answer["preview"]["digest"]) == answer


@pytest.mark.parametrize(
    "role", ["read", "prepare", "execute", "submit", "report", "watch", "race"]
)
def test_no_delegated_access_even_with_operator_digest(service, role):
    key = project(service)
    if role == "race":
        actor = authorize(service, launch(service, key))
    elif role == "report":
        actor = issue(service, frozen(service, key))["id"]
    elif role == "watch":
        actor = write(service, "grant", **options(service, key))["grant"]["id"]
    else:
        extra = {}
        if role == "submit":
            extra = approval(draft(service, key))
            write(service, "approve", **extra)
        actor = write(service, "grant", role=role, project=key, seconds=600, **extra)["grant"]["id"]
    assert "features" not in operations.handle(service, "health", {}, actor)
    spec = plan(service)
    reviewed = call(service, spec)["preview"]["digest"]
    for args in ({}, dict(design=spec), dict(design=spec, reviewed=reviewed)):
        with pytest.raises(Problem, match="PERMISSION_DENIED"):
            operations.handle(service, ACTION, args, actor)
        with pytest.raises(Problem, match="PERMISSION_DENIED"):
            cohort_view.select(service, actor, args)


@pytest.mark.parametrize(
    "broken",
    [
        {"steps": [0, False]},
        {"steps": [5, 0]},
        {"select": "test"},
        {"path": "private"},
        {"metric": "loss"},
        {"split": "train"},
    ],
)
def test_invalid_input_never_reaches_the_interpreter_or_ledger(tmp_path, service, broken):
    spec = dict(plan(service), **broken)
    proposal = tmp_path / "私有设计 & plan.json"
    proposal.write_bytes(encode(spec))
    with patch.object(client, "call", side_effect=AssertionError):
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            local(tmp_path / "home", ACTION, "--design", str(proposal))
    with patch.object(series_store, "snapshot", side_effect=AssertionError):
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            call(service, spec)


def test_source_lock_and_replay_do_not_depend_on_summary_unchanged(service):
    spec = plan(service)
    proof = call(service, spec)["preview"]["digest"]
    spec2 = dict(spec, steps=[0, 2, 5])
    with patch.object(selection, "compute", side_effect=AssertionError):
        with pytest.raises(Problem, match="SELECTION_REVIEW_REQUIRED"):
            call(service, spec2, reviewed=proof)
    original = series_store.snapshot

    def damaged(db, key):
        item, data, summary = original(db, key)
        # Change a byte outside the selected validation and test rows.
        return item, data.replace(b"0.800000123", b"0.800000124"), summary

    with patch.object(series_store, "snapshot", side_effect=damaged):
        for args in ({}, dict(reviewed=proof)):
            with pytest.raises(Problem, match="SERIES_CHANGED"):
                call(service, spec, **args)


def test_one_analysis_at_a_time_without_blocking_a_writer(service, monkeypatch):
    spec = plan(service)
    proof = call(service, spec)["preview"]["digest"]
    started = Event()
    release = Event()
    parse = series_codec.parse

    def block(*args, **kwargs):
        if not started.is_set():
            started.set()
            assert release.wait(15)
        return parse(*args, **kwargs)

    monkeypatch.setattr(series_codec, "parse", block)
    with ThreadPoolExecutor(max_workers=3) as pool:
        first = pool.submit(call, service, spec, reviewed=proof)
        try:
            assert started.wait(10)
            assert service.analysis_lock.locked()
            another = pool.submit(call, service, spec)
            writer = pool.submit(project, service)
            assert writer.result(5)
            assert not another.done()
        finally:
            release.set()
        assert first.result(8)["preview"] == another.result(8)["preview"]


def test_cli_real_ledger_evidence_replays_every_choice_and_rejects_changes(online):
    home = online.home
    spec = design([load(home, data, f"组{i}", fmt) for i, (data, fmt, _) in enumerate(INPUTS)])
    chosen = home.parent / "本机 & private-design.json"
    chosen.write_bytes(encode(spec))
    args = [ACTION, "--design", str(chosen)]
    first = command(home, *args)
    assert "result" not in first and b"private-design" not in encode(first)
    proof = first["preview"]["digest"]
    checked = command(home, *args, "--reviewed", proof)
    assert checked["result"]["common"] == [10, 11]
    assert [c["chosen"] for c in checked["result"]["cells"]] == [0, 5, 5, 5]
    path = home.parent / "private & 结果.json"
    verify = [ACTION, "--verify", str(path)]
    evidence = {k: checked[k] for k in ("preview", "result")}
    for raw in (encode(checked), encode(evidence)):
        path.write_bytes(raw)
        assert command(home, *verify) == dict(
            ok=True,
            verified=True,
            digest=proof,
            evidence=checked["result"]["evidence"],
            sources=4,
            common=2,
        )
        assert path.read_bytes() == raw
    assert (
        command(home, *verify, "--reviewed", proof, status=2)["error"]["code"] == "INVALID_REQUEST"
    )
    for name, change in [("chosen", 5), ("chosen", 0.0), ("tied", False), ("status", "NO_MEMBER")]:
        fake = deepcopy(evidence)
        fake["result"]["cells"][0][name] = change
        del fake["result"]["evidence"]
        fake["result"]["evidence"] = digest(fake)
        path.write_bytes(encode(fake))
        with patch.object(client, "call", wraps=client.call) as replay:
            with pytest.raises(Problem, match="SELECTION_CHANGED"):
                local(home, *verify)
            replay.assert_called_once_with(home, ACTION, dict(design=spec, reviewed=proof))
    with patch.object(client, "call", side_effect=AssertionError):
        path.write_bytes(encode(evidence))
        with pytest.raises(Problem, match="COHORT_CHANGED"):
            local(home, "series-cohort", "--verify", str(path))
        for bad in (
            b"[]",
            b"",
            b'{"ok":true,"ok":true}',
            b"[" * 5000,
            b"0" * (series_cli.MAX_COMPARISON + 1),
        ):
            path.write_bytes(bad)
            with pytest.raises(Problem, match="SELECTION_CHANGED|FILE_LIMIT"):
                local(home, *verify)
