"""Exact byte counts on synthetic checkpoints. The only SSH peer is a test double."""

import io
import json
from unittest.mock import patch

import pytest
from test_agent_live import share
from test_agent_stdio import greeting, initialized, message
from test_research_cli import call as cli
from test_research_control import peer as peer
from test_research_reading import begin, finish
from test_workbench_http import action, auth, call
from test_workbench_http import live as browser

from labmoor import transport
from labmoor.agent import contracts, live, menus, stdio
from labmoor.research import control, evidence, object_reader, views
from labmoor.workbench import server


def index(peer, size, count=1):
    names = ["epoch.pt", *[f"stage{i}.pt" for i in range(1, count)]]
    peer.input["checkpoints"] = names
    run = begin(peer)
    finish(peer, run, notify=False)
    data = peer.events.pop()["data"]
    checkpoint = data["files"].pop()
    data["files"].extend(dict(checkpoint, bytes=size, name=name) for name in names)
    peer.events.append(evidence.event(peer.ref, peer.events, "exited", data))
    control.recover(peer.home, run, "status", peer.recovery(run))
    return run


def projected(value):
    return value if value < 2**53 else str(value)


@pytest.mark.parametrize(
    "size,count",
    [
        (object_reader.LIMIT + 1, 1),
        (2**53 - 19, 1),  # Three six-byte files push the sum to the last safe integer.
        (2**53 - 1, 1),
        (2**53, 1),
        (2**53 + 1, 1),
        (2**63 - 1, 8),
    ],
)
def test_cli_and_live_wire_keep_one_oversized_index_from_hiding_page(peer, capsys, size, count):
    run = index(peer, size, count)
    pending = size * count + len(peer.raw) * 3
    with patch.object(transport, "_run", side_effect=AssertionError):
        files = cli(capsys, peer.home, "files", "--run", run)["files"]
        assert files["totals"]["pending_bytes"] == pending
        checkpoints = [f for f in files["items"] if f["kind"] == "checkpoint"]
        assert len(checkpoints) == count
        assert all(f["bytes"] == size and not f["can_download"] for f in checkpoints)
        budget = cli(capsys, peer.home, "storage-budget", "--host", peer.host.id)["budget"]
        assert budget["charged_bytes"] == views.index(peer.home)["nodes"][0]["budget"]["storage"]
        key = share(peer.home, [run])
        menu = {d["name"]: d["outputSchema"] for d in live.definitions(peer.home, key, True)}
        for version in (stdio.MODERN, *stdio.LEGACY):
            modern = version == stdio.MODERN
            opts = {"_meta": {stdio.VERSION: version, stdio.CAPS: {}}} if modern else {}
            frames = b"" if modern else greeting(version) + initialized()
            calls = [("labmoor_list_artifacts", dict(run=1)), ("labmoor_list_sync_tasks", {})]
            for number, (name, args) in enumerate(calls, 2):
                frames += message("tools/call", number, **opts, name=name, arguments=args)
            stream = io.BytesIO()
            assert stdio.run(peer.home, key, io.BytesIO(frames), stream, shared=True) == 0
            raw = stream.getvalue()
            assert not any(x.encode() in raw for x in (run, key, peer.host.address, "epoch.pt"))
            pages = []
            for line, (name, _) in zip(raw.splitlines()[-2:], calls, strict=True):
                row = json.loads(line)["result"]
                assert not row["isError"]
                result = json.loads(row["content"][0]["text"])
                assert row.get("structuredContent", result) == result
                assert contracts.matches(menu[name], result)
                pages.append(result["items"])
            objects, tasks = pages
            assert [f["bytes"] for f in objects] == [len(peer.raw)] * 3 + [projected(size)]
            assert objects[-1]["state"] == "INDEXED" and not objects[-1]["verified"]
            assert tasks[0]["progress"]["pending_bytes"] == projected(pending)
            assert tasks[0]["progress"]["indexed"] == count


@pytest.mark.parametrize("value", ["01", "9e18", "1" * 21, "9" * 16 + "\n", "-1", "０" * 16])
def test_decimal_byte_schemas_are_bounded(value):
    assert not contracts.matches(menus.OBJECT["properties"]["bytes"], value)
    assert not contracts.matches(menus.COUNTS["properties"]["pending_bytes"], value)


@pytest.mark.parametrize("size", [2**53 - 1, 2**53 + 1, 2**63 - 1])
def test_browser_projects_counts_before_json_and_locates_exact_checkpoint(peer, size):
    run = index(peer, size)
    with patch.object(transport, "_run", side_effect=AssertionError), browser(peer.home) as app:
        key = auth(app)
        snapshot = action(app, key, "index")
        pending = str(size + 3 * len(peer.raw))
        assert snapshot["sync"]["pending_bytes"] == pending
        assert snapshot["project_groups"][0]["sync"]["pending_bytes"] == pending
        assert snapshot["runs"][0]["sync"]["pending_bytes"] == pending
        budget = snapshot["nodes"][0]["budget"]
        current = views.index(peer.home)["nodes"][0]["budget"]
        assert budget["storage"] == str(current["storage"])
        assert budget["remaining"] == current["remaining"] == 0
        for name in ("base_shortfall_bytes", "over_limit_bytes"):
            assert budget[name] == projected(current[name])
        assert budget["breakdown"]["estimated"]["bytes"] == str(
            current["breakdown"]["estimated"]["bytes"]
        )
        listing = action(app, key, "sync-list", mode="checkpoint", page=0, run=run)
        assert listing["totals"]["pending_bytes"] == pending
        item = listing["items"][0]
        assert item["bytes"] == item["pending"] == projected(size)
        assert item["can_locate"] and not item["can_download"]
        data = action(app, key, "detail", run=run)
        checkpoint = next(f for f in data["files"] if f["kind"] == "checkpoint")
        assert checkpoint["bytes"] == projected(size)
        args = dict(
            run=run,
            attempt=data["attempt"],
            submission=data["submission"],
            name=checkpoint["name"],
            identity=checkpoint["identity"],
            bytes=checkpoint["bytes"],
        )
        for value in (
            size - 1,
            str(size - 1),
            str(2**53 - 1),
            "0" + str(size),
            str(2**63),
            "9" * 200,
            "1e16",
            True,
            1.0,
        ):
            request = dict(action="locate", args=dict(args, bytes=value))
            status, body = call(app, bearer=key, body=request)
            assert status == 400 and body["error"] == "CHECKPOINT_CHANGED"
        assert not (peer.home / "research" / "locations").exists()
        located = action(app, key, "locate", **args)
        record = json.loads((peer.home / located["record"]).read_bytes())
        assert record["files"][-1]["bytes"] == size


def test_browser_byte_fields_preserve_measurements_and_unrelated_numbers():
    large = 2**74
    metrics = dict(
        bytes=large,
        storage=large,
        pending=large,
        samples=large,
        limit=3,
        remaining=0,
        attempts=1,
        deployments=1,
        pending_bytes=large,
        verified_bytes=0,
    )
    source = dict(
        measurements=[metrics],
        storage=dict(free_bytes=large, filesystem="xfs"),
        choices=[dict(budget=dict(storage=large, shortfall=large, limit=12, remaining=0))],
    )
    data = server._browser_counts(source)
    assert data["measurements"] == [metrics]
    assert data["storage"]["free_bytes"] == str(large)
    assert data["choices"][0]["budget"] == dict(
        storage=str(large), shortfall=str(large), limit=12, remaining=0
    )
    assert source["storage"]["free_bytes"] == large
