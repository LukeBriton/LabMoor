"""Only explicit operator decisions can send a selected file to the local controller."""

import argparse
import base64
import os
from unittest.mock import patch

import pytest
from test_controller_lifecycle import command, wait_for
from test_controller_lifecycle import online as online

from labmoor.controller import client, identity, series_cli
from labmoor.private import Problem, digest, encode
from labmoor.snapshot import policy

CSV = b"step,split,loss,accuracy\r\n1,val,0.50,\n7,val,0.25,0.75"
LABEL = "资料 A"


def prepare(path, raw=CSV):
    path.write_bytes(raw)
    return ["series-import", "--file", str(path), "--label", LABEL, "--format", "csv"]


def local(home, *flags):
    parser = argparse.ArgumentParser()
    series_cli.register(parser.add_subparsers(dest="operation", required=True))
    return series_cli.execute(home, parser.parse_args(flags))


def accept(data, request=None):
    return ["--accept", policy.hash_bytes(data), "--request", request or identity.new_id()]


def many():
    return b"step,split,loss\r\n" + b"".join(f"{i},val,0.5\r\n".encode() for i in range(6000))


def test_preview_never_contacts_service_or_creates_a_root(tmp_path):
    home = tmp_path / "uninitialized"
    file = tmp_path / "chosen 资料 &.csv"
    args = prepare(file)
    external = command(home, *args)
    assert external["ok"]
    invalid = command(home, *args, "--format", "unknown", status=2)
    assert invalid["error"]["code"] == "INVALID_ARGUMENTS" and b"chosen" not in encode(invalid)
    with patch.object(client, "call", side_effect=AssertionError):
        preview = local(home, *args)["preview"]
        assert external["preview"] == preview
        assert preview["size"] == len(CSV) and preview["sha256"] == policy.hash_bytes(CSV)
        assert preview["summary"]["groups"][0]["metrics"]["accuracy"]["missing"] == 1
        assert preview["retains_source"] and preview["retains_received_on_cancel"]
        assert b"chosen" not in encode(preview) and b"0.50" not in encode(preview)
        assert not home.exists()
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            local(home, *args, "--accept", preview["sha256"])
        with pytest.raises(Problem, match="INVALID_REQUEST"):
            local(home, *args, *accept(CSV), "--max-parts", "0")
        with pytest.raises(Problem, match="INVALID_NAME"):
            local(home, *args, "--label", "bad/name")
        file.write_bytes(CSV.replace(b"0.50", b"0.51"))
        with pytest.raises(Problem, match="SERIES_DIGEST"):
            local(home, *args, *accept(CSV))
        file.write_bytes(b"A" * (1024 * 1024 + 1))
        with pytest.raises(Problem, match="SERIES_LIMIT"):
            local(home, *args)
        file.write_bytes(b"step,split,loss\n0,val,NaN")
        with pytest.raises(Problem, match="SERIES_NUMBER"):
            local(home, *args)
    assert not home.exists()


def test_selection_rejects_file_aliases_and_control_roots(tmp_path):
    home = tmp_path / "controller"
    home.mkdir()
    file = tmp_path / "one.csv"
    args = prepare(file)
    (tmp_path / "alias.csv").hardlink_to(file)
    with patch.object(client, "call", side_effect=AssertionError):
        with pytest.raises(Problem, match="UNSAFE_PATH"):
            local(home, *args)
        with pytest.raises(Problem, match="UNSAFE_PATH"):
            local(home, *prepare(home / "inside.csv"))
        with (
            patch.object(policy, "tree", side_effect=AssertionError),
            pytest.raises(Problem, match="NONLOCAL_PATH"),
        ):
            local(home, *args, "--file", "//forbidden.invalid/data/metrics.csv")
        with pytest.raises(Problem, match="UNSAFE_PATH"):
            local(home, "series-export", "--series", "0" * 32, "--out", str(home / "x"))


def test_nonfinal_parts_end_on_a_complete_line_even_when_crlf_splits():
    for first in (48129, 49151, 49152):
        data = b"A" * (first - 1) + b"\n" + b"x" * 1022 + b"\r\n" + b"last"
        if first == 49151:
            data = data[:first] + b"\r\n" + b"last"
        assert series_cli._part(data, 0) == data[:first]
        assert series_cli._part(data, first) == data[first:]
    with pytest.raises(Problem, match="SERIES_CHANGED"):
        series_cli._part(data, 1)


def test_create_timeout_checks_membership_before_any_append(online):
    home = online.home
    args = prepare(home.parent / "lost create.csv") + accept(CSV)
    call, names = client.call, []

    def lost(root, action, params):
        names.append(action)
        result = call(root, action, params)
        if action == "series-create":
            raise Problem("SERVICE_UNAVAILABLE", 4)
        return result

    with (
        patch.object(client, "call", side_effect=lost),
        pytest.raises(Problem, match="SERIES_CONFIRM_CREATE"),
    ):
        local(home, *args)
    assert names == ["series-create", "series-list"]
    (item,) = local(home, "series-list")["items"]
    assert item["received"] == 0 and item["state"] == "RECEIVING"
    # A deliberate retry of the same decision resolves the exact request, not a duplicate.
    retried = local(home, *args)
    assert retried["series"]["id"] == item["id"] and retried["parts"] == 1
    assert local(home, *args)["parts"] == 0


def test_pause_timeout_reports_only_observed_revision(online):
    home = online.home
    raw = many()
    args = prepare(home.parent / "measurements.csv", raw) + accept(raw)
    item = local(home, *args, "--max-parts", "1")["series"]
    decision = ["--series", item["id"], "--revision", "1", "--request", identity.new_id()]
    original, seen = client.call, []

    def lost(root, action, params):
        seen.append(action)
        if action == "series-pause":
            original(root, action, params)
            raise Problem("SERVICE_UNAVAILABLE", 4)
        if action == "series-resume":
            raise Problem("SERVICE_UNAVAILABLE", 4)
        return original(root, action, params)

    with patch.object(client, "call", side_effect=lost):
        paused = local(home, "series-pause", *decision)
        assert paused["series"]["revision"] == 2 and paused["reconciled"]
        assert paused["series"]["state"] == "PAUSED"
        with pytest.raises(Problem, match="SERIES_UNCONFIRMED"):
            local(home, "series-resume", *decision[:3], "2", "--request", identity.new_id())
    assert seen == ["series-pause", "series-info", "series-resume", "series-info"]


@pytest.mark.parametrize("committed", [False, True])
def test_lost_append_checks_cursor_once_and_never_blindly_resends(online, committed):
    home = online.home
    raw = many()
    request = identity.new_id()
    args = prepare(home.parent / "private-input.csv", raw) + accept(raw, request)
    original, messages = client.call, []

    def lost(root, action, params):
        messages.append((action, params))
        if action != "series-append":
            return original(root, action, params)
        if committed:
            original(root, action, params)
        raise Problem("SERVICE_UNAVAILABLE", 4)

    with patch.object(client, "call", side_effect=lost):
        if committed:
            reply = local(home, *args)
            assert reply["reconciled"] and reply["parts"] == 1
        else:
            with pytest.raises(Problem, match="SERIES_UNCONFIRMED"):
                local(home, *args)
    assert [name for name, _ in messages] == [
        "series-create",
        "series-info",
        "series-append",
        "series-info",
    ]
    payload = messages[2][1]
    key = payload["series"]
    assert payload["request"] == digest(["series-append", request, key, 0, 0])[:32]
    assert b"private-input" not in encode(messages)
    first = base64.b64decode(payload["data"])
    assert first.endswith(b"\r\n") and 48129 <= len(first) <= 49152
    assert first == raw[: len(first)]
    item = local(home, "series-info", "--series", key)["series"]
    assert item["received"] == (len(first) if committed else 0)
    assert local(home, *args, "--series", key)["series"]["received"] == len(raw)


def test_pause_resume_reselect_and_verified_cli_export(online):
    home = online.home
    raw = many()
    source, output = home.parent / "指标 & 1.csv", home.parent / "副本 & 2.csv"
    args = prepare(source, raw)
    preview = command(home, *args)["preview"]
    assert preview["summary"]["rows"] == 6000
    decision = args + accept(raw) + ["--max-parts", "1"]
    result = command(home, *decision)
    item = result["series"]
    key = item["id"]
    target = ["--series", key]
    assert result["parts"] == 1 and item["state"] == "RECEIVING"
    assert command(home, *decision)["series"] == item
    pause = ["series-pause", *target, "--revision", "1", "--request", identity.new_id()]
    paused = command(home, *pause)
    assert paused["series"]["state"] == "PAUSED" and command(home, *pause) == paused
    with pytest.raises(Problem, match="SERIES_CONFLICT"):
        local(home, *args, *target, *accept(raw))
    with pytest.raises(Problem, match="SERIES_NOT_READY"):
        local(home, "series-export", *target, "--out", str(output))
    assert not output.exists()
    resumed = local(
        home, "series-resume", *target, "--revision", "2", "--request", identity.new_id()
    )
    assert resumed["series"]["state"] == "RECEIVING"
    with pytest.raises(Problem, match="SERIES_CHANGED"):
        local(home, *args, *target, *accept(raw), "--label", "other")
    changed = raw.replace(b"0.5", b"0.7", 1)
    source.write_bytes(changed)
    with pytest.raises(Problem, match="SERIES_CHANGED"):
        local(home, *args, *target, *accept(changed))
    assert local(home, "series-info", *target)["series"]["received"] == item["received"]
    source.write_bytes(raw)
    assert command(home, *args, *target, *accept(raw))["series"]["state"] == "QUEUED"
    wait_for(lambda: local(home, "series-info", *target)["series"]["state"] == "READY")
    output_args = ["series-export", *target, "--out", str(output)]
    exported = command(home, *output_args)
    assert exported == dict(ok=True, size=len(raw), sha256=policy.hash_bytes(raw), verified=True)
    assert output.read_bytes() == raw
    if os.name != "nt":
        assert output.stat().st_mode & 0o077 == 0
    assert command(home, *output_args, status=3)["error"]["code"] == "OUTPUT_EXISTS"
    assert output.read_bytes() == raw


@pytest.mark.parametrize(
    "drift", ["raw", "checksum", "total", "offset", "next", "encoding", "race"]
)
def test_corrupt_export_or_occupied_destination_never_publishes(tmp_path, drift):
    home = tmp_path / "ctrl"
    key = identity.new_id()
    out = tmp_path / "result.csv"
    item = dict(id=key, size=len(CSV), sha256=policy.hash_bytes(CSV), state="READY")
    chunk = dict(
        offset=0, data=base64.b64encode(CSV).decode(), next=None, sha256=policy.hash_bytes(CSV)
    )
    if drift == "raw":
        chunk["data"] = base64.b64encode(CSV.upper()).decode()
    elif drift == "checksum":
        chunk["sha256"] = "0" * 64
    elif drift == "total":
        item["sha256"] = "0" * 64
    elif drift == "offset":
        chunk["offset"] = False
    elif drift == "next":
        chunk["next"] = len(CSV)
    elif drift == "encoding":
        chunk["data"] += "\n"

    def source(root, action, params):
        if action == "series-info":
            return dict(series=item)
        assert action == "series-source" and params == dict(series=key, offset=0)
        if drift == "race":
            out.write_bytes(b"preserve")
        return chunk

    code = "OUTPUT_EXISTS" if drift == "race" else "SERIES_DIGEST"
    with patch.object(client, "call", side_effect=source), pytest.raises(Problem, match=code):
        local(home, "series-export", "--series", key, "--out", str(out))
    assert list(tmp_path.iterdir()) == ([out] if drift == "race" else [])
    if drift == "race":
        assert out.read_bytes() == b"preserve"
