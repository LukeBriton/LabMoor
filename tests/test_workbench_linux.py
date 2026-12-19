"""Exercise HTTP approvals against the detached Linux worker with lost return messages."""

import time
from unittest.mock import patch

import pytest
from test_research_capacity import isolated
from test_research_worker import linux
from test_workbench_http import action, auth, call, live

from labmoor import transport
from labmoor.research import protocol as wire
from labmoor.research import verification, workspace

SLEEPER = b"""import time
print('{"step":1,"loss":0.25}',flush=True)
time.sleep(30)
"""


def lose_reply(app, bearer, operation, params):
    item = action(app, bearer, "review", operation=operation, params=params)
    body = dict(action="approve", args=dict(id=item["id"], digest=item["digest"]))
    status, failure = call(app, body=body, bearer=bearer)
    assert status == 400 and failure == dict(error="SSH_TIMEOUT")
    assert call(app, body=body, bearer=bearer)[1] == dict(error="APPROVAL_CLOSED")


def recover(app, bearer, plan, operation="status"):
    args = dict(run=plan["run"])
    if operation == "sync":
        args["names"] = ["stdout", "stderr"]
    item = action(app, bearer, "review", operation=operation, params=args)
    assert item["attempt"] == plan["attempt"]
    row = action(app, bearer, "approve", id=item["id"], digest=item["digest"])
    assert row["run"] == plan["run"] and row["attempt"] == plan["attempt"]
    return action(app, bearer, "detail", run=row["run"])


@linux
@pytest.mark.parametrize("mode", ["native", "external-overlay"])
def test_reopen_after_missing_submit_and_cancel_ack(tmp_path, mode):
    root = tmp_path.resolve()
    home = root / "controller"
    project = root / "source"
    project.mkdir()
    (project / "train.py").write_bytes(SLEEPER)
    sent = []
    with isolated(home, root / "scratch", mode=mode):
        workspace.register(home, "training", project, ["train.py"])
        local_run = transport._run

        def cut(argv, payload, timeout, **opts):
            packet = wire.parse(payload.split(b"\n", 1)[1], wire.REQUEST)
            op = packet["op"]
            sent.append(op)
            proc, response = local_run(argv, payload, timeout, **opts)
            if op in ("submit", "cancel"):
                # Only discard a real acknowledgement after the worker actually handled it.
                actual = wire.response(packet, response.checked())
                assert actual["events"][0]["kind"] == "accepted"
                if op == "cancel":
                    assert actual["pending"]
                return proc, transport.Capture(b"", b"", None, "SSH_TIMEOUT", sent=True)
            return proc, response

        with patch.object(transport, "_run", new=cut):
            with live(home) as app:
                token = auth(app)
                key = action(app, token, "index")["nodes"][0]["key"]
                settings = workspace.defaults("training", ["train.py"], "train.py", [key])
                settings.update(seconds=40, memory_mib=512)
                plan = action(app, token, "plan", settings=settings)
                assert plan["can_launch"]
                params = dict(plan=plan["id"], confirm=plan["confirm"])
                lose_reply(app, token, "launch", params)
            with live(home) as app:
                token = auth(app)
                index = action(app, token, "index")
                (path,) = index["connections"]["nodes"]
                assert path["mode"] == mode and path["state"] == "FAILED" and path["last_ok"]
                assert index["connections"]["external_only"] == (mode == "external-overlay")
                (row,) = index["runs"]
                assert index["counts"]["uncertain"] == 1 and index["plans"] == []
                assert row["held"] and row["phase"] == "AMBIGUOUS" and row["execution"] == "UNKNOWN"
                assert not row["can_cancel"] and row["attempt"] == plan["attempt"]
                deadline = time.monotonic() + 15
                while True:
                    view = recover(app, token, plan)
                    if view["can_cancel"]:
                        break
                    assert view["held"] and time.monotonic() < deadline
                    time.sleep(0.1)
                assert view["execution"] == "RUNNING" and view["started_at"]
                while True:
                    view = recover(app, token, plan, "sync")
                    if view["logs"]["stdout"]["samples"]:
                        break
                    assert time.monotonic() < deadline
                    time.sleep(0.1)
                assert view["logs"]["stdout"]["samples"] == [dict(step=1, loss=0.25)]
                lose_reply(app, token, "cancel", dict(run=plan["run"]))
            with live(home) as app:
                token = auth(app)
                (row,) = action(app, token, "index")["runs"]
                assert row["control"] == "CANCEL_REQUESTED" and row["execution"] == "RUNNING"
                assert row["held"] and row["needs_check"] and not row["can_cancel"]
                repeat = dict(
                    action="review", args=dict(operation="cancel", params=dict(run=row["run"]))
                )
                assert call(app, body=repeat, bearer=token)[1] == dict(error="CANCEL_UNVERIFIED")
                deadline = time.monotonic() + 12
                while True:
                    view = recover(app, token, plan)
                    if not view["held"]:
                        break
                    assert time.monotonic() < deadline
                    time.sleep(0.1)
                assert view["execution"] == "CANCELLED" and view["code"] == -15
                assert view["reason"] == "cancel_requested" and view["signal"] == "signal_sent"
                kinds = [event["kind"] for event in view["events"]]
                assert kinds.count("spawn") == kinds.count("started") == kinds.count("exited") == 1
                final = recover(app, token, plan, "sync")
                assert final["verified"] == 2 and final["finished_at"]
                index = action(app, token, "index")
                assert index["counts"]["cancelled"] == 1
                assert index["connections"]["nodes"][0]["state"] == "OK"
            assert sent.count("submit") == sent.count("cancel") == 1
            assert verification.verify(home)["ok"]
