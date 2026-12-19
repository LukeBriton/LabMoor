"""Inspect the exact recorded file list independent of mutable working paths or remote state."""

from copy import deepcopy
from datetime import timedelta
from hashlib import sha256
from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_control import capacity
from test_research_control import peer as peer
from test_research_provenance import completed, current_file

from labmoor import state, transport
from labmoor.execution import codec
from labmoor.private import Problem, digest, encode
from labmoor.research import access, control, offline, records, source_review, workspace
from labmoor.research.exposure import Catalog
from labmoor.workbench.service import Service


def test_compare_saved_manifests_when_every_working_file_has_changed(peer, capsys):
    main = current_file(peer)
    root = main.parent
    (root / "data.py").write_bytes(b"version=3\n")
    (root / "old.py").write_bytes(b"# old")
    (root / "参数 甲.py").write_bytes(b"# updated")
    peer.input["files"] = ["old.py", "data.py", "run.py"]
    workspace.register(peer.home, "example", root, [*peer.input["files"], "参数 甲.py"])
    expected = b"version=3\n# old" + main.read_bytes()
    with patch("test_research_control.SAMPLE", expected):
        previous = completed(peer)
    original = main.read_bytes()
    changed = b"print('reviewed independently')\n"
    main.write_bytes(changed)
    settings = dict(peer.input, files=["参数 甲.py", "run.py", "data.py"])
    plan = control.prepare(peer.home, settings, baseline=dict(previous["source"], mode="current"))
    assert plan["ready"]
    service = Service(peer.home)
    args = dict(plan=plan["id"], confirm=records.plan_digest(plan))
    review = service.handle("review", dict(operation="launch", params=args))
    assert review["manifest"]["current"]["confirm"] == review["plan"]["confirm"]
    for name in ["old.py", *settings["files"]]:
        (root / name).write_bytes(b"print('later')\n")
    with (
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(workspace, "select", side_effect=AssertionError),
        patch.object(workspace, "frozen", side_effect=AssertionError),
        patch.object(records, "transaction", side_effect=AssertionError),
    ):
        value = service.handle("snapshot", dict(plan=plan["id"]))
        assert value == review["manifest"]
        assert (
            value
            == call(
                capsys, peer.home, "snapshot", "--plan", plan["id"], "--against", previous["run"]
            )["snapshot"]
        )
        assert value["changes"] == dict(added=1, removed=1, unchanged=1, modified=1)
        files = {row["path"]: row for row in value["files"]}
        assert files["data.py"]["change"] == "unchanged"
        assert files["old.py"]["after"] is None and files["old.py"]["change"] == "removed"
        assert files["参数 甲.py"]["before"] is None and files["参数 甲.py"]["change"] == "added"
        assert files["run.py"]["before"] == dict(
            bytes=len(original), sha256=sha256(original).hexdigest()
        )
        assert files["run.py"]["after"] == dict(
            bytes=len(changed), sha256=sha256(changed).hexdigest()
        )
        assert value["current"]["count"] == value["baseline"]["count"] == 3
        assert value["baseline"]["snapshot"] == previous["snapshot"]
        assert not any(
            s in encode(value) for s in (b"later", b"independently", str(root).encode(), b"argv")
        )
        with pytest.raises(Problem, match="APPROVAL_MISMATCH"):
            source_review.inspect(peer.home, {"plan": plan["id"]}, confirm=digest("stale"))
    # Inspecting a saved manifest cannot discharge the launch-time input check.
    sent = list(peer.commands)
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        service.handle("approve", dict(id=review["id"], digest=review["digest"]))
    assert sent == peer.commands


def test_run_and_unique_plan_references(peer, capsys):
    first = completed(peer)
    existing = call(capsys, peer.home, "snapshot", "--run", first["run"])["snapshot"]
    assert not existing["changes"] and existing["baseline"] is None
    assert existing["current"]["plan"] == first["source"]["plan"]
    assert existing["files"][0]["change"] is None
    peer.events = []
    peer.live = True
    second = completed(peer)
    comparison = Service(peer.home).handle(
        "snapshot", dict(run=second["run"], against=first["run"])
    )
    assert comparison["changes"] == dict(added=0, removed=0, modified=0, unchanged=1)
    assert comparison["current"]["plan"] != comparison["baseline"]["plan"]
    assert comparison["current"]["snapshot"] == comparison["baseline"]["snapshot"]
    alias = "separate"
    workspace.register(peer.home, alias, current_file(peer).parent, peer.input["files"])
    outside = control.prepare(peer.home, dict(peer.input, project=alias))
    with pytest.raises(Problem, match="PROJECT_CHANGED"):
        source_review.inspect(peer.home, dict(plan=outside["id"], against=first["run"]))


def test_waiting_manifests_and_older_blocked_plans(peer):
    past = (state.now() - timedelta(seconds=130)).isoformat()
    access.keep(peer.home, peer.host, "system", peer.binding, capacity(), at=past)
    waiting = control.prepare(peer.home, peer.input)
    assert waiting["contract"] is None
    assert source_review.inspect(peer.home, dict(plan=waiting["id"]))["current"]["count"] == 1
    old = dict(waiting, id=codec.identifier(), run=codec.identifier(), attempt=codec.identifier())
    old.pop("waiting_manifest")
    with records.transaction(peer.home) as db:
        records.save_plan(db, old)
    with pytest.raises(Problem, match="MANIFEST_UNAVAILABLE"):
        source_review.inspect(peer.home, dict(plan=old["id"]))
    peer.update()
    now = control.prepare(
        peer.home,
        peer.input,
        baseline=dict(
            plan=old["id"],
            confirm=records.plan_digest(old),
            snapshot=old["snapshot"],
            mode="current",
        ),
    )
    report = source_review.inspect(peer.home, dict(plan=now["id"]))
    assert report["baseline"]["count"] is None and report["changes"] is None
    assert report["files"][0]["change"] is None
    assert report["current"]["count"] == 1


@pytest.mark.parametrize("fault", ["size", "settings", "path", "snapshot", "scope"])
def test_mismatched_or_protected_manifest_does_not_render(peer, fault):
    plan = control.prepare(peer.home, peer.input)
    cat = Catalog(peer.home)
    current = deepcopy(plan)
    if fault == "size":
        current["contract"]["inputs"]["manifest"]["files"][0]["bytes"] += 1
    elif fault == "settings":
        current["settings"]["files"] = ["other.py"]
    elif fault == "path":
        current["contract"]["inputs"]["manifest"]["files"][0]["path"] = "../outside"
    elif fault == "scope":
        cat.protected.add("run.py")
    else:
        current["contract"]["snapshot"] = digest("other")
    with pytest.raises(Problem):
        source_review.compare(cat, current, None)


@pytest.mark.parametrize(
    "args",
    [
        {},
        {"run": "../path"},
        {"run": None},
        {"plan": 55},
        {"plan": codec.identifier(), "run": codec.identifier()},
        {"plan": codec.identifier(), "against": None},
        {"run": codec.identifier(), "root": "/private"},
    ],
)
def test_reject_path_and_ambiguous_reference_before_opening_ledger(peer, args):
    with patch.object(offline, "view", side_effect=AssertionError), pytest.raises(Problem):
        Service(peer.home).handle("snapshot", args)
