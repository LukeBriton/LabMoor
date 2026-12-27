"""Exercise two reviewed wheels against disposable controllers. No existing home or SSH."""

import argparse
import asyncio
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import asynccontextmanager, closing
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "installed_peer.py"
INSTALL = ROOT / "tools" / "install-local.py"
FLAGS = ["-I", "-B", "-X", "utf8"]
INTERPRETER = "Scripts/python.exe" if os.name == "nt" else "bin/python"


def command(python, *args, data=b"", failure=None, cwd=None):
    try:
        proc = subprocess.run(
            [python, *FLAGS, *args], input=data, capture_output=True, timeout=180, cwd=cwd
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError("Timed out waiting for isolated child") from None
    if failure is not None:
        assert proc.returncode == 3 and failure in proc.stderr
        return
    if proc.returncode:
        # Do not print private tool arguments, temporary identities or fixture data.
        frames = [int(n) for n in re.findall(rb", line ([0-9]{1,8}), in ", proc.stderr)]
        raise RuntimeError(f"child exited {proc.returncode}, fixture lines {frames[-6:]}")
    if proc.stdout.startswith(b"{"):
        return json.loads(proc.stdout)


def cli(app, home, *args):
    return command(app / INTERPRETER, "-m", "labmoor", "--home", home, "research", *args, "--json")


def install(root, label, wheel, sha, tag=None, *, mismatch=False):
    app = root / label
    pin = ["--initialize"] if tag is None else ["--expect-controller", tag]
    command(
        sys.executable,
        INSTALL,
        "--wheel",
        wheel,
        "--sha256",
        sha,
        "--app",
        app,
        "--home",
        root / "控制器",
        *pin,
        failure=b"CONTROLLER_CHANGED" if mismatch else None,
    )
    if mismatch:
        assert not (app / "workbench.py").exists()
        assert not (app / "controller.local.json").exists()
        return
    return command(app / INTERPRETER, app / "workbench.py", "--check")


def simulate(app, step, state=None):
    return command(
        app / INTERPRETER,
        FIXTURE,
        Path(pytest.__file__).parent.parent,
        cwd=app.parent,
        data=json.dumps(dict(step=step, state=state)).encode(),
    )


@asynccontextmanager
async def client(app, key, version):
    proc = await asyncio.create_subprocess_exec(
        app / INTERPRETER,
        *FLAGS,
        "-m",
        "labmoor",
        "--home",
        app.parent / "控制器",
        "agent",
        "--live",
        key,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    sequence = 0

    async def request(method, **params):
        nonlocal sequence
        sequence += 1
        msg = dict(jsonrpc="2.0", method=method, params=params)
        if not method.startswith("notifications/"):
            msg["id"] = sequence
        proc.stdin.write(json.dumps(msg).encode() + b"\n")
        await asyncio.wait_for(proc.stdin.drain(), timeout=15)
        if "id" in msg:
            raw = await asyncio.wait_for(proc.stdout.readline(), timeout=30)
            assert 0 < len(raw) <= 65536
            reply = json.loads(raw)
            assert reply["id"] == sequence
            return reply["result"]

    async def invoke(name, **kwargs):
        return await request("tools/call", name="labmoor_" + name, arguments=kwargs)

    try:
        hello = await request(
            "initialize",
            protocolVersion="2025-11-25",
            capabilities={},
            clientInfo={"name": "local-check", "version": "1"},
        )
        assert hello["serverInfo"]["version"] == version
        await request("notifications/initialized")
        schema = (await request("tools/list"))["tools"]
        yield invoke, schema
    finally:
        proc.stdin.close()
        try:
            assert await asyncio.wait_for(proc.wait(), timeout=15) == 0
        except TimeoutError:
            proc.kill()
            await asyncio.wait_for(proc.wait(), timeout=15)
            raise


def original_budget_schema(schema):
    """Compare all but the known CPU and runtime ranges of preparation budgets exactly."""
    if isinstance(schema, list):
        return [original_budget_schema(item) for item in schema]
    if isinstance(schema, dict):
        result = {k: original_budget_schema(v) for k, v in schema.items()}
        if "cpu" in result and same_json(
            result["cpu"], dict(type="integer", minimum=1, maximum=2**20)
        ):
            result["cpu"]["maximum"] = 2
        if (
            "memory_mib" in result
            and same_json(result["memory_mib"], dict(type="integer", minimum=64, maximum=8192))
            and same_json(result.get("seconds"), dict(type="integer", minimum=0, maximum=2**53 - 1))
        ):
            result["seconds"].update(minimum=1, maximum=7200)
        return result
    return schema


def same_json(left, right):
    """Keep JSON booleans distinct from numbers and preserve all array ordering."""
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(
        right, sort_keys=True, allow_nan=False
    )


def require_compatible(baseline, candidate):
    """Allow only the complete ADR-0060 transition, directed from baseline to candidate."""
    expected = original_budget_schema(baseline)
    actual = original_budget_schema(candidate)
    if same_json(expected, actual):
        return

    files = "labmoor_list_artifacts"
    sync = "labmoor_list_sync_tasks"
    if isinstance(expected, list):
        # Real tools/list also compares descriptions, annotations and tool order.
        menu = {item["name"]: item for item in expected}
        assert len(menu) == len(expected) and {files, sync} <= menu.keys()
        note = " Byte counts above 9007199254740991 are exact decimal strings."
        for name in (files, sync):
            menu[name]["description"] += note
        outputs = {name: menu[name]["outputSchema"] for name in (files, sync)}
    else:
        # The installed peer's full catalog maps names to [inputSchema, outputSchema].
        assert isinstance(expected, dict) and {files, sync} <= expected.keys()
        outputs = {name: expected[name][1] for name in (files, sync)}

    count = dict(type="integer", minimum=0, maximum=2**53 - 1)
    nullable = dict(type="null")
    items = outputs[files]["properties"]["items"]["items"]["properties"]
    assert same_json(items["bytes"], dict(anyOf=[count, nullable]))
    file_bytes = dict(type="string", pattern=r"^[1-9][0-9]{15,18}$", maxLength=19)
    items["bytes"] = dict(anyOf=[count, file_bytes, nullable])

    progress = outputs[sync]["properties"]["items"]["items"]["properties"]["progress"]
    fields = progress["properties"]
    assert same_json(fields["pending_bytes"], count)
    total_bytes = dict(type="string", pattern=r"^[1-9][0-9]{15,19}$", maxLength=20)
    fields["pending_bytes"] = dict(anyOf=[count, total_bytes])
    # Building the new field outside the count group swapped these two required keys.
    required = progress["required"]
    assert required[-3:] == ["pending_bytes", "unknown_sizes", "complete"]
    required[-3:-1] = ["unknown_sizes", "pending_bytes"]
    assert same_json(expected, actual), "Unexpected MCP contract change"


async def shared(root, versions, state):
    key = state["share"]
    async with (
        client(root / "old", key, versions["old"]) as (old, a),
        client(root / "new", key, versions["new"]) as (new, b),
        client(root / "new", state["monitor"], versions["new"]) as (reader, c),
    ):
        require_compatible(a, b)
        assert len(a) > len(c)
        assert all(row["annotations"]["readOnlyHint"] for row in c)
        assert (await reader("create_draft", run=1))["isError"]
        first, reading = await asyncio.gather(
            old("create_draft", run=1, budget={"seconds": 8}), reader("get_attempt", run=1)
        )
        assert not reading["isError"] and first["structuredContent"]["remaining"] == 7
        second = await new("create_draft", run=1, budget={"seconds": 8})
        assert second["structuredContent"]["items"] == first["structuredContent"]["items"]
        assert (await new("list_drafts"))["structuredContent"]["remaining"] == 7
        third = await new("create_draft", run=1, budget={"seconds": 7})
        assert third["structuredContent"]["remaining"] == 6
        assert (await old("list_drafts"))["structuredContent"]["remaining"] == 6
        assert cli(root / "new", root / "控制器", "revoke-share", "--share", key)["ok"]
        for call in (old, new):
            assert "SHARE_CLOSED" in str(await call("scope"))
        assert not (await reader("scope"))["isError"]


def check_recovery(root, state, *, completed):
    """Check across real wheel boundaries without writing to the research root."""
    app, home = root / "new", root / "控制器"
    path = home / "execution" / "ledger.sqlite3"
    before = path.read_bytes()
    page = cli(app, home, "recovery")["recovery"]
    assert page["network"] is False and page["scope"] == "HELD" and page["total"] == 1
    assert page["held"] == len(page["items"]) == int(not completed)
    single = cli(app, home, "recovery", "--run", state["run"])["recovery"]
    assert single["scope"] == "ONE" and single["network"] is False
    assert single["held"] == page["held"]
    (row,) = single["items"]
    assert row["run"] == state["run"] and row["attempt"] == state["attempt"]
    assert row["fence"] == "CROSSED" and row["held"] is not completed
    if completed:
        assert row["phase"] == row["execution"] == "SUCCEEDED"
        assert row["proof"] == "TERMINAL" and row["next_step"] == "REVIEW_RESULT"
    else:
        assert page["items"] == [row] and row["phase"] == "AMBIGUOUS"
        assert row["proof"] == "NONE" and row["next_step"] == "RECONCILE_ORIGINAL"
    assert before == path.read_bytes()


def exercise(root, args, first, second):
    wheels = {
        "old": (args.baseline, args.baseline_sha256),
        "new": (args.candidate, args.candidate_sha256),
    }
    initial = install(root, first, *wheels[first])
    tag = initial["controller_tag"]
    wrong = ("0" if tag[0] != "0" else "1") + tag[1:]
    if first == "old":
        install(root, "unbound", *wheels["new"], wrong, mismatch=True)
    other = install(root, second, *wheels[second], tag)
    assert other["controller_tag"] == tag and initial["schema"] == other["schema"] == 1
    versions = {first: initial["version"], second: other["version"]}
    assert versions["old"] != versions["new"]
    home = root / "控制器"
    info = cli(root / "new", home, "capabilities")["capabilities"]
    assert info["edition"] == "candidate" and info["ledger"] is None
    print(f"{initial['version']} -> {other['version']} · bound isolated wheels", flush=True)
    prior = initial if first == "old" else other
    common = set(info["runners"]) & set(prior.get("runners", []))
    version = next(
        (v for v in ("research-3.4", "research-3.3", "research-3.2") if v in common),
        "research-3.1",
    )
    state = simulate(root / first, "launch", dict(version=version))
    recovery = info["research"].get("offline_recovery") == "research-recovery-1"
    if recovery:
        check_recovery(root, state, completed=False)
    snapshot = cli(root / "new", home, "capabilities", "--controller")["capabilities"]
    assert snapshot["ledger"]["held"] == snapshot["ledger"]["uncertain_submissions"] == 1
    state = simulate(root / second, "recover", state)
    other_schema = state.pop("schemas")
    other_hash = state.pop("catalog")
    state = simulate(root / first, "resume", state)
    if recovery:
        check_recovery(root, state, completed=True)
        print("Read-only recovery confirmed original ambiguous and terminal Attempt", flush=True)
    assert (state["catalog"] if first == "new" else other_hash) == info["mcp"]["typed_contract"]
    if first == "old":
        require_compatible(state["schemas"], other_schema)
    else:
        require_compatible(other_schema, state["schemas"])
    print(f"{version}: one send fence, original Attempt, 512 KiB log and 32 MiB object", flush=True)
    asyncio.run(shared(root, versions, state))
    for name in versions:
        check = cli(root / name, home, "verify")["verification"]
        assert check["ok"] and check["plans"]["linked"] == 1 and check["plans"]["open"] == 2
    path = home / "execution" / "ledger.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA user_version=2")
    before = path.read_bytes()
    for name in versions:
        assert simulate(root / name, "future") == {"refused": True}
        assert path.read_bytes() == before
    print("Shared MCP budget, read-only scope, revocation and refusal of future format passed")
    return set(info["runners"]) - common


def incompatible(root, args, step, version):
    initial = install(root, "new", args.candidate, args.candidate_sha256)
    install(root, "old", args.baseline, args.baseline_sha256, initial["controller_tag"])
    state = simulate(root / "new", step, dict(version=version))
    assert simulate(root / "old", "legacy-writer", state) == {"refused": True}
    home = root / "控制器"
    assert (
        cli(root / "new", home, "capabilities", "--controller")["capabilities"]["ledger"]["held"]
        == 1
    )
    print(f"Legacy planning refused a {version} {step} reservation without ledger changes")


def main():
    if not __debug__ or not sys.flags.isolated:
        raise SystemExit("Use python -I -B without optimization.")
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for name in ("baseline", "candidate"):
        parser.add_argument("--" + name, type=Path, required=True)
        parser.add_argument("--" + name + "-sha256", required=True)
    args = parser.parse_args()
    for first, second in (("old", "new"), ("new", "old")):
        with tempfile.TemporaryDirectory(prefix="labmoor-") as folder:
            new_versions = exercise(Path(folder).resolve(), args, first, second)
    for step, version in [
        ("multicore", "research-3.2"),
        ("unlimited", "research-3.3"),
        ("bounded", "research-3.4"),
        ("dual", "research-3.4"),
    ]:
        if version in new_versions:
            with tempfile.TemporaryDirectory(prefix="labmoor-") as folder:
                incompatible(Path(folder).resolve(), args, step, version)


if __name__ == "__main__":
    main()
