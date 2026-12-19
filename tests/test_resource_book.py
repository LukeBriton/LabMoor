"""Resource organization stays on the controller and never changes a Run or a host."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from test_research_input_review import prepared as prepared
from test_research_storage import component

from labmoor import state, transport
from labmoor.private import Problem, encode, write
from labmoor.research import records, resource_book, views, workspace
from labmoor.workbench.service import Service


def directory_fixture(peer):
    peer.profile.update(resources=dict(Samples="/fixture/set"))
    resource = dict(
        physical="/fixture/set",
        aliases={},
        chain=[*peer.data["path"]["chain"], component(3, 0o700, 101)],
    )
    peer.report["resources"]["Samples"] = dict(ok=True, result=dict(path=resource))
    workspace.associate(
        peer.home, peer.host.id, peer.profile, install=peer.plan["target"]["folder"]
    )
    peer.update()
    return resource


def request(item, **changes):
    body = dict(
        key=item["key"],
        confirm=item["confirm"],
        stamp=item["stamp"],
        role="environment" if item["category"] == "environment" else "dataset",
        version="v2.1",
        note="独立验证集",
        comparison="adopt",
    )
    body.update(changes)
    return body


def test_data_versions_pins_and_optimistic_updates(prepared):
    peer, run = prepared
    root = directory_fixture(peer)
    service = Service(peer.home)
    with patch.object(transport, "_run", side_effect=AssertionError):

        def entries():
            return views.index(peer.home)["resources"]

        env, item = entries()
        assert env["uses"] == [dict(run=run, kind="environment", comparison="SAME")]
        assert item["category"] == "directory" and item["identity"] and item["uses"] == []
        for word in ("/fixture", peer.host.user, peer.host.address, peer.binding):
            assert word.encode() not in encode(entries())
        sent = request(item)
        assert service.handle("describe-resource", sent)["saved"]
        with pytest.raises(Problem, match="ANNOTATION_CHANGED"):
            service.handle("describe-resource", sent)
        item = entries()[1]
        assert item["role"] == "dataset" and item["note"] == "独立验证集"
        assert item["baseline"] == item["identity"] and item["comparison"] == "SAME"
        root["chain"][-1]["identity"][1] += 1
        peer.update()
        with pytest.raises(Problem, match="ANNOTATION_CHANGED"):
            service.handle("describe-resource", request(item))
        changed = entries()[1]
        assert changed["comparison"] == "CHANGED"
        assert changed["identity"] != changed["baseline"] == item["identity"]
        service.handle("describe-resource", request(changed, comparison="clear"))
        assert entries()[1]["baseline"] is None
        peer.profile["resources"]["Samples"] = "/fixture/replacement"
        workspace.associate(
            peer.home, peer.host.id, peer.profile, install=peer.plan["target"]["folder"]
        )
        replacement = entries()[1]
        assert replacement["key"] != item["key"] and replacement["version"] == ""
        assert replacement["identity"] is None and replacement["note"] == ""


def test_identity_quarantine_staleness_and_private_annotations(prepared):
    peer, run = prepared
    (env,) = views.index(peer.home)["resources"]
    for field in (
        dict(note="private/path"),
        dict(note=peer.host.address),
        dict(role="dataset"),
        dict(version="not a version"),
        dict(comparison="auto"),
    ):
        with pytest.raises(Problem):
            resource_book.update(peer.home, request(env, **field))
    with patch.object(state, "now", return_value=state.now() + timedelta(days=1)):
        (old,) = views.index(peer.home)["resources"]
        assert old["identity"] and not old["fresh"]
        with pytest.raises(Problem, match="OBSERVATION_EXPIRED"):
            resource_book.update(peer.home, request(old))
    resource_book.update(peer.home, request(env, note="实验平台"))
    write(state.record_path(peer.home, peer.host, "unverified"), {"version": 1})
    with patch.object(transport, "_run", side_effect=AssertionError):
        (row,) = views.index(peer.home)["resources"]
    assert not row["identity"] and not row["fresh"] and row["comparison"] == "UNKNOWN"
    assert row["uses"][0] == dict(run=run, kind="environment", comparison="UNKNOWN")
    assert row["note"] == "实验平台"


def test_tamper_hides_annotations_but_keeps_experiment(prepared):
    peer, run = prepared
    (env,) = views.index(peer.home)["resources"]
    resource_book.update(peer.home, request(env))
    with records.transaction(peer.home) as db:
        db.execute("DELETE FROM research_resource_notes_v1")
    report = views.index(peer.home)
    assert report["runs"][0]["run"] == run
    (row,) = report["resources"]
    assert not row["available"] and row["note"] == ""
    with pytest.raises(Problem, match="ANNOTATION_CHANGED"):
        resource_book.update(peer.home, request(row))
