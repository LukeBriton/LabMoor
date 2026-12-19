"""An offline declaration never substitutes for a matching, fresh, independent survey."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from test_research_control import Local
from test_research_control import peer as peer
from test_research_gpu_choices import gpu, hardware
from test_research_reading import begin
from test_research_storage import component, observed_root
from test_research_verification import offline_state

from labmoor import state, transport
from labmoor.private import digest, encode, write
from labmoor.research import access, control, input_review, records, views, workspace
from labmoor.research.exposure import Catalog


def test_protected_components_in_aliases_files_and_arguments(peer):
    cat = Catalog(peer.home)
    cat.protect_target(
        dict(
            root="/data/QrX",
            environments=dict(dev=dict(prefix="/home/alphaUser/python")),
            aliases={"/data/QrX/link": "/home/aliasUser/lib"},
        )
    )
    for ident in (
        "runqrx2026.json",
        "expＱＲＸ-run",
        "MYALPHAUSER",
        "aliasuser-model",
        "／root",
        "／／sensitive",
        "api＿key",
        "x＠y",
        "un\u202eprintable",
    ):
        assert cat.title(ident) == "[private]"
        assert cat.settings(dict(peer.input, argv=[ident])) is None
    assert cat.clean("分析 层/Features-2026.py")


@pytest.fixture
def prepared(tmp_path):
    item = Local(tmp_path, root_observation=observed_root(), cooperative=True)
    with patch.object(transport, "_run", side_effect=item.receive):
        item.setup()
        item.input = dict(hardware(item, [gpu()]), gpu_count=0, min_free_mib=0)
        item.environment = item.report["environments"]["Tensor"]["result"]["fingerprint"]
        run = begin(item)
        yield item, run


def test_registration_survives_quarantine_without_accessing_survey(prepared):
    item, run = prepared
    item.update()
    write(state.record_path(item.home, item.host, "unverified"), {"version": 1})
    before = offline_state(item.home)
    with (
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(access, "latest", side_effect=AssertionError),
    ):
        node = views.index(item.home)["nodes"][0]
        local = node["registration"]
        assert local["at"] and local["environments"] == [
            dict(name="Tensor", python="python", cooperative=False)
        ]
        assert not node["configured"] and not node["environments"]
        detail = views.detail(item.home, run)
        check = detail["input_review"]
        assert check["items"] == [
            dict(name="Tensor", kind="environment", declared="SAME", observed="UNKNOWN")
        ]
        assert check["registered_at"] == local["at"] and check["surveyed_at"] is None
        assert not detail["can_recover"] and detail["held"]
        for term in ("/example", "/fixture", item.host.user, item.host.address, item.binding):
            assert term.encode() not in encode([local, check])
    assert offline_state(item.home) == before


def test_changed_pin_removed_pin_and_missing_audit(prepared):
    item, run = prepared

    def check():
        return views.detail(item.home, run)["input_review"]["items"][0]["declared"]

    item.profile["environments"]["Tensor"]["python"] = "python3"
    workspace.associate(
        item.home, item.host.id, item.profile, install=item.plan["target"]["folder"]
    )
    assert check() == "CHANGED"
    item.profile["environments"] = {}
    workspace.associate(
        item.home, item.host.id, item.profile, install=item.plan["target"]["folder"]
    )
    assert check() == "MISSING"
    with records.transaction(item.home) as db:
        db.execute("UPDATE audit SET outcome=? WHERE operation='research-hosts'", (digest({}),))
    assert check() == "UNKNOWN"
    write(state.record_path(item.home, item.host, "unverified"), {"version": 1})
    assert views.index(item.home)["nodes"][0]["registration"] is None


def test_fresh_survey_is_independent_of_original_and_must_match_deployment(prepared):
    item, run = prepared

    def status():
        return views.detail(item.home, run)["input_review"]["items"][0]["observed"]

    assert status() == "UNKNOWN"
    item.update()
    assert status() == "SAME"
    with patch.object(state, "now", return_value=state.now() + timedelta(hours=2)):
        assert status() == "UNKNOWN"
    found = item.report["environments"]["Tensor"]["result"]
    found["evidence"]["packages"] = digest("changed")
    item.update()
    assert status() == "UNKNOWN"
    found["fingerprint"] = digest(found["evidence"])
    item.update()
    assert status() == "CHANGED"
    item.report["node"] = dict(item.node, uid=105)
    item.update()
    assert status() == "UNKNOWN"
    item.report["node"] = item.node
    item.report["environments"]["Tensor"] = dict(ok=False, error="PRIVATE_LABEL", detail={})
    item.update()
    assert status() == "UNKNOWN"
    assert views.index(item.home)["nodes"][0]["environments"][0]["error"] == "UNAVAILABLE"


def test_resource_matches_physical_target_and_checks_directory_identity(prepared):
    item, _ = prepared
    item.profile.update(resources=dict(Samples="/fixture/set"))
    resource = dict(
        physical="/fixture/set",
        aliases={},
        chain=[*item.data["path"]["chain"], component(3, 0o700, 101)],
    )
    item.report["resources"]["Samples"] = dict(ok=True, result=dict(path=resource))
    workspace.associate(
        item.home, item.host.id, item.profile, install=item.plan["target"]["folder"]
    )
    item.update()
    request = dict(item.input, references=[dict(name="Samples", kind="dataset")])
    preview = control.prepare(item.home, request)
    assert preview["ready"]
    cat = Catalog(item.home)

    def read():
        with records.browse(item.home) as db:
            return input_review.review(db, cat, preview, trusted=True)["items"][1]

    item.update()
    assert read() == dict(kind="dataset", name="Samples", declared="SAME", observed="SAME")
    resource["chain"][-1]["identity"][1] += 1
    item.update()
    assert read()["observed"] == "CHANGED"
    item.profile.update(
        resources=dict(Samples="/fixture/alias"), aliases={"/fixture/alias": "/fixture/set"}
    )
    workspace.associate(
        item.home, item.host.id, item.profile, install=item.plan["target"]["folder"]
    )
    assert read()["declared"] == "SAME" and read()["observed"] == "UNKNOWN"
    item.profile["aliases"]["/fixture/alias"] = "/fixture/elsewhere"
    workspace.associate(
        item.home, item.host.id, item.profile, install=item.plan["target"]["folder"]
    )
    assert read()["declared"] == "CHANGED"
