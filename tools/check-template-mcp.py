"""Check template privacy with private controller/1 roots and independent stdio processes.

Use python -I -B tools/check-template-mcp.py --source or --require-wheel. For old services
also pass --archives DIR containing dev14.zip, dev15.zip and dev17.zip.
Only the pinned src/labmoor trees are accepted. No installed controller roots are opened.
"""

from __future__ import annotations

import argparse
import io
import json
import runpy
import secrets
import subprocess
import sys
import zipfile
from contextlib import ExitStack, contextmanager
from pathlib import Path

HELPERS = runpy.run_path(str(Path(__file__).with_name("check-controller-series.py")))
PINNED = {
    8006: (
        "dev14",
        "0d90a279f4cbd4bb6ba750e22e9f0b33ffe99399",
        "83d4f98023c566ba1c5c3ee3b0790bc32b7388e5230bbc395883d732be823353",
    ),
    8007: (
        "dev15",
        "2ba4617eab7ddd93fffa70addac11d154b715912",
        "ab45ad53563e37716c6274db23239eddb29ee6f21229ae3065709aef1a4e1589",
    ),
    8008: (
        "dev17",
        "008321380be9faa5f02878855bf2a02e5fd82403",
        "0efa0ccb79fa53ed8de8f94d81930f65fb0f7d5f6e62ec69d310003f7568309e",
    ),
}
COUNTS = dict(read=7, prepare=9, execute=10, submit=8, report=4)
PRIVATE = ["grid-templates-1", "grid-template-1", "TEMPLATE_SAVED", "template"]


def request():
    return secrets.token_hex(16)


def unpack(archives, schema, folder):
    """Compare every relative filename and content hash before writing any source."""
    from labmoor.snapshot.policy import stable

    label, commit, expected = PINNED[schema]
    sha = HELPERS["sha"]
    source = stable(archives / f"{label}.zip", 2**20)
    with zipfile.ZipFile(io.BytesIO(source)) as archive:
        assert archive.comment.decode("ascii") == commit
        entries = [x for x in archive.infolist() if not x.is_dir()]
        assert len(entries) < 300 and sum(x.file_size for x in entries) <= 3 * 2**20
        files = {x.filename: archive.read(x) for x in entries}
        assert len(files) == len(entries)
    hashes = {key: sha(data) for key, data in files.items()}
    assert sha(json.dumps(hashes, sort_keys=True, separators=(",", ":")).encode()) == expected
    for name, data in files.items():
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as output:
            output.write(data)
    return folder / "src"


@contextmanager
def running(case):
    case.call("init")
    try:
        case.call("start")
        assert case.call("pause")["mode"] == "PAUSED"
        with ExitStack() as processes:
            yield processes
    finally:
        stage = case.stage
        if (case.home / "runtime.json").exists():
            assert case.call("stop")["service"] == "STOPPED"
        case.stage = stage


def grant(case, project, role, *binding):
    return case.call("grant", "--project", project, "--role", role, "--seconds", 600, *binding)[
        "grant"
    ]["id"]


def connect(mcp, entry, case, stack, key, role, schema, hidden):
    session = mcp["Session"](case.home, key, hidden, entry=entry)
    stack.callback(session.close)
    session.initialize(role, schema=schema)
    count = COUNTS[role] - int(schema == 8006 and role in {"prepare", "execute"})
    assert len(session.rpc("tools/list")["tools"]) == count
    for action in ("templates", "template_save", "template_apply"):
        mcp["problem"](session.invoke(action), "NOT_SHARED")
    return session


def report_reader(mcp, entry, case, stack, project, tasks, schema, hidden):
    report = case.call("report-save", "--tasks", *tasks)["report"]
    key = grant(case, project, "report", "--report", report["id"], "--digest", report["sha256"])
    hidden = [*hidden, key, project, *tasks, report["id"]]
    peer = connect(mcp, entry, case, stack, key, "report", schema, hidden)
    assert peer.call("health")["schema"] == schema
    mcp["problem"](peer.invoke("plans"), "NOT_SHARED")
    data = peer.call("shared_summary")
    assert data["report_sha256"] == report["sha256"] and data["total"] == len(tasks)
    return peer, key, data


def previous(case, mcp, entry, schema, source):
    from labmoor.agent import controller
    from labmoor.controller import client
    from labmoor.private import Problem

    script = (
        "import json, sys;sys.path.insert(0,sys.argv.pop(1));"
        "from labmoor.agent import controller as c;"
        "print(json.dumps({role:c.menu(role) for role in sys.argv[1:]}))"
    )
    case.stage = "original menus"
    raw = subprocess.check_output(
        [sys.executable, "-I", "-B", "-c", script, source, *COUNTS],
        cwd=case.folder,
        env=case.env,
        timeout=20,
        stdin=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    assert json.loads(raw) == {role: controller.menu(role, schema=schema) for role in COUNTS}
    problem = mcp["problem"]
    with running(case) as stack:
        health = case.call("health")
        assert health["schema"] == schema and health["version"] == "0.1.0." + PINNED[schema][0]
        try:
            client.call(case.home, "health", {})
        except Problem as exc:
            assert exc.code == "INCOMPATIBLE"
        else:
            raise AssertionError("An operator used an incompatible root")
        project = case.call("register", "--name", "原版服务")["project"]["id"]
        key = grant(case, project, "execute")
        private = [key, "原版服务", *PRIVATE]
        peer = connect(mcp, entry, case, stack, key, "execute", schema, private)
        assert peer.call("health")["version"] == health["version"]
        plan = peer.call("draft", request=request(), seeds=[1], rates=[30], epochs=1)["plan"]
        ref = dict(plan=plan["id"], digest=plan["digest"])
        approve = ["--plan", ref["plan"], "--digest", ref["digest"]]
        if schema == 8006:
            assert peer.call("plans")["items"] == [plan] and "review" not in plan
            problem(peer.invoke("plans", plan=ref["plan"]), "INVALID_ARGUMENTS")
            problem(peer.invoke("request_review"), "NOT_SHARED")
        else:
            review = peer.call("plans", plan=ref["plan"])["items"][0]["review"]
            send = dict(**ref, intent="BASELINE", request=request(), revision=review["revision"])
            saved = peer.call("request_review", **send)["review"]
            assert saved == peer.call("request_review", **send)["review"]
            assert [saved] == [
                p["review"] for p in peer.call("plans", review_state="REQUESTED")["items"]
            ]
            approve += ["--revision", saved["revision"]]
        case.call("approve", *approve)
        task = peer.call("enqueue", **ref, request=request())["tasks"][0]
        assert task["state"] == "QUEUED"
        case.call("cancel", "--task", task["id"])
        reader, grant_id, summary = report_reader(
            mcp, entry, case, stack, project, [task["id"]], schema, private
        )
        assert summary["n"] == 0 and summary["samples"][0]["state"] == "CANCELLED"
        assert peer.process.pid != reader.process.pid
        for token, session in ((key, peer), (grant_id, reader)):
            case.call("revoke", "--grant", token)
            problem(session.invoke("health"), "GRANT_REVOKED")


REVIEW = runpy.run_path(str(Path(__file__).with_name("check-review-mcp.py")))
inspect_plan = REVIEW["inspect_plan"]
decision = REVIEW["decision"]
exact = REVIEW["exact"]


def variant(case, author, executor, private):
    one = author.call("draft", seeds=[1], rates=[20, 35], epochs=3, request=request())["plan"]
    two = executor.call("draft", seeds=[2], rates=[45], epochs=1, request=request())["plan"]
    first = inspect_plan(author, one["id"], "DRAFT")
    first = author.call("request_review", request=request(), intent="BASELINE", **exact(first))[
        "review"
    ]
    second = inspect_plan(executor, two["id"], "DRAFT")
    before = executor.call("events", limit=50)["next"]
    name = "模板 Alpha 私有"
    created = case.call("template-save", *decision(first), "--name", name)["template"]
    key = created["id"]
    updated = case.call(
        "template-save", *decision(second), "--template", key, "--head", created["digest"]
    )["template"]
    assert updated["previous"] == created["digest"] and updated["head_version"] == 2
    assert [p["version"] for p in case.call("templates", "--template", key)["items"]] == [2, 1]
    private.extend([name, key, created["digest"], updated["digest"]])
    saved = case.call("events", "--after", before)["items"]
    assert [e["state"] for e in saved] == ["CREATED", "UPDATED"]
    assert all(e["kind"] == "TEMPLATE_SAVED" and e["project"] is None for e in saved)
    for peer in (author, executor):
        page = peer.call("events", after=before)
        assert page["items"] == [] and page["next"] == before and not page["more"]

    # Use the first version with an explicit current head, even though the second differs.
    args = [
        "template-apply",
        "--template",
        key,
        "--version",
        1,
        "--digest",
        created["digest"],
        "--head",
        updated["digest"],
        "--seeds",
        7,
        8,
        "--priority",
        3,
        "--request",
        request(),
    ]
    draft = case.call(*args)["plan"]
    assert draft["template"] == dict(
        id=key,
        version=1,
        digest=created["digest"],
        head=updated["digest"],
        changed=["seeds", "priority"],
    )
    assert draft["state"] == "DRAFT" and draft["after"] is None
    assert draft["seeds"] == [7, 8] and draft["rates"] == [20, 35]
    assert draft["epochs"] == 3 and draft["priority"] == 3
    return draft, args, [one["id"], two["id"], one["digest"], two["digest"]]


def reviewed(case, mcp, author, executor, draft, older):
    problem = mcp["problem"]
    key = draft["id"]
    first = inspect_plan(executor, key, "DRAFT")
    assert first["intent"] is None and first["digest"] == draft["digest"]
    for peer in (author, executor):
        page = peer.call("plans", plan=key)
        assert not any(s in str(page) for s in older)
        assert all(
            page["items"][0][k] == draft[k] for k in ("epochs", "seeds", "rates", "priority")
        )
        problem(
            peer.invoke("request_review", request=request(), intent="SWEEP", **exact(first)),
            "PERMISSION_DENIED",
        )
    problem(executor.invoke("enqueue", request=request(), **exact(first)), "APPROVAL_REQUIRED")
    asked = case.call("review-request", *decision(first), "--intent", "SWEEP")["review"]
    assert inspect_plan(author, key, "REQUESTED") == asked
    assert not executor.call("tasks")["items"]
    approved = case.call("approve", *decision(asked))["plan"]
    assert approved["template"] == draft["template"]
    result = inspect_plan(executor, key, "APPROVED")
    problem(executor.invoke("enqueue", request=request(), **exact(asked)), "REVIEW_CHANGED")
    return result


def current(case, mcp, entry):
    import labmoor
    from labmoor.controller import client, identity

    problem = mcp["problem"]
    with running(case) as stack:
        health = case.call("health")
        assert health["build"] == identity.build() and health["version"] == labmoor.__version__
        assert health["schema"] == 8009 and "grid-templates-1" in health["features"]
        assert "plan-watch-1" in health["features"]
        project, other = [
            case.call("register", "--name", name)["project"]["id"] for name in mcp["NAMES"]
        ]
        foreign = case.call(
            "draft", "--project", other, "--seeds", 9, "--rates", 70, "--epochs", 1
        )["plan"]
        private = [*PRIVATE, *mcp["NAMES"], str(case.home), other, foreign["id"], foreign["digest"]]

        def issue(role, *binding):
            token = grant(case, project, role, *binding)
            private.append(token)
            peer = connect(mcp, entry, case, stack, token, role, 8009, private)
            assert peer.call("plans", plan=foreign["id"])["items"] == []
            return peer, token

        author, a = issue("prepare")
        executor, b = issue("execute")
        draft, retry, older = variant(case, author, executor, private)
        approved = reviewed(case, mcp, author, executor, draft, older)
        peer, c = issue("submit", *decision(approved))
        permit = peer.call("health")["permit"]
        assert permit["plan"] == draft["id"] and permit["approval"] == approved["revision"]
        problem(
            peer.invoke("enqueue", request=request(), plan=older[0], digest=older[2]),
            "PERMISSION_DENIED",
        )
        for token in (a, b, c):
            page = client.call(case.home, "plans", dict(plan=draft["id"]), grant=token)
            assert page["items"][0]["review"] == approved
            assert not any(
                s in str(page)
                for s in (*PRIVATE, *older, *draft["template"].values())
                if isinstance(s, str)
            )
        enqueue = dict(request=request(), **exact(approved))
        queued = peer.call("enqueue", **enqueue)["tasks"]
        ids = [t["id"] for t in queued]
        assert len(set(ids)) == 4 and all(t["state"] == "QUEUED" for t in queued)
        assert inspect_plan(author, draft["id"], "CONSUMED")["intent"] == "SWEEP"
        problem(
            executor.invoke("enqueue", request=request(), **exact(approved)), "ALREADY_CONSUMED"
        )

        case.call("restart")
        new = case.call("health")
        assert new["instance"] != health["instance"] and new["mode"] == "PAUSED"
        assert case.call(*retry)["plan"] == draft
        assert peer.call("enqueue", **enqueue)["tasks"] == queued
        assert client.call(case.home, "enqueue", enqueue, grant=c)["tasks"] == queued
        case.call("resume")
        comparison = mcp["completed"](executor, ids)
        assert client.call(case.home, "compare", dict(tasks=ids), grant=b)["report"] == comparison
        mcp["event_stream"](author, project)
        reader, _, data = report_reader(
            mcp,
            entry,
            case,
            stack,
            project,
            ids,
            8009,
            [*private, *older, draft["id"], draft["digest"]],
        )
        assert len({p.process.pid for p in (author, executor, peer, reader)}) == 4
        assert data["n"] == 4 and all(p["state"] == "SUCCEEDED" for p in data["samples"])
        case.call("revoke", "--grant", c)
        problem(peer.invoke("enqueue", **enqueue), "GRANT_REVOKED")
        assert executor.call("compare", tasks=ids)["report"] == comparison


def main():
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Run with python -I -B without optimization.")
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--source", action="store_true", help="Use this checkout")
    mode.add_argument(
        "--require-wheel", action="store_true", help="Use the current environment's wheel"
    )
    parser.add_argument(
        "--archives", type=Path, help="Directory with pinned dev14.zip, dev15.zip and dev17.zip"
    )
    args = parser.parse_args()
    case = None
    tested = []
    try:
        entry = HELPERS["app"](args.require_wheel)
        mcp = runpy.run_path(str(Path(__file__).with_name("check-controller-mcp.py")))
        if args.archives:
            for schema in PINNED:
                case = None
                with HELPERS["disposable"]("lm-original-") as root:
                    source = unpack(args.archives.absolute(), schema, root)
                    case = HELPERS["Check"](["-c", HELPERS["ENTRY"], str(source)], root)
                    previous(case, mcp, entry, schema, source)
                tested.append(schema)
        with HELPERS["disposable"]("lm-grids-") as folder:
            case = HELPERS["Check"](entry, folder)
            current(case, mcp, entry)
    except Exception as error:
        import traceback

        stage = case.stage if case else "installation or archive"
        lines = [
            frame.lineno
            for frame in traceback.extract_tb(error.__traceback__)
            if Path(frame.filename).name == Path(__file__).name
        ]
        raise SystemExit(
            f"Template MCP check failed during {stage}, {type(error).__name__} {lines}"
        ) from None
    print(
        json.dumps(
            dict(
                edition="wheel" if args.require_wheel else "source",
                previous=tested,
                schema=8009,
                stdio_processes=4 + 2 * len(tested),
                versions=2,
                consumed=1,
                succeeded=4,
            )
        )
    )


if __name__ == "__main__":
    main()
