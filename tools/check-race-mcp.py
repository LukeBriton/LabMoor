"""Check one-search MCP grants against a disposable, single-worker synthetic controller.

Use python -I -B tools/check-race-mcp.py --source or --require-wheel. Optionally add
--codex EXE in wheel mode to test an isolated local app-server without a model turn.
No existing roots, operator profiles, training inputs or remote services are used.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import runpy
import secrets
import subprocess
import sys
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

HERE = Path(__file__).resolve().parent
COMMON = runpy.run_path(str(HERE / "check-controller-series.py"))
FORMAT = "race-observer-1"
SCHEMA = 8011
PREFIX = "labmoor_controller_"
TOOLS = ("health", "race_status", "race_curve")
PROJECT = "合成对照实验"
METRIC = "val_loss"
SEEDS = (11, 23)
RATES = (25, 180)
SAMPLE = dict(index=1, seed=SEEDS[0], rate=RATES[0])
Record = dict[str, Any]


class Case(Protocol):
    folder: Path
    home: Path
    entry: list[str]
    env: dict[str, str]
    stage: str

    def call(self, action: str, *args: object, error: str | None = None) -> Record: ...


class Peer(Protocol):
    forbidden: list[str]
    process: subprocess.Popen[bytes]

    def initialize(self, role: str) -> None: ...
    def rpc(self, method: str) -> Record: ...
    def invoke(self, action: str, **args: object) -> Record: ...
    def call(self, action: str, **args: object) -> Record: ...
    def close(self) -> None: ...


def canonical(data: object) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(data: object) -> str:
    return hashlib.sha256(canonical(data)).hexdigest()


@contextmanager
def serving(case: Case) -> Iterator[Record]:
    try:
        started = case.call("start")
        assert started["service"] == "ONLINE" and not started["already"]
        assert started["target"] == "local-cpu" and started["capacity"] == 1
        assert started["schema"] == SCHEMA and FORMAT in started["features"]
        yield started
    finally:
        stage = case.stage
        if (case.home / "runtime.json").exists():
            assert case.call("stop")["service"] == "STOPPED"
        case.stage = stage


def reference(race: Record) -> str:
    return digest([FORMAT, race["id"], race["digest"]])


def project(race: Record) -> Record:
    """Derive the complete public projection from the operator's independent detail."""
    rounds = []
    for stage in race["rounds"]:
        fields = "index epochs total finished completed_epochs".split()
        trials = [
            {k: trial[k] for k in ("seed", "rate", "state", "epoch", "value")}
            for trial in stage["trials"]
        ]
        decision = stage["decision"]
        assert decision.keys() == {"outcome", "direction", "groups", "selected"}
        assert all(
            row.keys() == {"rate", "n", "mean", "stdev", "rank"} for row in decision["groups"]
        )
        rounds.append(dict({k: stage[k] for k in fields}, trials=trials, decision=decision))
    result = dict(
        format=FORMAT,
        search_ref=reference(race),
        metric=race["metric"],
        goal=race["target"],
        state=race["state"],
        direction=race["preview"]["direction"],
        max_trials=race["max_trials"],
        max_work=race["max_work"],
        used_trials=race["used_trials"],
        used_work=race["used_work"],
        rounds=rounds,
    )
    return dict(result, evidence=digest(result))


def connect(case: Case, mcp: Record, stack: ExitStack, grant: Record, hidden: list[str]) -> Peer:
    peer: Peer = mcp["Session"](case.home, grant["id"], hidden, entry=case.entry)
    stack.callback(peer.close)
    peer.initialize(grant["role"])
    return peer


def envelope(peer: Peer, grant: Record, action: str, **args: object) -> Record:
    data = peer.call(action, **args)
    assert data.pop("source") == "LOCAL_RECORDS" and data.pop("untrusted") is True
    at, expires = data.pop("as_of"), data.pop("expires")
    assert expires == grant["expires"] and datetime.fromisoformat(at) < datetime.fromisoformat(
        expires
    )
    return data


def observer(peer: Peer, grant: Record, race: Record) -> None:
    import labmoor

    tools = peer.rpc("tools/list")["tools"]
    assert [tool["name"] for tool in tools] == [PREFIX + verb for verb in TOOLS]
    for item in tools:
        assert item["annotations"] == dict(
            readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
        )
        assert item["inputSchema"]["additionalProperties"] is False
    assert envelope(peer, grant, "health") == dict(
        api="controller/1",
        target="local-cpu",
        schema=SCHEMA,
        version=labmoor.__version__,
        role="race",
        search_ref=reference(race),
        metric=METRIC,
        goal=0,
    )
    assert canonical(envelope(peer, grant, "race_status")) == canonical(dict(search=project(race)))


def expect_denied(home: Path, grant: Record, action: str) -> None:
    from labmoor.controller import client
    from labmoor.private import Problem

    try:
        client.call(home, action, {}, grant=grant["id"])
    except Problem as exc:
        assert exc.code == "PERMISSION_DENIED"
    else:
        raise AssertionError("Signed grant scope expanded")


def issue(case: Case, race: Record, request: str) -> Record:
    key = race["id"]
    args = [
        "grant",
        "--role",
        "race",
        "--project",
        race["project"],
        "--seconds",
        600,
        "--request",
        request,
        "--race",
        key,
        "--digest",
    ]
    case.call(*args, "0" * 64, error="RACE_REVIEW_REQUIRED")
    receipt = case.call(*args, race["digest"])
    grant = receipt["grant"]
    assert grant == dict(
        id=grant["id"],
        project=race["project"],
        role="race",
        expires=grant["expires"],
        revoked=None,
        search=dict(race=key, digest=race["digest"]),
    )
    assert case.call(*args, race["digest"]) == receipt
    return dict(grant)


def prepare(case: Case) -> tuple[list[Record], list[Record]]:
    project = case.call("register", "--name", PROJECT)["project"]["id"]
    params = [
        "--project",
        project,
        "--seeds",
        *SEEDS,
        "--rates",
        *RATES,
        "--epochs",
        1,
        3,
        "--metric",
        METRIC,
        "--target",
        0,
    ]
    preview = case.call("race-preview", *params)["preview"]
    assert preview["digest"] == digest({k: v for k, v in preview.items() if k != "digest"})
    assert preview["max_trials"] == 6 and preview["max_work"] == 10
    start = ["race-start", *params, "--reviewed", preview["digest"]]
    races = []
    for _ in range(2):
        receipt = case.call(*start, "--request", secrets.token_hex(16))["race"]
        race = case.call("race", "--race", receipt["id"])["race"]
        assert race["preview"] == preview and race["state"] == "ACTIVE"
        assert race["digest"] == preview["digest"] and len(race["rounds"]) == 1
        assert race["used_trials"] == race["used_work"] == 4
        races.append(race)
    left, right = races
    assert left["id"] != right["id"] and reference(left) != reference(right)
    # Hold one trial in the second search so its first round stays open across backup.
    task = right["rounds"][0]["trials"][0]["id"]
    case.call("schedule", "--task", task, "--revision", 0, "--priority", 5, "--hold")
    old = left["rounds"][0]
    base = ["grant", "--project", project, "--seconds", 600, "--role"]
    watch = case.call(
        *base,
        "watch",
        "--plan",
        old["plan"],
        "--digest",
        old["digest"],
        "--metric",
        METRIC,
        "--threshold",
        0,
    )["grant"]
    read = case.call(*base, "read")["grant"]
    request = secrets.token_hex(16)
    first = issue(case, left, request)
    case.call(
        *base,
        "race",
        "--race",
        right["id"],
        "--digest",
        preview["digest"],
        "--request",
        request,
        error="REQUEST_CONFLICT",
    )
    second = issue(case, right, secrets.token_hex(16))
    grants = [first, second, watch, read]
    assert len({g["id"] for g in grants}) == 4
    assert case.call("grants")["grants"] == [second, first, read, watch]
    assert case.call("diagnostics")["diagnostics"]["active_grants"]["race"] == 2
    return races, grants


def boundaries(
    case: Case, mcp: Record, peers: list[Peer], grants: list[Record], races: list[Record]
) -> None:
    problem = mcp["problem"]
    for peer, grant, race in zip(peers[:2], grants[:2], races, strict=True):
        observer(peer, grant, race)
        assert envelope(peer, grant, "race_curve", **SAMPLE) == dict(
            curve=dict(search_ref=reference(race), metric=METRIC, **SAMPLE, points=[], next=None)
        )
        for name in (
            "projects",
            "plans",
            "tasks",
            "watch_status",
            "shared_summary",
            "events",
            "race_start",
            "race_close",
            "enqueue",
            "draft",
        ):
            problem(peer.invoke(name), "NOT_SHARED")
        expect_denied(case.home, grant, "tasks")
        problem(peer.invoke("race_status", race=race["id"]), "INVALID_ARGUMENTS")
        for invalid in (
            dict(index=0),
            dict(index=True),
            dict(limit=51),
            dict(after=-1),
            dict(metric="f1"),
            dict(search_ref=reference(race)),
        ):
            problem(peer.invoke("race_curve", **dict(SAMPLE, **invalid)), "INVALID_ARGUMENTS")
        for missing in (dict(index=2), dict(seed=44), dict(rate=174)):
            problem(peer.invoke("race_curve", **dict(SAMPLE, **missing)), "INVALID_REQUEST")
    for peer, grant in zip(peers[2:], grants[2:], strict=True):
        tools = peer.rpc("tools/list")["tools"]
        assert len(tools) == (3 if grant["role"] == "watch" else 7)
        assert not any("race" in item["name"] for item in tools)
        problem(peer.invoke("race_status"), "NOT_SHARED")
        problem(peer.invoke("race_curve", **SAMPLE), "NOT_SHARED")
        expect_denied(case.home, grant, "race-status")
    assert peers[2].call("watch_status")["watch"]["finished"] == 0
    assert len(peers[3].call("tasks")["items"]) == 8


def wait(case: Case, peers: list[Peer], grants: list[Record], races: list[Record]) -> None:
    assert case.call("resume")["mode"] == "RUNNING"
    case.stage = "live status"
    deadline = time.monotonic() + 90

    def current(index: int) -> Record:
        status = envelope(peers[index], grants[index], "race_status")
        assert set(status) == {"search"}
        search = status["search"]
        assert isinstance(search, dict) and search["search_ref"] == reference(races[index])
        assert search["evidence"] == digest({k: v for k, v in search.items() if k != "evidence"})
        return search

    with ThreadPoolExecutor(max_workers=2) as pool:
        while True:
            left, right = pool.map(current, range(2))
            assert left["state"] in ("ACTIVE", "COMPLETE") and right["state"] == "ACTIVE"
            (waiting,) = right["rounds"]
            assert waiting["decision"]["outcome"] == "WAIT" and waiting["finished"] <= 3
            if left["state"] == "COMPLETE" and waiting["finished"] == 3:
                break
            assert time.monotonic() < deadline
            time.sleep(0.3)
    assert case.call("pause")["mode"] == "PAUSED"
    counts = case.call("health")["counts"]
    assert counts["SUCCEEDED"] == 9 and counts["QUEUED"] == 1 and sum(counts.values()) == 10


def selector(stage: Record, trial: Record) -> dict[str, int]:
    return dict(index=stage["index"], seed=trial["seed"], rate=trial["rate"])


def curves(
    case: Case, mcp: Record, peers: list[Peer], grants: list[Record], races: list[Record]
) -> dict[str, int]:
    """Compare every public point with the corresponding operator-only task and metric."""
    from labmoor.controller import client

    left, right = races
    first, second = left["rounds"]
    assert first["decision"]["outcome"] == "PROMOTE" and second["decision"]["outcome"] == "COMPLETE"
    (winner,) = first["decision"]["selected"]
    (excluded,) = set(RATES) - {winner}
    assert second["rates"] == [winner] and left["used_work"] == 10 and right["used_work"] == 4
    active, held, watch, _ = peers
    problem = mcp["problem"]
    example = selector(second, second["trials"][0])
    problem(held.invoke("race_curve", **example), "INVALID_REQUEST")
    problem(active.invoke("race_curve", **dict(example, rate=excluded)), "INVALID_REQUEST")
    problem(watch.invoke("watch_curve", **example), "INVALID_ARGUMENTS")
    fixed = watch.call("watch_status")["watch"]
    assert fixed["plan_digest"] == first["digest"] and fixed["total"] == fixed["finished"] == 4
    assert fixed["epochs"] == 1
    expected_points = 0
    for peer, grant, race in zip(peers[:2], grants[:2], races, strict=True):
        observer(peer, grant, race)
        for stage in race["rounds"]:
            for trial in stage["trials"]:
                query = selector(stage, trial)
                task = client.call(case.home, "task", dict(task=trial["id"]))
                assert task["task"]["plan"] == stage["plan"] and task["next"] is None
                recorded = [dict(epoch=p["epoch"], value=p[METRIC]) for p in task["points"]]
                assert len(recorded) == trial["epoch"]
                after = 0
                while True:
                    page = envelope(peer, grant, "race_curve", **query, limit=1, after=after)
                    more = after + 1 if after + 1 < len(recorded) else None
                    assert page == dict(
                        curve=dict(
                            search_ref=reference(race),
                            metric=METRIC,
                            **query,
                            points=recorded[after : after + 1],
                            next=more,
                        )
                    )
                    expected_points += len(page["curve"]["points"])
                    if more is None:
                        break
                    after = more
    assert expected_points == 13
    return example


def codex_profile(exe: Path, case: Case, grant: Record, peer: Peer, query: dict[str, int]) -> None:
    """Check only client discovery and typed tool calls using an isolated profile."""
    helper = runpy.run_path(str(HERE / "check-codex.py"))
    child, folder = helper["client"](
        case.folder / "observer-client",
        exe,
        Path(sys.executable),
        case.home,
        controller_grant=grant["id"],
        legacy=True,
    )
    try:
        rpc, thread, status = helper["initialize"](child, folder)
        (server,) = status["data"]
        assert server["name"] == "labmoor_controller"
        assert set(server["tools"]) == {PREFIX + action for action in TOOLS}
        calls = zip(TOOLS, [{}, {}, dict(query, limit=1)], strict=True)
        for number, (name, args) in enumerate(calls, 4):
            params = dict(
                threadId=thread, server=server["name"], tool=PREFIX + name, arguments=args
            )
            reply = rpc("mcpServer/tool/call", params, number)
            assert not reply["isError"] and not any(value in str(reply) for value in peer.forbidden)
            actual = reply["structuredContent"]
            expected = peer.call(name, **args)
            assert actual.keys() == expected.keys()
            assert all(actual[k] == expected[k] for k in actual if k != "as_of")
    finally:
        helper["finish_client"](child)


def sessions(
    case: Case, mcp: Record, exe: Path | None, health: Record
) -> tuple[list[Record], list[Record]]:
    races, grants = prepare(case)
    shared = [
        str(case.home),
        PROJECT,
        *(r["id"] for r in races),
        *(g["id"] for g in grants),
        races[0]["digest"],
    ]
    internal = [
        *shared,
        health["controller"],
        health["instance"],
        health["build"],
        races[0]["project"],
        races[0]["preview"]["source"],
        races[0]["preview"]["runtime"],
    ]
    hidden = [*internal]
    for race in races:
        for stage in race["rounds"]:
            hidden.extend([stage["plan"], stage["digest"], *(t["id"] for t in stage["trials"])])
    with ExitStack() as stack:
        private = [hidden, hidden, internal, shared]
        peers = [
            connect(case, mcp, stack, grant, restricted)
            for grant, restricted in zip(grants, private, strict=True)
        ]
        assert len({p.process.pid for p in peers}) == 4
        before = case.call("diagnostics")["diagnostics"]["event_cursor"]
        boundaries(case, mcp, peers, grants, races)
        assert case.call("diagnostics")["diagnostics"]["event_cursor"] == before
        wait(case, peers, grants, races)
        races = [case.call("race", "--race", r["id"])["race"] for r in races]
        for stage in races[0]["rounds"][1:]:
            hidden.extend([stage["plan"], stage["digest"], *(t["id"] for t in stage["trials"])])
        query = curves(case, mcp, peers, grants, races)
        page = envelope(peers[0], grants[0], "race_curve", **query, limit=1)
        assert page["curve"]["next"] == 1
        restarted = case.call("restart")
        assert restarted["mode"] == "PAUSED" and restarted["controller"] == health["controller"]
        assert restarted["instance"] != health["instance"]
        hidden.append(restarted["instance"])
        for peer, grant, race in zip(peers[:2], grants[:2], races, strict=True):
            observer(peer, grant, race)
        assert envelope(peers[0], grants[0], "race_curve", **query, limit=1) == page
        tail = envelope(peers[0], grants[0], "race_curve", **query, after=page["curve"]["next"])
        assert [p["epoch"] for p in tail["curve"]["points"]] == [2, 3] and tail["curve"][
            "next"
        ] is None
        if exe:
            codex_profile(exe, case, grants[0], peers[0], query)
        previous = grants[0]
        revoked = case.call("revoke", "--grant", previous["id"])["grant"]
        assert revoked["revoked"] and revoked == dict(previous, revoked=revoked["revoked"])
        grants[0] = revoked
        problem = mcp["problem"]
        problem(peers[0].invoke("race_curve", **query, after=1), "GRANT_REVOKED")
        assert not peers[0].rpc("tools/list")["tools"]
        observer(peers[1], grants[1], races[1])
        assert peers[2].call("watch_status")["watch"]["total"] == 4
        assert len(peers[3].call("tasks")["items"]) == 10
        assert case.call("diagnostics")["diagnostics"]["active_grants"]["race"] == 1
    return races, grants


def restore(
    case: Case, mcp: Record, health: Record, races: list[Record], grants: list[Record]
) -> None:
    archive = case.folder / "private-copy 观察 & 恢复.lmb"
    saved = case.call("backup", "--output", archive)
    assert saved["sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest()
    assert saved["counts"]["shared"] == 3 and saved["counts"]["active_races"] == 1
    params = ["--file", archive, "--sha256", saved["sha256"]]
    assert case.call("verify-backup", *params) == saved
    case.home = case.folder / "恢复后 & 新根"
    dry = case.call("restore", *params, "--dry-run")
    assert dry["dry_run"] and not dry["restored"] and not case.home.exists()
    done = case.call("restore", *params)
    assert done["restored"] and done["controller"] != health["controller"]
    assert done["counts"] == dry["counts"] and not done["counts"]["shared"]
    assert done["retired_races"] == dry["retired_races"] == 1 and done["blocked"] == 1
    assert done["revoked"] == dry["revoked"] == 3
    with serving(case) as current:
        assert current["mode"] == "PAUSED" and current["controller"] == done["controller"]
        restored = {g["id"]: g for g in case.call("grants")["grants"]}
        assert len(restored) == len(grants)
        for grant in grants:
            old = restored[grant["id"]]
            assert old["revoked"] and old == dict(grant, revoked=grant["revoked"] or old["revoked"])
        assert not any(case.call("diagnostics")["diagnostics"]["active_grants"].values())
        # The formerly active observer must fail even to open an MCP session in the new root.
        result = subprocess.run(
            mcp["argv"](case.home, "mcp", "--grant", grants[1]["id"], entry=case.entry),
            env=case.env,
            cwd=case.folder,
            timeout=20,
            capture_output=True,
            stdin=subprocess.DEVNULL,
        )
        assert result.returncode == 3 and not result.stdout and not result.stderr
        assert case.call("race", "--race", races[0]["id"])["race"] == races[0]
        retired = case.call("race", "--race", races[1]["id"])["race"]
        assert retired["state"] == "RETIRED" and len(retired["rounds"]) == 1
        assert retired["rounds"][0]["decision"]["outcome"] == "INCOMPLETE"
        assert reference(retired) == reference(races[1])
        fresh = issue(case, retired, secrets.token_hex(16))
        with ExitStack() as stack:
            peer = connect(case, mcp, stack, fresh, [fresh["id"], retired["id"], str(case.home)])
            observer(peer, fresh, retired)
            mcp["problem"](peer.invoke("race_curve", **dict(SAMPLE, index=2)), "INVALID_REQUEST")
        case.call("revoke", "--grant", fresh["id"])


def exercise(case: Case, exe: Path | None) -> Record:
    import labmoor

    mcp = runpy.run_path(str(HERE / "check-controller-mcp.py"))
    case.call("init", "--capacity", 1)
    with serving(case) as health:
        assert case.call("pause")["mode"] == "PAUSED"
        races, grants = sessions(case, mcp, exe, health)
    restore(case, mcp, health, races, grants)
    return dict(
        version=labmoor.__version__,
        schema=SCHEMA,
        peers=4,
        searches=2,
        tasks=10,
        points_checked=13,
        restarted=True,
        restored=True,
        revoked_on_restore=3,
        codex_tools=3 if exe else 0,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--source", action="store_true")
    mode.add_argument("--require-wheel", action="store_true")
    parser.add_argument("--codex", type=Path)
    args = parser.parse_args()
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        parser.error("Use python -I -B without optimization")
    exe = args.codex.absolute() if args.codex else None
    if exe and (not args.require_wheel or exe.as_posix().startswith("//") or not exe.is_file()):
        parser.error("Use an existing local Codex executable with --require-wheel")
    case = None
    try:
        entry = COMMON["app"](args.require_wheel)
        with COMMON["disposable"]("lm-race-mcp-") as folder:
            case = COMMON["Check"](entry, folder)
            result = exercise(case, exe)
    except Exception as error:
        import traceback

        lines = [
            f.lineno
            for f in traceback.extract_tb(error.__traceback__)
            if Path(f.filename) == Path(__file__)
        ]
        stage = case.stage if case else "installation"
        raise SystemExit(
            f"Race observer failed at {stage}, {type(error).__name__} {lines}"
        ) from None
    print(json.dumps(dict(result, edition="wheel" if args.require_wheel else "source")))


if __name__ == "__main__":
    main()
