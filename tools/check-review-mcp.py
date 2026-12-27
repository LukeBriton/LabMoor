"""Check reviewed drafts with two real stdio processes and one independent operator CLI.

Use python -I -B tools/check-review-mcp.py --source (or --require-wheel). The controller
and clients use one temporary private root. Scheduling is paused before any draft is made.
"""

from __future__ import annotations

import argparse
import json
import runpy
import secrets
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path

HELPERS = runpy.run_path(str(Path(__file__).with_name("check-controller-series.py")))


def request():
    return secrets.token_hex(16)


def inspect_plan(peer, key, status):
    page = peer.call("plans", plan=key, review_state=status)
    (plan,) = page["items"]
    assert page["next"] is None and plan["id"] == key
    assert not {"actor", "runtime", "continuation", "review_blocker"}.intersection(plan)
    review = plan["review"]
    assert (
        review["status"] == status and review["plan"] == key and review["digest"] == plan["digest"]
    )
    assert set(review) == {
        "plan",
        "project",
        "digest",
        "revision",
        "status",
        "at",
        "requested_at",
        "intent",
        "reason",
        "expires",
    }
    return review


def send(author, other, intent, seed, problem):
    args = dict(request=request(), seeds=[seed], rates=[25], epochs=1)
    plan = author.call("draft", **args)["plan"]
    assert "review" not in plan and author.call("draft", **args)["plan"] == plan
    key = plan["id"]
    first = inspect_plan(other, key, "DRAFT")
    submit = dict(
        plan=key,
        digest=plan["digest"],
        revision=first["revision"],
        intent=intent,
        request=request(),
    )
    problem(other.invoke("request_review", **submit), "PERMISSION_DENIED")
    receipt = author.call("request_review", **submit)["review"]
    assert receipt == author.call("request_review", **submit)["review"]
    assert receipt == inspect_plan(other, key, "REQUESTED") and receipt["intent"] == intent
    assert receipt["revision"] > first["revision"] and receipt["requested_at"] == receipt["at"]
    problem(author.invoke("request_review", **dict(submit, intent="FOLLOW_UP")), "REQUEST_CONFLICT")
    problem(author.invoke("request_review", **dict(submit, request=request())), "REVIEW_CHANGED")
    again = dict(submit, revision=receipt["revision"], request=request())
    problem(author.invoke("request_review", **again), "REVIEW_CONFLICT")
    return receipt, submit


def exact(review):
    return dict(plan=review["plan"], digest=review["digest"], revision=review["revision"])


def decision(review):
    return [
        "--plan",
        review["plan"],
        "--digest",
        review["digest"],
        "--revision",
        review["revision"],
    ]


def close(case, review, action, reason):
    args = [
        "review-close",
        *decision(review),
        "--decision",
        action,
        "--reason",
        reason,
        "--request",
        request(),
    ]
    result = case.call(*args)
    assert case.call(*args) == result
    assert result["review"]["reason"] == reason and result["review"]["expires"] is None
    return result["review"]


def exercise(case):
    import labmoor
    from labmoor.controller import identity

    mcp = runpy.run_path(str(Path(__file__).with_name("check-controller-mcp.py")))
    problem = mcp["problem"]
    health = case.call("health")
    assert health["build"] == identity.build() and health["version"] == labmoor.__version__
    assert (
        health["schema"] in (8007, 8008, 8009, 8010, 8011) and "plan-review-1" in health["features"]
    )
    assert case.call("pause")["mode"] == "PAUSED"
    main, other = [case.call("register", "--name", name)["project"]["id"] for name in mcp["NAMES"]]
    hidden = case.call("draft", "--project", other, "--seeds", 4, "--rates", 30, "--epochs", 1)[
        "plan"
    ]
    roles = ("prepare", "execute")
    keys = [
        case.call("grant", "--project", main, "--role", role, "--seconds", 600)["grant"]["id"]
        for role in roles
    ]
    private = [*keys, *mcp["NAMES"], str(case.home), other, hidden["id"], hidden["digest"]]
    with ExitStack() as stack:
        peers = []
        for role, key, count in zip(roles, keys, (9, 10), strict=True):
            peer = mcp["Session"](case.home, key, private, entry=case.entry)
            stack.callback(peer.close)
            peer.initialize(role)
            assert len(peer.rpc("tools/list")["tools"]) == count
            assert peer.call("plans", plan=hidden["id"])["items"] == []
            problem(peer.invoke("review_close"), "NOT_SHARED")
            problem(peer.invoke("approve"), "NOT_SHARED")
            peers.append(peer)
        author, executor = peers
        assert author.process.pid != executor.process.pid
        a, source = send(author, executor, "BASELINE", 1, problem)
        b, second = send(executor, author, "REPLICATION", 2, problem)
        page = executor.call("plans", review_state="REQUESTED", limit=1)
        assert [p["review"] for p in page["items"]] == [b] and page["next"]
        tail = executor.call("plans", review_state="REQUESTED", limit=1, before=page["next"])
        assert [p["review"] for p in tail["items"]] == [a] and tail["next"] is None
        case.call("approve", *decision(a)[:-2], error="REVIEW_REQUIRED")
        case.call("approve", *decision(source), error="REVIEW_CHANGED")
        problem(executor.invoke("enqueue", request=request(), **exact(a)), "APPROVAL_REQUIRED")
        assert not executor.call("tasks")["items"]
        denied = close(case, a, "DECLINE", "PARAMETERS")
        assert inspect_plan(executor, a["plan"], "DECLINED") == denied
        assert author.call("request_review", **source)["review"] == a
        problem(executor.invoke("enqueue", request=request(), **exact(a)), "REVIEW_CLOSED")

        case.call("approve", *decision(b))
        approved = inspect_plan(author, b["plan"], "APPROVED")
        problem(executor.invoke("enqueue", request=request(), **exact(b)), "REVIEW_CHANGED")
        withdrawn = close(case, approved, "WITHDRAW", "SCOPE")
        assert inspect_plan(author, b["plan"], "WITHDRAWN") == withdrawn
        problem(executor.invoke("enqueue", request=request(), **exact(approved)), "REVIEW_CLOSED")
        assert not author.call("tasks")["items"]

        c, _ = send(author, executor, "SWEEP", 3, problem)
        pending = case.call("plans", "--plan", c["plan"], "--review-state", "REQUESTED")["items"]
        assert [p["review"] for p in pending] == [c]
        case.call("approve", *decision(c))
        current = inspect_plan(executor, c["plan"], "APPROVED")
        enqueue = dict(request=request(), **exact(current))
        tasks = executor.call("enqueue", **enqueue)["tasks"]
        assert len(tasks) == 1 and tasks[0]["state"] == "QUEUED"
        case.call(
            "review-close",
            *decision(current),
            "--decision",
            "WITHDRAW",
            "--reason",
            "OTHER",
            error="ALREADY_CONSUMED",
        )
        assert inspect_plan(author, c["plan"], "CONSUMED")["intent"] == "SWEEP"
        events = author.call("events", limit=50)["items"]
        for kind, state, n in (
            ("REVIEW_REQUESTED", "REQUESTED", 3),
            ("REVIEW_DECLINED", "DECLINED", 1),
            ("APPROVAL_WITHDRAWN", "WITHDRAWN", 1),
        ):
            assert sum(e["kind"] == kind and e["state"] == state for e in events) == n
        case.call("restart")
        now = case.call("health")
        assert now["instance"] != health["instance"] and now["mode"] == "PAUSED"
        assert executor.call("enqueue", **enqueue)["tasks"] == tasks
        assert executor.call("request_review", **second)["review"] == b
        assert inspect_plan(executor, b["plan"], "WITHDRAWN") == withdrawn
        assert inspect_plan(author, a["plan"], "DECLINED") == denied
        case.call("revoke", "--grant", keys[0])
        assert not author.rpc("tools/list")["tools"]
        problem(author.invoke("request_review", **source), "GRANT_REVOKED")
        assert [t["id"] for t in executor.call("tasks")["items"]] == [tasks[0]["id"]]
        case.call("revoke", "--grant", keys[1])
        problem(executor.invoke("enqueue", **enqueue), "GRANT_REVOKED")


def main():
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Run with python -I -B without optimization.")
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--source", action="store_true", help="Use this checkout")
    mode.add_argument(
        "--require-wheel", action="store_true", help="Use the selected environment's wheel"
    )
    args = parser.parse_args()
    case = None
    try:
        entry = HELPERS["app"](args.require_wheel)
        with tempfile.TemporaryDirectory(prefix="lm-review-") as folder:
            case = HELPERS["Check"](entry, Path(folder).resolve())
            case.call("init")
            try:
                case.call("start")
                exercise(case)
            finally:
                stage = case.stage
                if (case.home / "runtime.json").exists():
                    assert case.call("stop")["service"] == "STOPPED"
                case.stage = stage
    except Exception:
        stage = case.stage if case else "installation"
        raise SystemExit(f"Review check failed during {stage}") from None
    print(
        json.dumps(
            dict(
                edition="wheel" if args.require_wheel else "source",
                stdio_processes=2,
                requested=3,
                declined=1,
                withdrawn=1,
                consumed=1,
                queued=1,
            )
        )
    )


if __name__ == "__main__":
    main()
