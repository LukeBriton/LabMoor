"""Same names, same bytes and different registrations in the local operator views."""

from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_control import peer as peer
from test_research_reading import begin, finish
from test_research_verification import offline_state
from test_research_worker import SAMPLE

from labmoor import transport
from labmoor.private import Problem, digest
from labmoor.research import control, onboarding, records, sync_tasks, views, working, workspace
from labmoor.workbench.service import Service


@pytest.fixture
def moved(peer):
    first = begin(peer)
    finish(peer, first)
    control.recover(peer.home, first, "read", peer.recovery(first), names=["stdout"])
    other = peer.home.parent / "第二个来源"
    other.mkdir()
    (other / "run.py").write_bytes(SAMPLE)
    workspace.register(peer.home, "example", other, ["run.py"])
    workspace.register(peer.home, "alias", other, ["run.py"])
    peer.events = []
    peer.live = True
    peer.pending = False
    peer.update()
    second = begin(peer)
    with patch.object(transport, "_run", side_effect=AssertionError) as transport_call:
        yield first, second
        transport_call.assert_not_called()


def test_operator_groups_are_audited_and_not_inferred_from_snapshot_or_name(peer, moved):
    first, second = moved
    data = views.index(peer.home)
    latest, older = data["runs"]
    assert latest["run"] == second and older["run"] == first
    assert latest["snapshot"] == older["snapshot"]
    current = {item["name"]: item for item in data["projects"]}
    assert current["alias"]["key"] == current["example"]["key"]
    assert current["example"]["project_scope"] == latest["project_scope"]
    keys = [latest["project_scope"], older["project_scope"], current["alias"]["project_scope"]]
    assert len(set(keys)) == 3 and all(len(key) == 64 for key in keys)
    assert current["example"]["key"] not in keys
    groups = {item["project_scope"]: item for item in data["project_groups"]}
    assert groups[keys[0]]["current"] and groups[keys[0]]["latest"] == second
    assert groups[keys[0]]["held"] == groups[keys[0]]["runs"] == 1
    assert not groups[keys[1]]["current"] and groups[keys[1]]["latest"] == first
    assert groups[keys[1]]["sync"]["verified"] == 1 and not groups[keys[1]]["held"]
    assert groups[keys[2]]["current"] and not groups[keys[2]]["runs"]
    assert data["sync"]["total"] == sum(group["sync"]["total"] for group in groups.values())
    assert "第二个来源" not in str(data) and str(peer.home.parent) not in str(data)
    assert views.detail(peer.home, first)["project_scope"] == older["project_scope"]
    (peer.home.parent / "第二个来源" / "run.py").write_bytes(SAMPLE + b"\n")
    refreshed = views.index(peer.home)
    assert refreshed["project_groups"] == data["project_groups"]


def test_live_working_comparison_cannot_target_a_different_registration(peer, moved):
    first, second = moved
    with pytest.raises(Problem, match="PROJECT_CHANGED"):
        working.review(peer.home, "example", None, first)
    assert working.review(peer.home, "example", None, second)["changes"]["unchanged"] == 1
    root = peer.home.parent / "第二个来源"
    (root / "extra.py").write_bytes(b"x = 2\n")
    workspace.register(peer.home, "example", root, ["run.py", "extra.py"])
    with pytest.raises(Problem, match="PROJECT_CHANGED"):
        working.review(peer.home, "example", ["run.py"], second)
    workspace.register(peer.home, "example", peer.home.parent / "项目", ["run.py"])
    assert working.review(peer.home, "example", None, first)["changes"]["unchanged"] == 1


def test_run_and_registration_are_intersected_before_file_counts_and_paging(
    peer, moved, monkeypatch
):
    first, second = moved
    new, old = [row["project_scope"] for row in views.index(peer.home)["runs"]]
    monkeypatch.setattr(sync_tasks, "PAGE", 2)
    app = Service(peer.home)
    try:
        args = dict(mode="pending", run=None, page=5, project_scope=old)
        result = app.handle("sync-list", args)
        assert result["count"] == 3 and result["counts"]["all"] == 4
        assert result["counts"]["verified"] == 1 and result["totals"]["total"] == 4
        assert result["page"] == result["last"] == 1 and len(result["items"]) == 1
        assert result["items"][0]["run"] == first
        assert result["items"][0]["project_scope"] == result["project_scope"] == old
        assert app.handle("sync-list", dict(args, run=first)) == dict(result, run=first)
        for wrong in (dict(run=second), dict(project_scope=digest("missing"))):
            with pytest.raises(Problem, match="PROJECT_CHANGED"):
                app.handle("sync-list", dict(args, **wrong))
        for bad in ("", True, [], new[:8], "../outside"):
            with pytest.raises(Problem):
                app.handle("sync-list", dict(args, project_scope=bad))
        assert app.handle("sync-list", dict(args, project_scope=new))["count"] == 4
        assert app.handle("sync-list", dict(mode="all", run=None, page=0))["count"] == 8
    finally:
        app.reader.close()


def test_files_cli_matches_the_operator_index_without_writing(peer, moved, capsys):
    first, second = moved
    new, old = [row["project_scope"] for row in views.index(peer.home)["runs"]]
    before = offline_state(peer.home)

    def files(*args):
        return call(capsys, peer.home, "files", *args)["files"]

    page = files("--project", "example", "--filter", "log")
    assert page["project_scope"] == new and page["count"] == 2
    assert {item["run"] for item in page["items"]} == {second}
    assert not files("--project", "alias")["count"]
    saved = files("--project-scope", old, "--run", first, "--page", 1, "--filter", "verified")
    assert saved["count"] == 1 and saved["items"][0]["name"] == "stdout"
    for args in (("--project", "example", "--run", first), ("--project", "absent")):
        assert (
            call(capsys, peer.home, "files", *args, status=3)["error"]["code"] == "PROJECT_CHANGED"
        )
    assert offline_state(peer.home) == before


def test_lost_registration_cannot_be_guessed_from_a_newer_record(peer, moved, capsys):
    first, second = moved
    with records.transaction(peer.home) as db:
        db.execute("DELETE FROM audit WHERE operation='research-projects' AND subject='example'")
    data = views.index(peer.home)
    assert data["sync"]["total"] == 8
    assert [row["project_scope"] for row in data["runs"]] == [None, None]
    assert [group["name"] for group in data["project_groups"]] == ["alias"]
    for run in (first, second):
        assert sync_tasks.listing(peer.home, "all", 0, run)["count"] == 4
    error = call(capsys, peer.home, "files", "--project", "example", status=3)["error"]
    assert error["code"] == "PROJECT_CHANGED"


def test_files_cli_does_not_initialize_a_controller_or_create_folders(tmp_path, capsys):
    home = tmp_path / "未登记"
    assert call(capsys, home, "files", status=3)["error"]["code"] == "LEDGER_MISSING"
    assert not home.exists()
    onboarding.create(home)
    before = set(home.rglob("*"))
    assert not call(capsys, home, "files")["files"]["count"]
    assert call(capsys, home, "files", "--project", "absent", status=3)["error"]
    assert set(home.rglob("*")) == before
