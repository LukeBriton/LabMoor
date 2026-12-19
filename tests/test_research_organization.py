"""Optional local labels, priorities and retry lineage cannot grant or repeat an execution."""

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import pytest
from test_research_control import peer as peer
from test_research_reading import begin, finish

from labmoor import transport
from labmoor.private import Problem, digest
from labmoor.research import control, drafts, organization, records, verification, views
from labmoor.workbench.service import Service


def change(detail, **values):
    return dict(
        kind="run",
        item=detail["run"],
        confirm=detail["submission"],
        stamp=detail["organization"]["stamp"],
        values={**dict(tags=["基线", "cuda-1"], note="保留原始对照", archived=False), **values},
    )


def test_annotations_use_expected_revision_and_keep_execution_facts(peer):
    run = begin(peer)
    api = Service(peer.home)
    detail = api.handle("detail", dict(run=run))
    assert detail["accepted_at"] and detail["started_at"] and not detail["can_retry"]
    with pytest.raises(Problem, match="ACTIVE_EXPERIMENT"):
        api.handle("organize", change(detail, archived=True))
    original = control.existing(peer.home, run)
    with patch.object(transport, "_run", side_effect=AssertionError):
        saved = api.handle("organize", change(detail))
        assert saved["stamp"] and saved == views.detail(peer.home, run)["organization"]
        with pytest.raises(Problem, match="ANNOTATION_CHANGED"):
            api.handle("organize", change(detail, tags=[]))
        assert original == control.existing(peer.home, run)
        assert not verification.verify(peer.home)["issues"]
    finish(peer, run)
    updated = views.detail(peer.home, run)
    assert updated["organization"] == saved and not updated["can_retry"]
    archived = api.handle("organize", change(updated, archived=True))
    assert archived["stamp"] != saved["stamp"]
    current = views.index(peer.home)["runs"][0]
    assert current["organization"] == archived and current["execution"] == "SUCCEEDED"
    assert not organization.update(peer.home, change(current))["archived"]


@pytest.mark.parametrize(
    "patches",
    [
        dict(note="/private/path"),
        dict(note="TOKEN"),
        dict(note="new\nline"),
        dict(note="x" * 321),
        dict(tags=["test", "TEST"]),
        dict(tags=["<img>"]),
        dict(tags=["Ａ"]),
        dict(archived=1),
    ],
)
def test_unsafe_organization_inputs_are_rejected(peer, patches):
    run = begin(peer)
    current = views.detail(peer.home, run)
    with pytest.raises(Problem):
        organization.update(peer.home, change(current, **patches))
    assert views.detail(peer.home, run)["organization"] == organization.initial()


def test_concurrent_stale_edit_and_damage_do_not_hide_experiments(peer):
    run = begin(peer)
    detail = views.detail(peer.home, run)

    def edit(note):
        try:
            return organization.update(peer.home, change(detail, note=note))["note"]
        except Problem:
            return None

    with ThreadPoolExecutor(max_workers=2) as workers:
        assert list(workers.map(edit, ["one", "two"])).count(None) == 1
    with records.transaction(peer.home) as db:
        db.execute("DELETE FROM research_organization_v1")
    assert verification.verify(peer.home)["issues"] == ["ANNOTATION_HISTORY"]
    result = views.index(peer.home)
    assert not result["organization_available"]
    assert result["runs"][0]["execution"] == "RUNNING"
    assert not result["runs"][0]["organization"]["available"]
    with pytest.raises(Problem, match="ANNOTATION_HISTORY"):
        organization.update(peer.home, change(detail))


def test_priority_moves_older_plan_into_top_page_and_survives_replan(peer):
    first, *others = [
        control.prepare(peer.home, dict(peer.input, group=f"g{i}")) for i in range(27)
    ]
    api = Service(peer.home)
    assert first["id"] not in [item["id"] for item in views.index(peer.home)["plans"]]
    args = dict(
        kind="plan",
        item=first["id"],
        confirm=records.plan_digest(first),
        stamp=None,
        values=dict(priority=1),
    )
    with pytest.raises(Problem):
        api.handle("organize", dict(args, values=dict(priority=True)))
    saved = api.handle("organize", args)
    important = views.index(peer.home)["plans"][0]
    assert important["id"] == first["id"] and important["organization"] == saved
    assert important["confirm"] == args["confirm"] and important["can_launch"]
    assert drafts.listing(peer.home)["plans"][0]["id"] == others[-1]["id"]
    next_plan = drafts.change(peer.home, "replan", first["id"], args["confirm"])["plan"]
    assert next_plan["organization"]["priority"] == 1
    assert next_plan["organization"]["stamp"] != saved["stamp"]
    assert views.index(peer.home)["plans"][0]["id"] == next_plan["id"]
    with pytest.raises(Problem):
        api.handle("organize", dict(args, stamp=saved["stamp"], values=dict(priority=-1)))


def test_confirmed_failure_retries_only_as_a_new_fenced_draft(peer):
    run = begin(peer)
    original = views.detail(peer.home, run)
    args = dict(run=run, attempt=original["attempt"], confirm=original["submission"])
    api = Service(peer.home)
    with pytest.raises(Problem, match="RETRY_UNSAFE"):
        api.handle("retry-draft", args)
    finish(peer, run, code=1)
    with patch.object(transport, "_run", side_effect=AssertionError):
        failed = views.detail(peer.home, run)
        assert failed["can_retry"] and failed["automatic_retries"] == 0
        with pytest.raises(Problem, match="RETRY_UNSAFE"):
            api.handle("retry-draft", dict(args, confirm=digest("other")))
        draft = api.handle("retry-draft", args)
        assert draft["retry_of"] == run and draft["local_source"] and not draft["can_launch"]
        changed = drafts.change(peer.home, "replan", draft["id"], draft["confirm"])["plan"]
        assert changed["retry_of"] == run and changed["ready"]
        assert changed["run"] != run and changed["attempt"] != original["attempt"]
        assert changed["snapshot"] == original["snapshot"]
        assert views.detail(peer.home, run) == failed
    assert peer.commands.count("submit") == 1


def test_ambiguous_receipt_blocks_retry_and_archive(peer):
    plan, confirm, grant = peer.prepare()
    peer.mode = "lose-submit"
    with pytest.raises(Problem, match="SSH_TIMEOUT"):
        control.apply(peer.home, plan["id"], confirm, grant)
    detail = views.detail(peer.home, plan["run"])
    assert detail["needs_check"] and not detail["can_retry"] and not detail["accepted_at"]
    with pytest.raises(Problem, match="RETRY_UNSAFE"):
        drafts.retry(peer.home, detail["run"], detail["attempt"], detail["submission"])
    with pytest.raises(Problem, match="ACTIVE_EXPERIMENT"):
        organization.update(peer.home, change(detail, archived=True))
    assert peer.commands.count("submit") == 1
