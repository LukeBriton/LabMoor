"""Frozen research matrices use only disposable SQLite ledgers and synthetic observations."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from itertools import product
from threading import Event
from unittest.mock import patch
from uuid import UUID

import pytest
from test_research_control import authorize
from test_research_control import peer as peer
from test_research_gpu_choices import GPU1, GPU2, gpu, hardware
from test_research_provenance import current_file
from test_research_reading import finish
from test_research_verification import offline_state

from labmoor import transport
from labmoor.execution import codec
from labmoor.private import Problem, digest, encode
from labmoor.research import (
    access,
    control,
    drafts,
    limits,
    matrix,
    offline,
    provenance,
    records,
    variants,
    verification,
    workspace,
)
from labmoor.research import protocol as wire
from labmoor.research.exposure import Catalog, ref

ARGV = ["--lr", "0.01", "--seed", "7", "--fold", "2", "--tag", "离线 样本"]
HEADER = (
    "id saved parent confirm snapshot position values axis unit_position units count settings rows"
)
ROW = "index value unit argv input draft current confirm phase run attempt"


def baseline(peer, **changes):
    private = {**peer.input, "argv": ARGV.copy(), **changes}
    settings = Catalog(peer.home).settings(private)
    assert settings is not None
    return drafts.save(peer.home, settings)


def spec(parent, **changes):
    return {
        "plan": parent["id"],
        "confirm": parent["confirm"],
        "position": 2,
        "values": ["2e-3", "0.125"],
        "axis": "seed",
        "unit_position": 4,
        "units": ["17", "43"],
        **changes,
    }


def batch(peer):
    parent = baseline(peer)
    request = spec(parent)
    preview = matrix.preview(peer.home, request)
    return request, matrix.save(peer.home, request, preview["id"])


def history(home):
    with offline.view(home) as db:
        return digest(list(db.iterdump()))


def pending(home):
    with offline.view(home) as db:
        return set(records.pending(db, 100))


def check_rows(home, parent, request, review, saved):
    assert set(review) == set(saved) == set(HEADER.split())
    assert review["saved"] is False and saved["saved"] is True
    codec.sha(review["id"])
    assert saved["id"] == review["id"] == digest(["research-matrix-1", request])
    for field in ("settings", "confirm", "snapshot"):
        assert saved[field] == review[field] == parent[field]
    assert saved["parent"] == review["parent"] == parent["id"]
    for field in ("position", "values", "axis", "unit_position", "units"):
        assert saved[field] == review[field] == request[field]
    cases = list(product(request["values"], request["units"]))
    assert saved["count"] == review["count"] == len(cases)
    with offline.view(home) as db:
        plan = records.plan(db, parent["id"])
        assert "matrix" not in plan and records.plan_digest(plan) == parent["confirm"]
        manifest = plan["waiting_manifest"]
        settings = plan["settings"]
        ids = {plan[k] for k in ("id", "run", "attempt")}
        assert not records.keys(db) and not records.reservations(db)
        for i, ((value, unit), before, row) in enumerate(
            zip(cases, review["rows"], saved["rows"], strict=True), 1
        ):
            assert set(before) == set(row) == set(ROW.split())
            assert before["phase"] == "PREVIEW"
            assert all(before[k] is None for k in ("current", "confirm", "run", "attempt"))
            argv = settings["argv"].copy()
            argv[request["position"] - 1] = value
            argv[request["unit_position"] - 1] = unit
            assert (row["index"], row["value"], row["unit"], row["argv"]) == (i, value, unit, argv)
            inputs = workspace.job(dict(settings, argv=argv), manifest)
            assert row["input"] == wire.h(
                "input",
                dict(
                    inputs=inputs,
                    environment=settings["environment"],
                    references=settings["references"],
                    gpu_count=settings["gpu_count"],
                ),
            )
            expected = digest(["research-matrix-member-1", saved["id"], i])[:32]
            assert before["draft"] == str(UUID(hex=expected))
            child = records.plan(db, before["draft"])
            assert child["matrix"] == dict(id=saved["id"], index=i, count=len(cases), spec=request)
            assert child["draft_version"] == 1 and provenance.local(child)
            assert child["prior"]["source"] == parent["local_source"]
            assert child["settings"] == dict(settings, argv=argv)
            assert child["input_identity"] == row["input"]
            for name in ("snapshot", "origin", "git", "waiting_manifest"):
                assert child[name] == plan[name]
            assert row == dict(
                before, current=before["draft"], confirm=records.plan_digest(child), phase="DRAFT"
            )
            for field in ("id", "run", "attempt"):
                codec.uuid(child[field])
                assert child[field] not in ids
                ids.add(child[field])
            assert child["run"] not in str(saved) and child["attempt"] not in str(saved)
    assert pending(home) == {parent["id"], *(row["draft"] for row in saved["rows"])}
    report = verification.verify(home)
    assert report["ok"] and report["plans"] == dict(
        total=len(cases) + 1, linked=0, closed=0, open=len(cases) + 1
    )


@pytest.mark.parametrize(
    ("axis", "position", "values", "units"),
    [
        ("seed", 4, ["1e-2", "0.125"], ["43", "17", "29"]),
        ("fold", 6, ["1e-100", "1E+100", "Stage_2", "stage_2"], ["0", "2", "1", "999999"]),
    ],
)
def test_frozen_cartesian_product_is_immutable_ordered_and_offline(
    peer, axis, position, values, units
):
    home = peer.home
    parent = baseline(peer)
    request = spec(parent, values=values, axis=axis, unit_position=position, units=units)
    original = deepcopy(request)
    current_file(peer).write_text("raise RuntimeError('must not run')\n", encoding="utf-8")
    commands = list(peer.commands)
    with (
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(access, "latest", side_effect=AssertionError),
        patch.object(access, "record", side_effect=AssertionError),
        patch.object(workspace, "select", side_effect=AssertionError),
        patch.object(workspace, "freeze", side_effect=AssertionError),
        patch.object(limits, "allocations", side_effect=AssertionError),
    ):
        before = offline_state(home)
        with patch.object(records, "transaction", side_effect=AssertionError):
            review = matrix.preview(home, request)
            assert matrix.preview(home, deepcopy(request)) == review
            with pytest.raises(Problem, match="UNKNOWN_MATRIX"):
                matrix.view(home, review["id"])
        assert offline_state(home) == before
        saved = matrix.save(home, request, review["id"])
        assert request == original
        check_rows(home, parent, request, review, saved)
        assert [p.name for p in (home / "research" / "snapshots").iterdir()] == [parent["snapshot"]]
        after = offline_state(home)
        with patch.object(records, "transaction", side_effect=AssertionError):
            assert matrix.view(home, saved["id"]) == saved
        assert offline_state(home) == after
        recorded = history(home)
        assert matrix.save(home, original, saved["id"]) == saved
        assert history(home) == recorded
    assert peer.commands == commands


def test_preserves_two_card_declaration_without_placement_or_private_names(peer):
    home = peer.home
    peer.input = hardware(peer, [gpu(), gpu(GPU2)])
    profile = dict(peer.profile, resources={"speech": "/fixture/audio", "prior": "/fixture/base"})
    workspace.associate(home, peer.host.id, profile, install=peer.plan["target"]["folder"])
    parent = baseline(
        peer,
        cpu=8,
        memory_mib=4096,
        seconds=0,
        gpu_count=2,
        min_free_mib=6144,
        references=[dict(kind="dataset", name="speech"), dict(kind="model", name="prior")],
        preferred_host=peer.host.id,
        imports=["torch"],
        libraries=True,
        description="双卡对照",
        dataset_label="语音开发集",
    )
    request = spec(parent)
    with (
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(access, "latest", side_effect=AssertionError),
    ):
        review = matrix.preview(home, request)
        saved = matrix.save(home, request, review["id"])
        view = matrix.view(home, saved["id"])
    assert saved == view
    check_rows(home, parent, request, review, saved)
    settings = view["settings"]
    assert settings["hosts"] == [ref("node", peer.host.id)] == [settings["preferred_host"]]
    assert settings["gpu_uuid"] is None and settings["environment"] == "Tensor"
    assert (settings["cpu"], settings["memory_mib"], settings["seconds"]) == (8, 4096, 0)
    assert (settings["gpu_count"], settings["min_free_mib"]) == (2, 6144)
    data = encode([review, saved, view])
    for hidden in (
        peer.host.id,
        peer.host.user,
        peer.host.address,
        peer.host.identity_file,
        str(home),
        peer.node["boot"],
        "/fixture",
        "/example",
        GPU1[4:],
        GPU2[4:],
        "waiting_manifest",
        "deployment",
        "operator",
        "approval",
        "contract",
        "origin",
    ):
        assert encode(hidden)[1:-1] not in data


def test_exact_decimal_precision_and_adjusted_exponents_are_preserved(peer):
    home = peer.home
    parent = baseline(peer)
    first = "1." + "0" * 29 + "1"
    second = "1." + "0" * 29 + "2"
    assert len(first) == len(second) == 32 and float(first) == float(second)
    values = [first, second, "0.1e101", "10e-101"]
    request = spec(parent, values=values)
    preview = matrix.preview(home, request)
    assert preview["values"] == values and len({r["input"] for r in preview["rows"]}) == 8
    with pytest.raises(Problem, match="INVALID_MATRIX"):
        matrix.preview(home, spec(parent, values=["1" + "0" * 27 + "e-27", "1"]))


def test_review_binds_axis_spelling_order_positions_and_exact_parent(peer):
    home = peer.home
    parent = baseline(peer)
    request = spec(parent)
    other = baseline(peer)
    assert other["snapshot"] == parent["snapshot"] and other["input"] == parent["input"]
    reviewed = matrix.preview(home, request)["id"]
    changed = [
        dict(request, values=["0.002", "0.125"]),
        dict(request, values=request["values"][::-1]),
        dict(request, units=request["units"][::-1]),
        dict(request, axis="fold"),
        dict(request, position=6),
        dict(request, unit_position=6),
        spec(other),
    ]
    identifiers = {matrix.preview(home, item)["id"] for item in changed}
    assert len(identifiers) == len(changed) and reviewed not in identifiers
    for item in changed:
        with pytest.raises(Problem, match="REVIEW_REQUIRED"):
            matrix.save(home, item, reviewed)
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        matrix.preview(home, dict(request, confirm=other["confirm"]))
    assert pending(home) == {parent["id"], other["id"]}


def test_closed_spec_validates_types_original_positions_and_argument_bounds(peer):
    home = peer.home
    parent = baseline(peer)
    request = spec(parent)
    before = offline_state(home)
    invalid = [
        dict(request, gpu_uuid=None),
        dict(request, review=digest("extra")),
        *({k: v for k, v in request.items() if k != missing} for missing in request),
        *(dict(request, axis=v) for v in ("SEED", "batch", None, True, 1)),
        dict(request, position=request["unit_position"]),
        *(
            dict(request, **{k: v})
            for k in ("position", "unit_position")
            for v in (-1, 0, 1, 9, True, 2.0, "2", None)
        ),
        *(
            dict(request, **{k: v})
            for k in ("values", "units")
            for v in (
                [],
                ["1"],
                list("12345"),
                ["1", "1"],
                ["1", None],
                ["1", 2],
                ["1", True],
                ["1", 2.0],
                "12",
                ("1", "2"),
                None,
            )
        ),
    ]
    for wrong in invalid:
        with pytest.raises(Problem, match="INVALID_MATRIX"):
            matrix.preview(home, wrong)
    invalid_numbers = [
        "0",
        "0.00e+2",
        "-1",
        "1e101",
        "99e100",
        "1e-101",
        "1e" + "9" * 29,
        "NAN",
        "inf",
        "Infinity",
        "1 ",
        " 2",
        "1_2",
        "1e-3\n",
        "a-b",
        "a b",
        "_abc",
        "x" * 33,
        "1" * 33,
        "中文",
        "４",
        "",
    ]
    for value in invalid_numbers:
        with pytest.raises(Problem, match="INVALID_MATRIX"):
            matrix.preview(home, dict(request, values=["2", value]))
    for values in (["1", "1.0"], ["1e-2", "0.0100"], ["10e99", "1e100"]):
        with pytest.raises(Problem, match="INVALID_MATRIX"):
            matrix.preview(home, dict(request, values=values))
    for unit in ("-1", "1000000", "01", "0.0", "1E2", "1 ", "１２", "seed", ""):
        with pytest.raises(Problem, match="INVALID_MATRIX"):
            matrix.preview(home, dict(request, units=["0", unit]))
    for key, value in (("plan", True), ("plan", "bad"), ("confirm", None), ("confirm", "X" * 64)):
        with pytest.raises(Problem):
            matrix.preview(home, dict(request, **{key: value}))
    for malformed in (None, 0, "X" * 64, "0" * 63):
        with pytest.raises(Problem):
            matrix.view(home, malformed)
        with pytest.raises(Problem):
            matrix.save(home, request, malformed)
    assert before == offline_state(home)
    for argv in (["--lr", "0", "--seed", "7"], ["--lr", "1", "--seed", "07"]):
        with pytest.raises(Problem, match="INVALID_MATRIX"):
            matrix.preview(home, spec(baseline(peer, argv=argv)))


def test_missing_root_does_not_get_initialized_by_preview_or_view(tmp_path):
    home = tmp_path / "不存在"
    request = spec(dict(id=codec.identifier(), confirm=digest("unknown")))
    with pytest.raises(Problem):
        matrix.preview(home, request)
    with pytest.raises(Problem):
        matrix.view(home, digest("unknown"))
    assert not home.exists()


def test_private_words_and_parent_that_becomes_hidden_are_not_projected(peer):
    home = peer.home
    request = spec(baseline(peer, argv=[*ARGV, "HiddenOwner"]))
    for private in ("WORKER", "fixture", "private_key", "token"):
        with pytest.raises(Problem, match="PRIVATE_INPUT"):
            matrix.preview(home, dict(request, values=["normal", private]))
    review = matrix.preview(home, request)
    profile = dict(
        peer.profile,
        environments={
            "Next": dict(prefix="/home/HiddenOwner/env", python="python", cooperative=False)
        },
    )
    workspace.associate(home, peer.host.id, profile, install=peer.plan["target"]["folder"])
    assert not Catalog(home).clean("HiddenOwner")
    with pytest.raises(Problem, match="PRIVATE_INPUT"):
        matrix.preview(home, request)
    with pytest.raises(Problem, match="PRIVATE_INPUT"):
        matrix.save(home, request, review["id"])
    assert pending(home) == {request["plan"]}


def test_historical_values_are_rechecked_for_privacy_and_plan_views_only_have_links(peer):
    home = peer.home
    parent = baseline(peer)
    request = spec(parent, values=["SafeName", "LaterHidden"])
    saved = matrix.save(home, request, matrix.preview(home, request)["id"])
    profile = dict(
        peer.profile,
        environments={
            "Next": dict(prefix="/home/LaterHidden/env", python="python", cooperative=False)
        },
    )
    workspace.associate(home, peer.host.id, profile, install=peer.plan["target"]["folder"])
    for call, args in ((matrix.view, (saved["id"],)), (matrix.save, (request, saved["id"]))):
        with pytest.raises(Problem, match="PRIVATE_INPUT"):
            call(home, *args)
    plans = {p["id"]: p for p in drafts.listing(home)["plans"]}
    assert "matrix" not in plans[parent["id"]]
    for row in saved["rows"]:
        plan = plans[row["draft"]]
        assert plan["matrix"] == dict(id=saved["id"], index=row["index"], count=4)
        assert (plan["settings"] is None) == (row["value"] == "LaterHidden")
    assert b"LaterHidden" not in encode(plans)
    assert verification.verify(home)["ok"]


@pytest.mark.parametrize("fault", ["registration", "snapshot", "withdraw"])
def test_save_rechecks_parent_registration_and_frozen_bytes(peer, fault):
    home = peer.home
    parent = baseline(peer)
    request = spec(parent)
    reviewed = matrix.preview(home, request)["id"]
    if fault == "registration":
        other = home.parent / "同名新登记"
        other.mkdir(mode=0o700)
        (other / "run.py").write_bytes(current_file(peer).read_bytes())
        replaced = workspace.register(home, "example", other, ["run.py"])
        assert replaced["snapshot"] == parent["snapshot"]
    elif fault == "snapshot":
        (home / "research" / "snapshots" / parent["snapshot"]).write_bytes(b"changed")
    else:
        drafts.change(home, "withdraw", parent["id"], parent["confirm"])
    before = history(home)
    with pytest.raises(Problem):
        matrix.preview(home, request)
    with pytest.raises(Problem):
        matrix.save(home, request, reviewed)
    assert history(home) == before


def test_placed_plan_never_counts_as_local_draft_and_legacy_variants_still_work(peer):
    home = peer.home
    plan = control.prepare(home, dict(peer.input, argv=ARGV))
    assert plan["ready"]
    with pytest.raises(Problem, match="MATRIX_DRAFT_REQUIRED"):
        matrix.preview(home, spec(dict(id=plan["id"], confirm=records.plan_digest(plan))))
    waiting = control.prepare(home, dict(peer.input, argv=ARGV, cpu=7))
    assert not waiting["ready"] and "draft_version" not in waiting
    with pytest.raises(Problem, match="MATRIX_DRAFT_REQUIRED"):
        matrix.preview(home, spec(dict(id=waiting["id"], confirm=records.plan_digest(waiting))))
    parent = baseline(peer)
    old = variants.prepare(home, parent["id"], parent["confirm"], 2, ["x", "y"])
    assert all("variant" in plan and "matrix" not in plan for plan in old)
    request = spec(parent)
    saved = matrix.save(home, request, matrix.preview(home, request)["id"])
    assert saved["count"] == 4 and len(pending(home)) == 9
    assert verification.verify(home)["ok"]


def test_concurrent_save_never_observes_partial_batch_and_replays_once(peer):
    home = peer.home
    request = spec(baseline(peer))
    reviewed = matrix.preview(home, request)["id"]
    inserted, release = Event(), Event()
    original = records.save_plan

    def pause(db, item):
        result = original(db, item)
        if not inserted.is_set():
            assert db.in_transaction
            inserted.set()
            assert release.wait(15)
        return result

    with patch.object(records, "save_plan", pause), ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(matrix.save, home, request, reviewed)
        try:
            assert inserted.wait(10)
            assert pending(home) == {request["plan"]}
            with pytest.raises(Problem, match="CONTROLLER_BUSY"):
                matrix.save(home, request, reviewed)
        finally:
            release.set()
        saved = first.result(timeout=15)
    assert matrix.save(home, request, reviewed) == matrix.view(home, reviewed) == saved
    assert verification.verify(home)["plans"] == dict(total=5, open=5, linked=0, closed=0)


def test_failure_after_multiple_plan_and_audit_writes_rolls_back_entire_batch(peer):
    home = peer.home
    request = spec(baseline(peer))
    reviewed = matrix.preview(home, request)
    before = history(home)
    original = records.save_plan
    seen = []

    def interrupt(db, item):
        result = original(db, item)
        seen.append(item["id"])
        if len(seen) == 2:
            raise Problem("INTERRUPTED")
        return result

    with patch.object(records, "save_plan", interrupt), pytest.raises(Problem, match="INTERRUPTED"):
        matrix.save(home, request, reviewed["id"])
    assert seen == [row["draft"] for row in reviewed["rows"][:2]]
    assert history(home) == before
    saved = matrix.save(home, request, reviewed["id"])
    assert saved["count"] == 4 and verification.verify(home)["ok"]


@pytest.mark.parametrize(
    "fault",
    [
        "missing_first",
        "missing",
        "audit",
        "metadata",
        "version_bool",
        "ready_number",
        "empty_contract",
        "index",
        "attempt",
        "input",
        "origin",
        "missing_origin",
        "argv",
    ],
)
def test_partial_or_inconsistent_history_cannot_be_reissued_or_repaired(peer, fault):
    home = peer.home
    request, saved = batch(peer)
    index = 0 if fault in {"missing_first", "index"} else 1
    key = saved["rows"][index]["draft"]
    with records.transaction(home) as db:
        item = records.plan(db, key)
        where = " WHERE subject=? AND operation='research-plan'"
        if fault in {"missing_first", "missing", "audit"}:
            db.execute("DELETE FROM audit" + where, (key,))
            if fault != "audit":
                db.execute("DELETE FROM research_plans WHERE id=?", (key,))
        else:
            if fault == "metadata":
                del item["matrix"]
            elif fault == "version_bool":
                item["draft_version"] = True
            elif fault == "ready_number":
                item["ready"] = 0
            elif fault == "empty_contract":
                item["contract"] = {}
            elif fault == "index":
                item["matrix"]["index"] = True
            elif fault == "attempt":
                item["attempt"] = records.plan(db, saved["rows"][0]["draft"])["attempt"]
            elif fault == "missing_origin":
                del item["origin"]
            elif fault == "input":
                item["input_identity"] = digest("different")
            elif fault == "origin":
                item["origin"] = digest("other source")
            else:
                item["settings"]["argv"][1] = "0.875"
            # Keep the ordinary per-plan digest and audit consistent. The batch must still fail.
            stamp = records.plan_digest(item)
            db.execute(
                "UPDATE research_plans SET digest=?,body=? WHERE id=?", (stamp, encode(item), key)
            )
            db.execute("UPDATE audit SET outcome=?" + where, (stamp, key))
            assert records.plan(db, key) == item
    before = history(home)
    for call, args in ((matrix.view, (saved["id"],)), (matrix.save, (request, saved["id"]))):
        with pytest.raises(Problem) as failure:
            call(home, *args)
        assert failure.value.code in {"MATRIX_HISTORY", "PLAN_HISTORY"}
    checked = verification.verify(home)
    assert not checked["ok"] and "PLAN_HISTORY" in checked["issues"]
    assert history(home) == before


def test_audits_for_a_lost_batch_block_recreation_even_if_all_members_are_gone(peer):
    home = peer.home
    request, saved = batch(peer)
    with records.transaction(home) as db:
        db.execute("DELETE FROM research_plans WHERE id<>?", (request["plan"],))
    before = history(home)
    with pytest.raises(Problem, match="MATRIX_HISTORY"):
        matrix.view(home, saved["id"])
    with pytest.raises(Problem, match="MATRIX_HISTORY"):
        matrix.save(home, request, saved["id"])
    assert "PLAN_HISTORY" in verification.verify(home)["issues"]
    assert history(home) == before


def test_follow_repeated_placement_reviews_and_withdrawals_without_new_members(peer):
    home = peer.home
    request, saved = batch(peer)
    first, second = saved["rows"][:2]
    drafts.change(home, "withdraw", first["draft"], first["confirm"])
    parent = second["draft"]
    confirm = second["confirm"]
    for _ in range(2):
        new = drafts.change(home, "replan", parent, confirm)["plan"]
        assert new["previous_plan"] == parent and new["input"] == second["input"]
        with offline.view(home) as db:
            assert "matrix" not in records.plan(db, new["id"])
        parent, confirm = new["id"], new["confirm"]
        assert matrix.view(home, saved["id"])["rows"][1] == dict(
            second, current=parent, confirm=confirm, phase="REPLANNED"
        )
    drafts.change(home, "withdraw", parent, confirm)
    drafts.change(home, "withdraw", request["plan"], request["confirm"])
    before = history(home)
    result = matrix.view(home, saved["id"])
    assert result["rows"] == [
        dict(first, phase="WITHDRAWN"),
        dict(second, current=parent, confirm=confirm, phase="WITHDRAWN"),
        *saved["rows"][2:],
    ]
    assert matrix.save(home, request, saved["id"]) == result
    assert verification.verify(home)["plans"] == dict(total=7, open=2, linked=0, closed=5)
    assert history(home) == before
    with records.transaction(home) as db:
        db.execute("DELETE FROM research_plan_closures WHERE plan=?", (second["draft"],))
    with pytest.raises(Problem, match="CLOSURE_HISTORY"):
        matrix.view(home, saved["id"])
    assert "CLOSURE_HISTORY" in verification.verify(home)["issues"]


def test_reservation_and_explicit_unsent_release_stay_bound_to_the_same_attempt(peer):
    home = peer.home
    request, saved = batch(peer)
    row = saved["rows"][0]
    plan = drafts.change(home, "replan", row["draft"], row["confirm"])["plan"]
    grant = authorize(home, peer.host, ["hello", "preflight", "submit"], plan["confirm"])
    with access.writer(home):
        control.reservation(home, plan["id"], plan["confirm"], grant)
    reserved = dict(
        row,
        current=plan["id"],
        confirm=plan["confirm"],
        phase="PREPARING",
        run=plan["run"],
        attempt=plan["attempt"],
    )
    with patch.object(transport, "_run", side_effect=AssertionError):
        assert matrix.view(home, saved["id"])["rows"][0] == reserved
        control.abandon_unsent(home, plan["run"])
        released = matrix.save(home, request, saved["id"])
        assert released["rows"][0] == dict(reserved, phase="NOT_SENT")
        assert matrix.view(home, saved["id"]) == released
    assert verification.verify(home)["ok"] and "submit" not in peer.commands


def test_matrix_replay_preserves_ambiguous_submission_without_another_attempt(peer):
    home = peer.home
    request, saved = batch(peer)
    row = saved["rows"][0]
    plan = drafts.change(home, "replan", row["draft"], row["confirm"])["plan"]
    grant = authorize(home, peer.host, ["hello", "preflight", "submit"], plan["confirm"])
    peer.mode = "lose-submit"
    with pytest.raises(Problem, match="SSH_TIMEOUT"):
        control.apply(home, plan["id"], plan["confirm"], grant)
    before = history(home)
    with patch.object(transport, "_run", side_effect=AssertionError):
        replay = matrix.save(home, request, saved["id"])
        assert matrix.view(home, saved["id"]) == replay
    assert replay["rows"][0] == dict(
        row,
        current=plan["id"],
        confirm=plan["confirm"],
        phase="AMBIGUOUS",
        run=plan["run"],
        attempt=plan["attempt"],
    )
    assert history(home) == before and peer.commands.count("submit") == 1
    assert verification.verify(home)["runs"][0]["reconcile"]


def test_only_original_attempt_advances_a_member_and_retry_is_an_independent_draft(peer):
    home = peer.home
    request, saved = batch(peer)
    member = saved["rows"][0]
    plan = drafts.change(home, "replan", member["draft"], member["confirm"])["plan"]
    assert plan["ready"]
    grant = authorize(home, peer.host, ["hello", "preflight", "submit"], plan["confirm"])
    # The peer fixture replaces transport._run with an in-memory protocol responder.
    started = control.apply(home, plan["id"], plan["confirm"], grant)
    assert started["execution"] == "RUNNING"
    row = dict(
        member,
        current=plan["id"],
        confirm=plan["confirm"],
        run=plan["run"],
        attempt=plan["attempt"],
        phase="OBSERVED",
    )
    with patch.object(transport, "_run", side_effect=AssertionError):
        assert matrix.view(home, saved["id"])["rows"][0] == row
    finish(peer, plan["run"], code=1)
    _, entry = control.existing(home, plan["run"])
    retry = drafts.retry(home, plan["run"], plan["attempt"], entry["submission_digest"])
    assert retry["retry_of"] == plan["run"] and retry["run"] != plan["run"]
    with offline.view(home) as db:
        assert "matrix" not in records.plan(db, retry["id"])
    commands = list(peer.commands)
    after = matrix.view(home, saved["id"])
    assert after["rows"] == [dict(row, phase="FAILED"), *saved["rows"][1:]]
    assert matrix.save(home, request, saved["id"]) == after
    assert peer.commands == commands and peer.commands.count("submit") == 1
    assert verification.verify(home)["ok"]
