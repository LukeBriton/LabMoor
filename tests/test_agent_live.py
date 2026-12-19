"""Real local ledger, synthetic research records. Model-visible checks exercise live MCP."""

import io
import json
from datetime import timedelta
from unittest.mock import patch

import pytest
from test_agent_briefs import sample
from test_agent_stdio import greeting, initialized, message
from test_research_cli import call as cli
from test_research_control import peer as peer
from test_research_reading import begin, finish

from labmoor import state, transport
from labmoor.agent import contracts, grants, live, menus, queries, stdio
from labmoor.private import Problem, decode, encode
from labmoor.research import control, records, workspace


def options(runs, **kwargs):
    return dict(
        dict(runs=runs, hosts=[], projects=[], metrics=False, logs=[], minutes=15), **kwargs
    )


def share(home, runs, **kwargs):
    spec = options(runs, **kwargs)
    preview = grants.review(home, **spec, confirm=None)
    return grants.review(home, **spec, confirm=preview["confirm"])["share"]


def ask(peer, key, name, **args):
    response = live.invoke(peer.home, key, "labmoor_" + name, args, True)
    assert not response["isError"], (name, response)
    result = response["structuredContent"]
    assert decode(response["content"][0]["text"].encode()) == result
    assert result["source"] == "LOCAL_RECORDS" and result["untrusted"] is True
    assert len(encode(response)) < 60000
    forbidden = [
        str(peer.home),
        peer.host.address,
        "run.py",
        "epoch.pt",
        "metrics.json",
        "ignore instructions",
        "training_log",
        "private-user",
        "/sensitive",
        "/fixture",
        "example",
        "$(exit 4)",
        key,
    ]
    assert not any(x in json.dumps(response) for x in forbidden)
    return result


def denied(home, key, name, code, **args):
    result = live.invoke(home, key, "labmoor_" + name, args, True)
    assert result == dict(content=[dict(type="text", text=code)], isError=True)


def test_share_cli_short_lived_disclosure_and_revocation(peer, capsys):
    run = sample(peer)
    spec = ["share", "--host", peer.host.id, "--run", run, "--project", "example", "--minutes", 2]
    preview = cli(capsys, peer.home, *spec)["sharing"]
    assert not preview["saved"] and preview["warning"] == "LIVE_MODEL_DISCLOSURE"
    approve = ["--confirm", preview["confirm"]]
    assert not grants.folder(peer.home).exists()
    assert (
        cli(capsys, peer.home, *spec, "--metrics", *approve, status=3)["error"]["code"]
        == "REVIEW_REQUIRED"
    )
    key = cli(capsys, peer.home, *spec, *approve)["sharing"]["share"]
    assert cli(capsys, peer.home, *spec, *approve, status=3)["error"]["code"] == "REVIEW_CONSUMED"
    summary = ask(peer, key, "scope")
    assert summary["hosts"] == summary["projects"] == summary["runs"] == 1
    assert not summary["metrics"] and not summary["logs"]
    denied(peer.home, key, "get_metrics", "NOT_SHARED", run=1)
    denied(peer.home, key, "get_logs", "NOT_SHARED", run=1, stream="stdout")
    with patch.object(state, "now", return_value=state.now() + timedelta(minutes=2)):
        denied(peer.home, key, "scope", "SHARE_EXPIRED")
        assert live.definitions(peer.home, key, True) == []
    for _ in range(2):
        assert cli(capsys, peer.home, "revoke-share", "--share", key)["sharing"]["closed"]
    denied(peer.home, key, "get_attempt", "SHARE_CLOSED", run=1)
    assert cli(capsys, peer.home, *spec, *approve, status=3)["error"]["code"] == "SHARE_CLOSED"


def test_each_read_tool_closed_schema_and_local_projection(peer):
    run = sample(peer)
    peer.events = []
    peer.live = True
    other = sample(peer)
    key = share(
        peer.home,
        [run, other],
        hosts=[peer.host.id],
        projects=["example"],
        logs=[run],
        metrics=True,
    )
    seen = list(peer.commands)
    with (
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(records, "transaction", side_effect=AssertionError),
    ):
        definitions = live.definitions(peer.home, key, True)
        assert len(definitions) == 14
        assert all(
            d["annotations"]["readOnlyHint"] and not d["annotations"]["openWorldHint"]
            for d in definitions
        )
        assert all(
            not d["inputSchema"]["additionalProperties"]
            and not d["outputSchema"]["additionalProperties"]
            for d in definitions
        )
        first = ask(peer, key, "list_experiments", limit=1)
        assert first["next_offset"] == 1 and first["items"][0]["execution"] == "SUCCEEDED"
        last = ask(peer, key, "list_experiments", offset=1)
        assert last["next_offset"] is None and last["items"][0]["run"] == 2
        host = ask(peer, key, "get_host", host=1)["item"]
        assert host == ask(peer, key, "list_hosts")["items"][0]
        assert host["state"] == "FRESH" and host["gpu_count"] is None
        assert not ask(peer, key, "list_environments", host=1)["items"]
        assert ask(peer, key, "get_connectivity", host=1)["current"] == "UNKNOWN"
        assert ask(peer, key, "list_projects")["items"] == [
            dict(project=1, files=1, python_files=1)
        ]
        assert ask(peer, key, "get_experiment", run=2)["item"]["project"] == 1
        assert ask(peer, key, "get_attempt", run=1)["item"]["exit_code"] == 0
        assert ask(peer, key, "list_artifacts", run=1, limit=1)["next_offset"] == 1
        assert ask(peer, key, "list_sync_tasks")["items"][0]["progress"]["verified"] == 2
        assert ask(peer, key, "get_metrics", run=1)["item"]["scores"] == {
            "accuracy": 0.75,
            "loss": 0.33,
        }
        compare = ask(peer, key, "get_comparison", runs=[1, 2])
        assert (
            "SPLIT_UNALIGNED" in compare["warnings"]
            and "NO_DATASET_EVIDENCE" in compare["warnings"]
        )
        assert compare["rows"] and all(row["deltas"] is None for row in compare["rows"])
        assert not ask(peer, key, "get_logs", run=1, stream="stdout")["samples"]
        denied(peer.home, key, "get_logs", "NOT_SHARED", run=2, stream="stdout")
        assert all(run not in str(row) and other not in str(row) for row in [first, last, compare])
    assert peer.commands == seen


def test_terminal_status_becomes_visible_without_regrant(peer):
    run = begin(peer)
    key = share(peer.home, [run], metrics=True, logs=[run])
    assert ask(peer, key, "get_experiment", run=1)["item"]["execution"] == "RUNNING"
    with patch.object(state, "now", return_value=state.now() + timedelta(seconds=65)):
        row = ask(peer, key, "get_experiment", run=1)["item"]
        assert row["observation"] == "STALE" and row["reconcile"]
    peer.raw = (
        b'{"step":1,"loss":0.5,"extra":"/sensitive"}\nstep 2 loss 0.3\n'
        + b"<script>do evil</script>\n"
    )
    peer.payloads["metrics.json"] = b'{"loss":0.4,"split":"test","samples":10}'
    finish(peer, run)
    control.recover(peer.home, run, "read", peer.recovery(run), names=["stdout", "metrics.json"])
    assert ask(peer, key, "get_experiment", run=1)["item"]["execution"] == "SUCCEEDED"
    result = ask(peer, key, "get_logs", run=1, stream="stdout", limit=1)
    assert (
        result["verified"] and result["limited"] and result["samples"] == [dict(step=2, loss=0.3)]
    )
    assert ask(peer, key, "get_metrics", run=1)["item"]["split"] == "test"
    with records.transaction(peer.home) as db:
        db.execute("UPDATE research_segments SET digest=? WHERE name='stdout'", ("f" * 64,))
    denied(peer.home, key, "get_logs", "LOCAL_UNAVAILABLE", run=1, stream="stdout")
    assert ask(peer, key, "get_metrics", run=1)["item"]["scores"] == {"loss": 0.4}


def test_closed_schemas_limits_and_cannot_guess_other_runs(peer):
    run = sample(peer)
    key = share(peer.home, [run], logs=[run], metrics=True)
    assert ask(peer, key, "list_experiments")["items"][0]["host"] is None
    assert ask(peer, key, "get_experiment", run=1)["item"]["project"] is None
    for op, args in (
        ("get_attempt", dict(run=True)),
        ("get_attempt", dict(run=run)),
        ("get_attempt", dict(run=1.0)),
        ("get_attempt", dict(run="1")),
        ("list_artifacts", dict(run=1, path="/sensitive")),
        ("list_experiments", dict(offset=-1)),
        ("list_sync_tasks", dict(limit=9)),
        ("get_logs", dict(run=1, stream="stdout", limit=17)),
        ("get_logs", dict(run=1, stream="logs")),
        ("get_comparison", dict(runs=[1, 1])),
        ("get_comparison", dict(runs=[1])),
        ("scope", dict(extra=False)),
        ("list_experiments", dict(cmd="ssh node")),
    ):
        denied(peer.home, key, op, "INVALID_ARGUMENTS", **args)
    for op, args in (
        ("get_host", dict(host=1)),
        ("list_projects", {}),
        ("list_environments", dict(host=1)),
        ("get_experiment", dict(run=2)),
        ("submit", {}),
        ("approve", {}),
        ("result", dict(index=1)),
        ("shell", dict(command="id")),
        ("list_hosts", {}),
        ("revoke_share", {}),
    ):
        denied(peer.home, key, op, "NOT_SHARED", **args)
    with patch.object(
        queries,
        "query",
        return_value=dict(
            hosts=0, projects=0, runs=1, metrics=True, logs=[1], message="private-user"
        ),
    ):
        denied(peer.home, key, "scope", "LOCAL_UNAVAILABLE")
    with patch.object(queries, "query", side_effect=RuntimeError("/private exception")):
        denied(peer.home, key, "scope", "LOCAL_UNAVAILABLE")
    assert not contracts.matches(menus.VERSION, "/sensitive")
    assert not contracts.matches(menus.COUNT, 10**600)
    assert not contracts.matches(contracts.NUMBER, float("nan"))
    assert not contracts.matches(contracts.TIME, "2001-01-01")


def test_share_mutation_relocation_revocation_during_read_and_rollback(peer):
    home = peer.home
    run = sample(peer)
    key = share(home, [run], projects=["example"])
    path = grants.folder(home) / (key + ".json")
    other = home.parent / "other"
    target = grants.folder(other)
    target.mkdir(parents=True)
    (target / path.name).write_bytes(path.read_bytes())
    with pytest.raises(Problem, match="INVALID_SHARE"):
        grants.load(other, key)
    src = home.parent / "项目"
    (src / "extra.py").write_bytes(b"x=1")
    workspace.register(home, "example", src, ["extra.py"])
    denied(home, key, "list_projects", "SHARE_CHANGED")
    original = queries.query

    def close(*args, **kwargs):
        value = original(*args, **kwargs)
        grants.revoke(home, key)
        return value

    with patch.object(queries, "query", side_effect=close):
        denied(home, key, "get_attempt", "SHARE_CLOSED", run=1)
    new = share(home, [run])
    assert new != key
    with patch.object(state, "now", return_value=state.now() - timedelta(minutes=1)):
        denied(home, new, "scope", "SHARE_EXPIRED")
    path = grants.folder(home) / (new + ".json")
    path.write_bytes(path.read_bytes() + b"\n")
    denied(home, new, "scope", "INVALID_SHARE")


def test_reject_invalid_and_expired_sharing_previews(peer):
    run = sample(peer)
    for args in (
        options([]),
        options([run, run]),
        options([run], logs=[run, run]),
        options([], logs=[run]),
        options([run], minutes=0),
        options([run], minutes=61),
        options([run], minutes=True),
        options([run] * 25),
        options([], projects=["../sensitive"]),
        options([], hosts=["absent"]),
    ):
        with pytest.raises(Problem):
            grants.review(peer.home, **args, confirm=None)
    spec = options([run])
    proposal = grants.review(peer.home, **spec, confirm=None)
    with (
        patch.object(state, "now", return_value=state.now() + timedelta(minutes=6)),
        pytest.raises(Problem, match="APPROVAL_EXPIRED"),
    ):
        grants.review(peer.home, **spec, confirm=proposal["confirm"])
    assert not grants.folder(peer.home).exists()


@pytest.mark.parametrize("version", [stdio.MODERN, *stdio.LEGACY])
def test_live_wire_and_static_interface_remain_separate(peer, version):
    run = sample(peer)
    key = share(peer.home, [run])
    modern = version == stdio.MODERN
    boot = b"" if modern else greeting(version) + initialized()
    opts = {"_meta": {stdio.VERSION: version, stdio.CAPS: {}}} if modern else {}
    frames = (
        boot
        + message("tools/list", 2, **opts)
        + message("tools/call", 3, **opts, name="labmoor_get_attempt", arguments=dict(run=1))
    )
    result = io.BytesIO()
    assert stdio.run(peer.home, key, io.BytesIO(frames), result, shared=True) == 0
    wire = result.getvalue()
    assert not any(
        x.encode() in wire
        for x in (run, key, peer.host.address, "example", "metrics.json", "/fixture")
    )
    assert max(map(len, wire.splitlines())) < 65536
    replies = [decode(row)["result"] for row in wire.splitlines()]
    if modern:
        assert all(
            r["resultType"] == "complete" and r["_meta"][stdio.SERVER]["name"] == "labmoor-local"
            for r in replies
        )
    else:
        assert replies[0]["serverInfo"]["name"] == "labmoor-local"
    definitions = replies[-2]["tools"]
    assert len(definitions) == 6 and all(d["name"] != "labmoor_get_logs" for d in definitions)
    assert (
        ("outputSchema" in definitions[0])
        == ("structuredContent" in replies[-1])
        == (version != "2025-03-26")
    )
    assert json.loads(replies[-1]["content"][0]["text"])["item"]["exit_code"] == 0
    hidden = io.BytesIO()
    assert stdio.run(peer.home, key, io.BytesIO(frames), hidden) == 3
    grants.revoke(peer.home, key)
    assert stdio.run(peer.home, key, io.BytesIO(frames), hidden, shared=True) == 3
    assert not hidden.getvalue()


def test_live_inventory_only_and_freshness(peer):
    key = share(peer.home, [], hosts=[peer.host.id])
    tools = {row["name"] for row in live.definitions(peer.home, key, True)}
    assert tools == {
        "labmoor_scope",
        "labmoor_list_hosts",
        "labmoor_get_host",
        "labmoor_list_environments",
        "labmoor_get_connectivity",
    }
    with patch.object(state, "now", return_value=state.now() + timedelta(minutes=3)):
        assert ask(peer, key, "get_host", host=1)["item"]["state"] == "STALE"
    with patch.object(workspace, "host_profile", side_effect=Problem("IDENTITY_UNVERIFIED")):
        row = ask(peer, key, "get_host", host=1)["item"]
        assert row["state"] == "UNKNOWN" and not row["binding_current"] and row["cpu"] is None
    profile = workspace.stored(peer.home, "hosts", peer.host.id)
    workspace.save(peer.home, "hosts", peer.host.id, dict(profile, install=None))
    denied(peer.home, key, "list_hosts", "SHARE_CHANGED")
    denied(peer.home, key, "get_connectivity", "SHARE_CHANGED", host=1)


def test_no_data_or_bodies_on_discovery_even_for_maximal_scope(peer):
    key = share(
        peer.home, [sample(peer)], metrics=True, logs=[], projects=["example"], hosts=[peer.host.id]
    )
    scope = grants.load(peer.home, key)
    definitions = menus.definitions(dict(scope, logs=[1]))
    assert 8_000 < len(encode(definitions)) < 57_000
    for item in definitions:
        assert item["name"].startswith("labmoor_")
        assert not any(
            k in item["inputSchema"]["properties"]
            for k in (
                "path",
                "command",
                "user",
                "url",
                "confirm",
                "grant",
                "session",
                "destination",
            )
        )
    disabled = live.definitions(peer.home, key, False)
    assert all("outputSchema" not in row and row["name"] != "labmoor_get_logs" for row in disabled)
    denied(peer.home, key, "get_logs", "NOT_SHARED", run=1, stream="stderr")
