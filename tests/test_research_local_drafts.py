"""Only an explicit new placement review can turn local work into a launch candidate."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from test_research_control import peer as peer
from test_research_gpu_choices import gpu, hardware

from labmoor import state, transport
from labmoor.private import Problem, write
from labmoor.research import access, drafts, records, templates, variants, views, workspace
from labmoor.research.exposure import Catalog
from labmoor.workbench.service import Service


def freeze(peer, **changes):
    data = Catalog(peer.home).settings(dict(peer.input, **changes))
    return Service(peer.home).handle("save-draft", dict(settings=data))


def test_quarantined_gpu_draft_and_variants_stay_offline_even_after_reopening(peer):
    peer.input = dict(hardware(peer, [gpu()]), argv=["--seed", "23"])
    write(state.record_path(peer.home, peer.host, "unverified"), {"version": 1})
    with (
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(access, "latest", side_effect=AssertionError),
    ):
        draft = freeze(peer)
        assert draft["local_source"]["mode"] == "frozen" and not draft["can_launch"]
        assert (
            not draft["ready"]
            and draft["placement"] is None
            and draft["choices"][0]["blocked"] == ["LOCAL_DRAFT"]
        )
        visible = Service(peer.home).handle("index", {})
        assert visible["plans"][0] == draft
        with patch.object(state, "now", return_value=state.now() + timedelta(days=1)):
            assert not views.index(peer.home)["plans"][0]["expired"]
        with records.browse(peer.home) as db:
            assert not records.reservations(db) and not records.keys(db)
            assert not records.plan(db, draft["id"])["contract"]
        with pytest.raises(Problem, match="APPROVAL_MISMATCH"):
            Service(peer.home).handle(
                "review",
                dict(
                    operation="launch",
                    params=dict(
                        plan=draft["id"],
                        confirm=draft["confirm"],
                    ),
                ),
            )
        args = draft["id"], draft["confirm"]
        recipe = templates.save(peer.home, "离线 种子", *args, "frozen")
        loaded = templates.draft(peer.home, recipe["id"], recipe["stamp"])
        assert loaded == dict(settings=draft["settings"], source=draft["local_source"])
        batch = variants.prepare(peer.home, *args, 2, ["7", "9"])
        assert len({v["run"] for v in batch}) == 2
        assert all(v["draft_version"] == 1 and not v["ready"] and not v["contract"] for v in batch)
        assert {v["snapshot"] for v in batch} == {draft["snapshot"]}
        assert len(list(workspace.directory(peer.home, "snapshots").iterdir())) == 1


def test_successful_replan_preserves_frozen_source_but_still_requires_approval(peer):
    with patch.object(transport, "_run", side_effect=AssertionError):
        draft = freeze(peer)
        assert not draft["ready"]
        old = draft["snapshot"]
        path = peer.home.parent / "项目" / "run.py"
        path.write_bytes(b"print('edited')\n")
        request = dict(
            settings=draft["settings"], baseline=dict(draft["local_source"], mode="current")
        )
        current = Service(peer.home).handle("plan", request)
        assert current["snapshot"] != old and current["baseline"]["changed"]
        new = drafts.change(peer.home, "replan", draft["id"], draft["confirm"])["plan"]
        assert new["ready"] and new["can_launch"] and new["snapshot"] == old
        assert new["previous_plan"] == draft["id"] and new["input"] == draft["input"]
        assert new["local_source"] is None and new["baseline"]["source"]["mode"] == "frozen"
        assert all(new[k] != draft[k] for k in ("run", "attempt", "id", "confirm"))
        assert not views.index(peer.home)["runs"]


def test_tamper_conflict_and_invalid_bindings_cannot_activate_or_erase_draft(peer):
    draft = freeze(peer)
    path = workspace.directory(peer.home, "snapshots") / draft["snapshot"]
    path.write_bytes(b"tamper")
    with pytest.raises(Problem, match="SNAPSHOT_UNAVAILABLE"):
        drafts.change(peer.home, "replan", draft["id"], draft["confirm"])
    with pytest.raises(Problem, match="CONFLICT"):
        freeze(peer)
    with pytest.raises(Problem, match="NO_REGISTERED_INPUTS"):
        freeze(peer, environment="missing")
    with pytest.raises(Problem, match="NO_REGISTERED_INPUTS"):
        freeze(peer, references=[dict(kind="dataset", name="missing")])
    with pytest.raises(Problem, match="OFFLINE_DEVICE"):
        drafts.save(peer.home, dict(draft["settings"], gpu_uuid="unknown"))
    assert [p["id"] for p in views.index(peer.home)["plans"]] == [draft["id"]]
    assert path.read_bytes() == b"tamper"
