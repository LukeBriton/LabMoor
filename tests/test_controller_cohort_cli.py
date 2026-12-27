"""Operator CLI for seed and fold comparisons. Paths never leave the local process."""

import json
from unittest.mock import patch

import pytest
from test_controller_alignment_cli import load
from test_controller_lifecycle import command
from test_controller_lifecycle import online as online
from test_controller_series_cli import local

from labmoor.controller import client, identity, series_cli
from labmoor.private import Problem, digest, encode


def design():
    return dict(
        axis="fold",
        split="val",
        metric="f1",
        step=2,
        groups=[
            dict(
                label=label,
                members=[dict(id=identity.new_id(), segment=0, unit=i) for i in (5, 1, 2)],
            )
            for label in ("基准", "复验")
        ],
    )


def test_roundtrip_review_and_reassignment_in_real_service(online):
    home = online.home
    plan = design()
    for group, scores in zip(plan["groups"], (("0.5", "0.75", ""), ("0.75", "0.25", "0.9"))):
        for member, score in zip(group["members"], scores):
            data = f"step,split,f1,samples\n2,val,{score},{member['unit']}\n".encode()
            member["id"] = load(home, data, group["label"] + str(member["unit"]))
    chosen = home.parent / "private-source 折 & 5.json"
    chosen.write_text(json.dumps(plan, indent=2, ensure_ascii=False), encoding="utf-8")
    args = ["series-cohort", "--design", str(chosen)]
    first = command(home, *args)
    assert "result" not in first and "private-source" not in str(first)
    preview = first["preview"]
    assert preview["design"] == plan and preview["units"] == [1, 2, 5]
    assert "value" not in str(preview) and len(preview["sources"]) == 6
    proof = preview["digest"]
    assert digest({k: v for k, v in preview.items() if k != "digest"}) == proof
    reviewed = [*args, "--reviewed", proof]
    reply = command(home, *reviewed)
    assert reply["preview"] == preview
    result = reply["result"]
    assert result["verdict"] == "RANKED" and result["common"] == [1, 5]
    assert result["excluded"] == [2]
    assert result["groups"][0]["rank"] == 1
    assert result["groups"][1]["delta_mean"] == -0.125
    assert result["groups"][1]["wins"] == result["groups"][1]["losses"] == 1
    assert result["cells"][1]["status"] == "NO_VALUE"
    assert result["cells"][1]["line"] == 2 and result["cells"][1]["value"] is None
    assert result == client.call(home, "series-cohort", dict(design=plan, reviewed=proof))["result"]
    expected = dict(preview=preview, result={k: v for k, v in result.items() if k != "evidence"})
    assert digest(expected) == result["evidence"]
    evidence = home.parent / "private-source 回放 & 5.json"
    verify = ["series-cohort", "--verify", str(evidence)]
    gui = dict(preview=preview, result=result)
    for download in (gui, reply):
        data = encode(download) + b"\n"
        evidence.write_bytes(data)
        assert command(home, *verify) == dict(
            ok=True, verified=True, digest=proof, evidence=result["evidence"], sources=6, common=2
        )
        assert evidence.read_bytes() == data
    # Even an internally consistent alternative ranking or JSON type must fail replay.
    for field, replacement in [("rank", 2), ("rank", 1.0), ("rank", True), ("mean", 0.0)]:
        other = json.loads(encode(gui))
        del other["result"]["evidence"]
        other["result"]["groups"][0][field] = replacement
        other["result"]["evidence"] = digest(other)
        evidence.write_bytes(encode(other))
        with patch.object(client, "call", wraps=client.call) as replay:
            with pytest.raises(Problem, match="COHORT_CHANGED"):
                local(home, *verify)
            replay.assert_called_once_with(home, "series-cohort", dict(design=plan, reviewed=proof))
    assert (
        command(home, *verify, "--reviewed", proof, status=2)["error"]["code"] == "INVALID_REQUEST"
    )
    both = command(home, *verify, "--design", str(chosen), status=2)
    assert both["error"]["code"] == "INVALID_ARGUMENTS"
    # A valid design is still a different question when the user swaps two fold assignments.
    a, b, _ = plan["groups"][1]["members"]
    a["unit"], b["unit"] = b["unit"], a["unit"]
    chosen.write_bytes(encode(plan))
    reply = command(home, *reviewed, status=3)
    assert reply["error"]["code"] == "COHORT_REVIEW_REQUIRED" and "result" not in reply
    for flag in ("--file", "--grant", "--project", "--request", "--export"):
        assert (
            command(home, *args, flag, "hidden", status=2)["error"]["code"] == "INVALID_ARGUMENTS"
        )


@pytest.mark.parametrize(
    "raw",
    [
        b"{",
        b"\xff",
        b"[]",
        b'{"step":1,"step":1}',
        b'{"x":NaN}',
        b'{"x":Infinity}',
        b"[" * 2000 + b"]" * 2000,
        b" " * (series_cli.MAX_DESIGN + 1),
        encode(dict(design(), path="private-source")),
        encode(dict(design(), step=True)),
    ],
)
def test_malformed_or_extra_data_never_leaves_the_cli(tmp_path, raw):
    path = tmp_path / "private-source.json"
    path.write_bytes(raw)
    with patch.object(client, "call", side_effect=AssertionError):
        with pytest.raises(Problem, match="FILE_LIMIT|INVALID_REQUEST"):
            local(tmp_path / "home", "series-cohort", "--design", str(path))


def test_strict_design_and_reviewed_digest_before_transport(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    out = tmp_path / "折号.json"
    plan = design()
    data = encode(plan)
    bad_group = data.replace(b'"segment":0', b'"segment":0,"segment":0', 1)
    args = ["series-cohort", "--design", str(out)]
    with patch.object(client, "call", side_effect=AssertionError):
        out.write_bytes(bad_group)
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            local(home, *args)
        out.write_bytes(data)
        for token in ("", "a" * 63, "G" * 64, "1" * 64 + "\n", "2" * 65):
            with pytest.raises(Problem, match="INVALID_REQUEST"):
                local(home, *args, "--reviewed", token)
        internal = home / "internal.json"
        internal.write_bytes(data)
        with pytest.raises(Problem, match="UNSAFE_PATH"):
            local(home, "series-cohort", "--design", str(internal))
    out.write_bytes(data.ljust(series_cli.MAX_DESIGN))
    with patch.object(client, "call", return_value={}) as call:
        local(home, *args)
        call.assert_called_once_with(home, "series-cohort", dict(design=plan))
    assert out.read_bytes() == data.ljust(series_cli.MAX_DESIGN)


@pytest.mark.parametrize(
    "raw",
    [
        b'{"preview":{},"result":{}}',
        b'{"preview":{},"result":[],"ok":true}',
        b'{"ok":false,"error":{"code":"not-for-service"}}',
        b'{"preview":{},"preview":{},"result":{}}',
        b'{"preview":{"design":[]},"result":{},"ok":1}',
        b'{"preview":{},"result":{"value":NaN}}',
        b'{"preview":{},"result":{},"file":"private-source"}',
        b" " * (series_cli.MAX_COMPARISON + 1),
        b"\xff",
        b"[" * 1500 + b"]" * 1500,
        encode(design()),
    ],
)
def test_invalid_download_never_sent_to_controller(tmp_path, raw):
    path = tmp_path / "private-source.json"
    path.write_bytes(raw)
    with patch.object(client, "call", side_effect=AssertionError):
        with pytest.raises(Problem, match="COHORT_CHANGED|FILE_LIMIT"):
            local(tmp_path / "home", "series-cohort", "--verify", str(path))
    assert path.read_bytes() == raw
