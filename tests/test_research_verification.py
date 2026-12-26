"""Read-only recovery evidence. Mutations here touch disposable synthetic records only."""

import hashlib
import json
import sqlite3
from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_control import peer as peer
from test_research_reading import begin, finish

from labmoor import transport
from labmoor.execution import codec, controller
from labmoor.private import Problem, digest, encode
from labmoor.research import access, control, deployment, offline, onboarding, records, verification
from labmoor.workbench.service import Service


def ledger(home):
    return home / "execution" / "ledger.sqlite3"


def offline_state(home):
    return {
        p.relative_to(home): (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
        for p in home.rglob("*")
        if p.is_file()
    }


def collected(peer):
    run = begin(peer)
    finish(peer, run)
    control.recover(
        peer.home, run, "read", peer.recovery(run), names=["stdout", "stderr", "metrics.json"]
    )
    return run


def test_empty_controller_does_not_initialize(tmp_path):
    home = tmp_path / "only #1 控制端"
    with pytest.raises(Problem, match="LEDGER_MISSING"):
        verification.verify(home)
    assert not home.exists()
    onboarding.create(home)
    assert verification.verify(home)["runs"] == []
    with offline.view(home) as db:
        with pytest.raises(sqlite3.OperationalError):
            db.execute("DROP TABLE research_runs")
    assert verification.verify(home)["ok"]


def test_offline_reopens_without_credential_access(peer, capsys):
    home = peer.home
    run = collected(peer)
    original = offline_state(home)
    with (
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(controller, "binding", side_effect=AssertionError),
        patch("labmoor.research.workspace.select", side_effect=AssertionError),
        patch.object(records, "transaction", side_effect=AssertionError),
    ):
        service = Service(home)
        report = service.handle("verify", dict(run=run))
        full = call(capsys, home, "verify")["verification"]
        assert report["ok"] and report["totals"] == full["totals"]
        assert report["totals"] == dict(
            verified=3,
            partial=0,
            local_bytes=3 * len(peer.raw),
            checkpoints=1,
            remaining=0,
            unavailable=0,
            truncated=0,
        )
        assert len(report["runners"]) == len(report["runs"]) == 1
        item = report["runs"][0]
        assert item["phase"] == "SUCCEEDED" and not item["reconcile"]
        assert not any(
            s in json.dumps(report)
            for s in (
                peer.host.user,
                peer.host.id,
                peer.host.address,
                "metrics.json",
                "/fixture",
                "epoch.pt",
                "argv",
            )
        )
        for body in (
            dict(path="other"),
            dict(run=None),
            dict(run=codec.identifier()),
            dict(run=".."),
        ):
            with pytest.raises(Problem):
                service.handle("verify", body)
    assert original == offline_state(home)


def test_unfinished_run_and_remote_only(peer):
    run = begin(peer)
    control.recover(peer.home, run, "read", peer.recovery(run), names=["stdout"])
    report = verification.verify(peer.home)
    assert report["ok"] and report["totals"]["partial"] == 1
    assert report["totals"]["verified"] == 0
    finish(peer, run)
    report = verification.verify(peer.home, run)
    assert report["ok"] and report["totals"]["checkpoints"] == 1
    assert report["totals"]["remaining"] == 3 and report["totals"]["verified"] == 0


def test_unsent_and_uncertain_are_not_retried(peer):
    plan, confirm, grant = peer.prepare()
    control.reservation(peer.home, plan["id"], confirm, grant)
    original = list(peer.commands)
    report = verification.verify(peer.home)
    assert report["ok"] and report["runs"][0]["reconcile"]
    assert report["runs"][0]["phase"] == "PREPARING"
    control.abandon_unsent(peer.home, plan["run"])
    report = verification.verify(peer.home)
    assert report["ok"] and not report["runs"][0]["reconcile"]
    assert report["runs"][0]["phase"] == "NOT_SENT" and peer.commands == original


@pytest.mark.parametrize(
    "fault", ["missing", "duplicate", "actor", "digest", "timestamp", "late", "body"]
)
def test_original_issuance_is_unique_and_bound_to_the_approval(peer, fault):
    home = peer.home
    run = begin(peer)
    _, entry = control.existing(home, run)
    key = entry["approval"]["grant"]
    access.revoke(home, key)
    assert verification.verify(home, run)["ok"]
    with records.transaction(home) as db:
        where = " WHERE subject=? AND operation='research-authority'"
        if fault == "missing":
            db.execute("DELETE FROM audit" + where, (key,))
        elif fault == "duplicate":
            db.execute("INSERT INTO audit SELECT * FROM audit" + where, (key,))
        elif fault == "actor":
            db.execute("UPDATE audit SET actor=?" + where, (digest("other"), key))
        elif fault == "digest":
            db.execute("UPDATE audit SET outcome=?" + where, (digest("other"), key))
        elif fault == "timestamp":
            db.execute("UPDATE audit SET at='invalid'" + where, (key,))
        elif fault == "late":
            db.execute("UPDATE audit SET at=?" + where, (entry["submission"]["expires"], key))
        else:
            body = db.execute("SELECT body FROM research_grants WHERE id=?", (key,)).fetchone()[0]
            db.execute("UPDATE research_grants SET body=? WHERE id=?", (body + b" ", key))
    with patch.object(transport, "_run", side_effect=AssertionError):
        report = verification.verify(home, run)
    assert not report["ok"] and report["runs"][0]["issues"] == ["APPROVAL_RECORD"]


@pytest.mark.parametrize(
    ("fault", "expected"),
    [
        ("source", "SNAPSHOT_UNAVAILABLE"),
        ("content", "OUTPUT_CHANGED"),
        ("grant", "APPROVAL_RECORD"),
        ("preflight", "SEND_FENCE"),
        ("events", "LEDGER_CONFLICT"),
        ("archive", "RUNNER_REVIEW"),
        ("unknown-output", "OUTPUT_CHANGED"),
        ("deployment", "DEPLOYMENT_MISSING"),
    ],
)
def test_integrity_failures_never_repair_or_dispatch(peer, capsys, fault, expected):
    home = peer.home
    run = collected(peer)
    with records.transaction(home) as db:
        plan, entry = records.load(db, run)
        if fault == "source":
            (home / "research" / "snapshots" / plan["snapshot"]).unlink()
        elif fault == "content":
            db.execute("UPDATE research_segments SET body=?", (b"bad",))
        elif fault == "grant":
            db.execute("DELETE FROM research_grants WHERE id=?", (entry["approval"]["grant"],))
        elif fault == "preflight":
            entry["preflight"]["observed"]["cpu"] = 0
            db.execute("UPDATE research_runs SET digest=?,body=?", (digest(entry), encode(entry)))
        elif fault == "events":
            entry["status"]["events"][0]["kind"] = "wrong"
            db.execute("UPDATE research_runs SET digest=?,body=?", (digest(entry), encode(entry)))
        elif fault == "archive":
            next((home / "research" / "archives").glob("*.pyz")).write_bytes(b"broken")
        elif fault == "unknown-output":
            db.execute("UPDATE research_segments SET name='unexpected' WHERE name='stdout'")
        elif fault == "deployment":
            db.execute("DELETE FROM research_deployments")
    before = offline_state(home)
    with patch.object(transport, "_run", side_effect=AssertionError):
        data = call(capsys, home, "verify", "--run", run, status=5)
        assert data["error"]["code"] == "LOCAL_CHECK_FAILED"
        report = data["verification"]
        assert not report["ok"] and expected in report["runs"][0]["issues"]
        assert not verification.verify(home)["ok"]
    assert before == offline_state(home)


def test_unreferenced_data_and_local_program_drift(peer):
    run = collected(peer)
    with records.transaction(peer.home) as db:
        db.execute("INSERT INTO research_segments VALUES('unknown','unknown',0,0,0,0)")
    assert verification.verify(peer.home)["issues"] == ["ORPHAN_SEGMENTS"]
    assert verification.verify(peer.home, run)["ok"]
    with patch.object(deployment, "command", return_value="changed"):
        report = verification.verify(peer.home, run)
    assert not report["ok"] and report["runners"][0]["issues"] == ["RUNNER_CHANGED"]


def test_missing_research_tables_are_not_migrated(tmp_path):
    home = tmp_path / "old"
    from labmoor.execution import ledger as historical

    with historical.transaction(home):
        pass
    before = offline_state(home)
    with pytest.raises(Problem, match="RESEARCH_LEDGER_MISSING"):
        verification.verify(home)
    assert before == offline_state(home)


def test_ledger_cannot_be_reopened_through_link(tmp_path):
    import os

    home = tmp_path / "one"
    onboarding.create(home)
    alias = tmp_path / "alias"
    (alias / "execution").mkdir(parents=True, mode=0o700)
    os.link(ledger(home), ledger(alias))
    for root in [home, alias]:
        with pytest.raises(Problem, match="UNSAFE_PATH"):
            verification.verify(root)
