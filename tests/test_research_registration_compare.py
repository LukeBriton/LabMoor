"""Historical comparisons and current reuse need different registration evidence."""

from pathlib import Path
from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_control import peer as peer
from test_research_reading import begin, finish
from test_research_verification import offline_state
from test_research_worker import SAMPLE

from labmoor import transport
from labmoor.private import Problem, encode
from labmoor.research import (
    comparison,
    control,
    drafts,
    offline,
    records,
    source_review,
    variants,
    views,
    workspace,
)
from labmoor.workbench.service import Service


def completed(peer, seed):
    peer.events = []
    peer.live = True
    peer.pending = False
    peer.input["argv"] = ["--seed", str(seed)]
    run = begin(peer)
    peer.payloads["metrics.json"] = encode(dict(split="test", samples=8, loss=seed / 4))
    finish(peer, run)
    control.recover(peer.home, run, "read", peer.recovery(run), names=["metrics.json"])
    return run


@pytest.fixture
def registration_pair(peer):
    first = completed(peer, 1)
    root = peer.home.parent / "同名项目的新目录"
    root.mkdir()
    (root / "run.py").write_bytes(SAMPLE)
    workspace.register(peer.home, "example", root, ["run.py"])
    second = completed(peer, 2)
    with patch.object(transport, "_run", side_effect=AssertionError) as send:
        yield first, second
        send.assert_not_called()


def items(*runs):
    return [dict(run=run, metric=None) for run in runs]


def test_same_name_same_snapshot_new_root_preserves_values_only(peer, registration_pair, capsys):
    first, second = registration_pair
    home = peer.home
    app = Service(home)
    before = offline_state(home)
    try:
        with patch.object(records, "load", wraps=records.load) as loads:
            api = app.handle("compare", dict(items=items(first, second)))
        cli = call(capsys, home, "compare", "--run", first, "--run", second)
        assert api["comparison"] == cli["comparison"]
        assert [row["project_scope"] for row in cli["sources"]] == [
            row["project_scope"] for row in api["experiments"]
        ]
        result = api["comparison"]
        assert result["warnings"] == ["DIFFERENT_REGISTRATION"]
        assert result["snapshots_match"] and result["environments_match"]
        loss = next(row for row in result["rows"] if row["field"] == "loss")
        assert loss["values"] == [0.25, 0.5] and loss["deltas"] is None
        assert len({call.args[0] for call in loads.call_args_list}) == 1
        assert len({row["project_scope"] for row in api["experiments"]}) == 2
        assert "同名项目的新目录".encode() not in encode([api, cli])
        assert str(home.parent) not in str([api, cli])
        assert app.handle("snapshot", dict(run=first))["current"]["count"] == 1
        for run, against in ((first, second), (second, first)):
            with pytest.raises(Problem, match="PROJECT_CHANGED"):
                app.handle("snapshot", dict(run=run, against=against))
    finally:
        app.reader.close()
    assert offline_state(home) == before


def test_historical_pair_stays_comparable_after_allowlist_change(peer):
    first, second = completed(peer, 1), completed(peer, 2)
    home = peer.home
    root = Path(workspace.stored(home, "projects", "example")["root"])
    (root / "未选.py").write_bytes(b"x = 1\n")
    workspace.register(home, "example", root, ["run.py", "未选.py"])
    third = completed(peer, 3)
    with (
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(workspace, "select", side_effect=AssertionError),
        patch.object(workspace, "frozen", side_effect=AssertionError),
    ):
        before = offline_state(home)
        report = comparison.select(home, items(second, first))["comparison"]
        assert not report["warnings"] and report["baseline"] == second
        loss = next(row for row in report["rows"] if row["field"] == "loss")
        assert loss["deltas"] == [0, -0.25]
        assert (
            source_review.inspect(home, dict(run=first, against=second))["changes"]["unchanged"]
            == 1
        )
        mixed = comparison.select(home, items(first, third, second))["comparison"]
        assert mixed["warnings"] == ["DIFFERENT_REGISTRATION"] and mixed["snapshots_match"]
        assert all(row["deltas"] is None for row in mixed["rows"])
        with pytest.raises(Problem, match="PROJECT_CHANGED"):
            source_review.inspect(home, dict(run=third, against=first))
        assert offline_state(home) == before


def test_unknown_registration_does_not_link_runs_or_allow_reuse(peer):
    first, second = completed(peer, 1), completed(peer, 2)
    home = peer.home
    with records.transaction(home) as db:
        db.execute("DELETE FROM audit WHERE operation='research-projects' AND subject='example'")
    with patch.object(transport, "_run", side_effect=AssertionError):
        result = comparison.select(home, items(first, second))
        assert all(d["project_scope"] is None for d in result["experiments"])
        assert result["comparison"]["warnings"] == ["REGISTRATION_UNKNOWN"]
        assert all(row["deltas"] is None for row in result["comparison"]["rows"])
        with pytest.raises(Problem, match="PROJECT_CHANGED"):
            source_review.inspect(home, dict(run=first, against=second))
        with pytest.raises(Problem, match="REVIEW_REQUIRED"):
            control.prepare(home, peer.input, baseline=result["experiments"][0]["source"])


def test_reuse_requires_current_registration_before_reading_files(peer, registration_pair):
    first, _ = registration_pair
    home = peer.home
    detail = views.detail(home, first)
    source = detail["source"]
    with offline.view(home) as db:
        prior = db.execute("SELECT COUNT(*) FROM research_plans").fetchone()
    with (
        patch.object(workspace, "select", side_effect=AssertionError),
        patch.object(workspace, "frozen", side_effect=AssertionError),
    ):
        for mode in ("frozen", "current"):
            base = dict(source, mode=mode)
            with pytest.raises(Problem, match="REVIEW_REQUIRED"):
                control.prepare(home, peer.input, baseline=base)
            with pytest.raises(Problem, match="REVIEW_REQUIRED"):
                drafts.save(home, detail["settings"], baseline=base)
    with offline.view(home) as db:
        assert db.execute("SELECT COUNT(*) FROM research_plans").fetchone() == prior
    workspace.register(home, "example", home.parent / "项目", ["run.py"])
    assert control.prepare(home, peer.input, baseline=source)["prior"]["source"] == source


def test_frozen_draft_variants_cannot_be_retargeted(peer):
    home = peer.home
    run = completed(peer, 1)
    detail = views.detail(home, run)
    draft = drafts.save(home, detail["settings"], baseline=detail["source"])
    project = workspace.stored(home, "projects", "example")
    root = Path(project["root"])
    (root / "另一个文件.py").write_bytes(b"# extra\n")
    workspace.register(home, "example", root, ["另一个文件.py", "run.py"])
    with (
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(workspace, "frozen", side_effect=AssertionError),
        pytest.raises(Problem, match="REVIEW_REQUIRED"),
    ):
        variants.prepare(home, draft["id"], draft["confirm"], 2, ["2", "3"])


@pytest.mark.parametrize("fault", ["new-root", "more-files", "missing", "malformed", "rolled-back"])
def test_pending_plan_reuse_checks_registration_before_reads_but_allows_withdrawal(peer, fault):
    home = peer.home
    parent, confirm, _ = peer.prepare()
    key = parent["id"]
    root = Path(workspace.stored(home, "projects", "example")["root"])
    if fault in ("new-root", "rolled-back"):
        new = home.parent / "更改登记"
        new.mkdir()
        (new / "run.py").write_bytes(SAMPLE)
        workspace.register(home, "example", new, ["run.py"])
    if fault == "more-files":
        (root / "extra.py").write_bytes(b"# another allowed file\n")
        workspace.register(home, "example", root, ["run.py", "extra.py"])
    if fault in ("missing", "malformed", "rolled-back"):
        with records.transaction(home) as db:
            where = "WHERE operation='research-projects' AND subject='example'"
            if fault == "malformed":
                db.execute("UPDATE audit SET outcome='not-a-binding' " + where)
            else:
                db.execute(
                    "DELETE FROM audit WHERE rowid=(SELECT max(rowid) FROM audit " + where + ")"
                )
    with (
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(workspace, "select", side_effect=AssertionError),
        patch.object(workspace, "frozen", side_effect=AssertionError),
    ):
        with pytest.raises(Problem, match="REVIEW_REQUIRED"):
            variants.prepare(home, key, confirm, 2, ["2", "3"])
        with pytest.raises(Problem, match="DRAFT_CHANGED"):
            drafts.change(home, "replan", key, confirm)
        with offline.view(home) as db:
            assert db.execute("SELECT id FROM research_plans").fetchall() == [(key,)]
            assert not records.keys(db)
        assert drafts.change(home, "withdraw", key, confirm) == dict(closed=key, plan=None)
        with pytest.raises(Problem, match="PLAN_CLOSED"):
            variants.prepare(home, key, confirm, 2, ["2", "3"])


def test_withdrawal_still_requires_the_ledger_owner(peer):
    home = peer.home
    parent, confirm, _ = peer.prepare()
    key = parent["id"]
    with records.transaction(home) as db:
        db.execute("UPDATE audit SET actor='other' WHERE operation='research-projects'")
    with (
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(workspace, "select", side_effect=AssertionError),
    ):
        with pytest.raises(Problem, match="OPERATOR_MISMATCH"):
            variants.prepare(home, key, confirm, 2, ["2", "3"])
        for operation in ("withdraw", "replan"):
            with pytest.raises(Problem, match="OPERATOR_MISMATCH"):
                drafts.change(home, operation, key, confirm)


def test_restoring_audited_original_binding_allows_replanning_without_inheriting_approval(peer):
    home = peer.home
    parent, confirm, _ = peer.prepare()
    root = Path(workspace.stored(home, "projects", "example")["root"])
    (root / "other.py").write_bytes(b"# new\n")
    workspace.register(home, "example", root, ["other.py"])
    workspace.register(home, "example", root, ["run.py"])
    with patch.object(transport, "_run", side_effect=AssertionError):
        batch = variants.prepare(home, parent["id"], confirm, 2, ["2", "3"])
        replacement = drafts.change(home, "replan", parent["id"], confirm)["plan"]
        assert replacement["previous_plan"] == parent["id"]
        assert replacement["confirm"] != confirm
        assert len({confirm, *(records.plan_digest(plan) for plan in batch)}) == 3
        with offline.view(home) as db:
            assert not records.keys(db)
