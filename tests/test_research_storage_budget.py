"""Local controller evidence only. No real endpoints, credentials or quota changes."""

import json
from dataclasses import replace
from unittest.mock import patch

import pytest
from test_research_budget import alias, launch
from test_research_cli import call
from test_research_control import Local, authorize
from test_research_control import peer as peer
from test_research_reading import begin, finish
from test_research_readmission import diagnose, future, perform, prepare, survey
from test_research_readmission import old as old

from labmoor import inventory, transport
from labmoor.private import Problem, decode, digest, encode
from labmoor.research import (
    access,
    actions,
    control,
    deployment,
    evidence,
    limits,
    offline,
    planning,
    readmission,
    records,
    retained,
    storage_budget,
    usage,
    verification,
    views,
    workspace,
)
from labmoor.research import protocol as wire
from labmoor.research.exposure import Catalog

GIB = 1024**3
MIB = 1024**2


def change(peer, gib):
    args = peer.home, peer.host.id, gib, gib is None
    preview = storage_budget.configure(*args, None)
    return storage_budget.configure(*args, preview["confirm"])


def room(peer):
    return views.index(peer.home)["nodes"][0]["budget"]


def test_default_and_legacy_exhaustion_boundary():
    # Reproduce the last review of a node that had less than one fixed allowance left.
    assert access.MAX_STORAGE == 100 * GIB
    charged = 5_344_166_703
    old = [limits.Allocation("worker", "boot", "group", charged)]
    check = limits.budget("worker", "group", "boot", old, limit=5 * GIB)
    assert check["remaining"] == 24_542_417
    assert 65 * MIB - check["remaining"] == 43_615_023
    node = limits.overview("worker", "group", "boot", old, [])
    assert node["remaining"] == 95 * GIB + 24_542_417
    assert node["minimum_job_bytes"] == 65 * MIB + 4
    assert node["remaining"] > node["minimum_job_bytes"]


def test_local_cli_preview_confirm_reopen_replay_and_reset(peer, capsys):
    home = peer.home
    args = ["storage-budget", "--host", peer.host.id]
    file = home / "execution" / "ledger.sqlite3"
    before = file.read_bytes()
    with patch.object(transport, "_run", side_effect=AssertionError):
        current = call(capsys, home, *args)["budget"]
        assert current["default_bytes"] == current["limit_bytes"] == 100 * GIB
        assert current["configured_gib"] is None and not current["pending_bytes"]
        assert current["charged_bytes"] == peer.plan["bytes"] + limits.INSTALL_OVERHEAD
        update = [*args, "--limit-gib", 250]
        review = call(capsys, home, *update)["budget"]
        assert not review["saved"] and review["next_limit_bytes"] == 250 * GIB
        assert review["next_remaining_bytes"] == current["remaining_bytes"] + 150 * GIB
        for private in [peer.host.address, str(home), peer.node["boot"], peer.binding]:
            assert private not in json.dumps(review)
        proof = ["--confirm", review["confirm"]]
        changed = call(capsys, home, *args, "--limit-gib", 300, *proof, status=3)
        assert changed["error"]["code"] == "REVIEW_REQUIRED"
        assert file.read_bytes() == before
        assert call(capsys, home, *update, *proof)["budget"]["saved"]
        assert call(capsys, home, *args)["budget"]["configured_gib"] == 250
        assert room(peer)["limit"] == 250 * GIB
        assert call(capsys, home, *update, *proof, status=3)["error"]["code"] == "REVIEW_REQUIRED"
        plan, _, grant = peer.prepare()
        assert plan["choice"]["candidates"][0]["budget"]["limit"] == 250 * GIB
        with offline.view(home) as db:
            auth = db.execute("SELECT body FROM research_grants WHERE id=?", (grant,)).fetchone()
            assert decode(auth[0])["max_storage"] == 250 * GIB
        clear = call(capsys, home, *args, "--reset")["budget"]
        assert clear["next_limit_bytes"] == 100 * GIB
        assert call(capsys, home, *args, "--reset", "--confirm", clear["confirm"])["budget"][
            "saved"
        ]
        assert call(capsys, home, *args)["budget"] == current
        assert verification.verify(home)["ok"]


@pytest.mark.parametrize("value", [0, -1, True, 1.5, "0", 2**23])
def test_invalid_limit_never_writes(peer, value):
    with pytest.raises(Problem, match="INVALID_STORAGE_LIMIT"):
        storage_budget.configure(peer.home, peer.host.id, value, False, None)
    assert room(peer)["limit"] == 100 * GIB


def test_new_policy_invalidates_old_plan_without_dispatch(peer):
    plan, confirm, key = peer.prepare()
    before = list(peer.commands)
    change(peer, 200)
    with offline.view(peer.home) as db:
        assert (
            planning.Review(peer.home, db, plan["created"]).issue(plan) == "RESOURCE_POLICY_CHANGED"
        )
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        control.apply(peer.home, plan["id"], confirm, key)
    assert peer.commands == before
    revised = launch(peer)
    assert revised["choice"]["candidates"][0]["budget"]["limit"] == 200 * GIB
    held = room(peer)
    assert held["pending_bytes"] == records.cost(revised)
    change(peer, 1)
    assert room(peer)["pending_bytes"] == held["pending_bytes"]
    finish(peer, revised["run"])
    assert not room(peer)["pending_bytes"]
    assert verification.verify(peer.home)["ok"]


def test_reset_cannot_revive_an_old_approval(peer):
    plan, confirm, key = peer.prepare()
    change(peer, 200)
    change(peer, None)
    assert room(peer)["limit"] == plan["choice"]["candidates"][0]["budget"]["limit"]
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        control.apply(peer.home, plan["id"], confirm, key)
    assert "submit" not in peer.commands


def test_budget_confirmation_bound_to_reviewed_occupancy(peer):
    args = peer.home, peer.host.id, 200, False
    review = storage_budget.configure(*args, None)
    launch(peer)
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        storage_budget.configure(*args, review["confirm"])
    assert room(peer)["limit"] == 100 * GIB


def test_policy_before_first_install_binds_later_shared_boot(tmp_path):
    peer = Local(tmp_path)
    workspace.associate(peer.home, peer.host.id, peer.profile)
    access.keep(peer.home, peer.host, "survey", peer.binding, {}, "OFFLINE")
    assert change(peer, 2)["next_limit_bytes"] == 2 * GIB
    peer.update()
    peer.plan = deployment.preview(peer.home, peer.host)
    peer.proof["binding"] = digest(peer.plan["target"])
    peer.install_grant = authorize(
        peer.home, peer.host, ["install", "hello"], wire.h("install", peer.plan)
    )
    with patch.object(transport, "_run", side_effect=peer.receive):
        peer.setup()
    other = alias(peer)
    with patch.object(transport, "_run", side_effect=other.receive):
        other.setup()
    assert change(other, 200)["next_limit_bytes"] == 2 * GIB


@pytest.mark.parametrize("same", [True, False])
def test_stricter_shared_limit_and_independent_hosts(peer, same):
    other = alias(peer, same=same)
    with patch.object(transport, "_run", side_effect=other.receive):
        other.setup()
    change(peer, 2)
    changed = change(other, 256)
    assert changed["next_limit_bytes"] == (2 if same else 256) * GIB
    plan = control.prepare(peer.home, dict(peer.input, hosts=[peer.host.id, other.host.id]))
    budgets = {row["host"]: row["budget"]["limit"] for row in plan["choice"]["candidates"]}
    assert budgets == {peer.host.id: 2 * GIB, other.host.id: (2 if same else 256) * GIB}
    assert room(peer)["limit"] == 2 * GIB
    assert launch(other)["ready"]


def test_alias_and_changed_binding_cannot_inherit_higher_authority(peer):
    change(peer, 200)
    with offline.calls(peer.home) as db:
        rules = storage_budget.history(db)
    group = peer.plan["capacity_group"]
    assert storage_budget.resolve(rules, "another", "other", group, set()) == 100 * GIB
    assert storage_budget.resolve(rules, peer.host.id, "changed", group, set()) == 100 * GIB
    change(peer, 3)
    with offline.calls(peer.home) as db:
        rules = storage_budget.history(db)
    assert storage_budget.resolve(rules, "another", "other", group, set()) == 3 * GIB


@pytest.mark.parametrize("corrupt", ["audit", "row", "digest"])
def test_lost_policy_blocks_new_work_without_breaking_recovery(peer, corrupt):
    run = begin(peer)
    change(peer, 1)
    with records.transaction(peer.home) as db:
        if corrupt == "audit":
            db.execute("DELETE FROM audit WHERE operation=?", (storage_budget.ACTION,))
        elif corrupt == "row":
            db.execute("DELETE FROM research_observations WHERE kind=?", (storage_budget.KIND,))
        else:
            db.execute(
                "UPDATE research_observations SET digest='bad' WHERE kind=?", (storage_budget.KIND,)
            )
    assert room(peer) is None
    assert not control.prepare(peer.home, dict(peer.input, argv=["new"]))["ready"]
    assert storage_budget.HISTORY in verification.verify(peer.home)["issues"]
    finish(peer, run)
    assert control.existing(peer.home, run)[1]["phase"] == "SUCCEEDED"


def test_install_and_readmission_use_reviewed_limit(old):
    change(old, 5)
    survey(old)
    first = diagnose(old)
    review = prepare(old, first)
    change(old, 3)
    assert diagnose(old)["digest"] != first["digest"]
    with pytest.raises(Problem, match="SITE_REVIEW_REQUIRED"):
        readmission.recheck(old.home, review)
    with offline.calls(old.home) as db:
        assert storage_budget.effective(db, review.item) == 3 * GIB
        with pytest.raises(Problem, match="REVIEW_REQUIRED"):
            limits.admit_install(db, review.item, dict(max_storage=5 * GIB))
        limits.admit_install(db, review.item, dict(max_storage=3 * GIB))
    change(old, 5)
    with pytest.raises(Problem, match="SITE_REVIEW_REQUIRED"):
        readmission.recheck(old.home, review)


def test_readmission_keeps_prior_boot_alias_limit_and_measured_storage(old):
    other = alias(old)
    # The alias uses the current Runner while the original installation is still 3.1.
    other.proof["bytes"] = other.plan["bytes"]
    with patch.object(transport, "_run", side_effect=other.receive):
        other.setup()
        finish(other, begin(other))
    change(other, 3)
    measure(other, 3 * GIB - 32 * MIB)
    before = room(old)
    assert before["limit"] == 3 * GIB and before["measured_attempts"] == 1
    assert not control.prepare(old.home, old.input)["ready"]

    survey(old)
    review = prepare(old, diagnose(old))
    new = future(old, review)
    result = perform(old, review, new)
    workspace.associate(old.home, old.host.id, old.profile, install=result["target"]["folder"])

    # Only the new installation is added. The alias still points to the previous boot.
    expected = before["storage"] + result["bytes"] + limits.INSTALL_OVERHEAD
    for node in views.index(old.home)["nodes"]:
        budget = node["budget"]
        assert (budget["limit"], budget["storage"], budget["measured_attempts"]) == (
            3 * GIB,
            expected,
            1,
        )
    info = storage_budget.configure(old.home, old.host.id, None, False, None)
    assert info["limit_bytes"] == 3 * GIB and info["charged_bytes"] == expected
    with offline.calls(old.home) as db:
        assert storage_budget.grant_limit(db, new.host, new.binding) == 3 * GIB
    plan = control.prepare(new.home, new.input)
    assert not plan["ready"] and "STORAGE_BUDGET" in plan["choice"]["candidates"][0]["blocked"]
    # Raising one endpoint cannot erase the lower alias limit or transfer the increase.
    assert change(new, 250)["next_limit_bytes"] == 3 * GIB
    assert change(other, None)["next_limit_bytes"] == 100 * GIB
    assert storage_budget.configure(old.home, old.host.id, None, False, None)["limit_bytes"] == (
        250 * GIB
    )
    after = control.prepare(new.home, new.input)
    assert after["ready"] and after["choice"]["candidates"][0]["budget"]["storage"] == expected
    preview = storage_budget.configure(old.home, old.host.id, 200, False, None)
    change(other, 3)
    change(other, None)
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        storage_budget.configure(old.home, old.host.id, 200, False, preview["confirm"])
    assert verification.verify(old.home)["ok"]


def test_cycles_join_storage_once_without_combining_live_gpu_or_unrelated_nodes():
    # The path between the oldest and newest alias may span several consecutive reboots.
    places = [
        ("one", "a", "first"),
        ("two", None, "first"),
        ("TWO", "b", "second"),
        ("three", "b", "third"),
        ("three", "c", "fourth"),
        ("four", "c", "fourth"),
        ("four", "d", "fifth"),
    ]
    installs = [limits.Allocation(name, boot, group, 2) for name, group, boot in places]
    unrelated = limits.Allocation("a", "d", "fifth", 777)
    task = limits.Allocation("one", "first", "a", 6, active_gpu=True, declared=6, held=True)
    rows = [*reversed(installs), task, unrelated]
    for name, group, boot in places:
        result = limits.budget(name, group or "unmapped", boot, rows)
        assert result["storage"] == 2 * len(places) + 6 == result["declared"]
        assert result["pending_bytes"] == 6
        assert result["gpu_held"] == (boot == "first")
    assert limits.budget("a", "fifth", "d", rows)["storage"] == 777


@pytest.mark.parametrize("reviewed", [False, True])
def test_early_31_deployment_connects_new_address_alias_even_without_a_survey(old, reviewed):
    # 3.1 initially recorded the address group in approved plans only.
    home = old.home
    if reviewed:
        assert control.prepare(home, old.input)["ready"]
    key = old.plan["target"]["folder"]
    with records.transaction(home) as db:
        original = deployment.load(db, key)
        del original["capacity_group"], original["state"]
        db.execute(
            "UPDATE research_deployments SET digest=?,body=? WHERE id=?",
            (digest(original), encode(original), key),
        )
    second = alias(old)
    second.proof["bytes"] = second.plan["bytes"]
    with patch.object(transport, "_run", side_effect=second.receive):
        second.setup()
    change(second, 2)
    third = replace(old.host, id="new", alias="new", name="New registration")
    inventory.save(home, third, third.profile)
    workspace.associate(home, third.id, old.profile)
    binding = access.endpoint(home, third)
    expected = original["bytes"] + second.plan["bytes"] + 2 * limits.INSTALL_OVERHEAD
    if reviewed:
        # The original endpoint need not be available for a frozen plan to identify storage.
        def bound(root, host):
            if host.id == old.host.id:
                raise Problem("IDENTITY_UNVERIFIED")
            return original_endpoint(root, host)
    else:
        bound = access.endpoint
    original_endpoint = access.endpoint
    with patch.object(access, "endpoint", side_effect=bound):
        preview = storage_budget.configure(home, third.id, 250, False, None)
        assert preview["charged_bytes"] == expected
        assert preview["limit_bytes"] == preview["next_limit_bytes"] == 2 * GIB
        with offline.calls(home) as db:
            assert storage_budget.grant_limit(db, third, binding, home=home) == 2 * GIB
        with patch.object(transport, "_run", side_effect=second.receive):
            assert launch(second)["ready"]
        with pytest.raises(Problem, match="REVIEW_REQUIRED"):
            storage_budget.configure(home, third.id, 250, False, preview["confirm"])


@pytest.mark.parametrize("fault", ["lost", "moved", "missing-audit", "extra-audit", "actor"])
def test_missing_alias_installation_cannot_drop_its_storage_cost(peer, fault):
    other = alias(peer)
    with patch.object(transport, "_run", side_effect=other.receive):
        other.setup()
    key = other.plan["target"]["folder"]
    with records.transaction(peer.home) as db:
        match = " WHERE subject=? AND operation='research-install' AND outcome='IN_FLIGHT'"
        if fault == "lost":
            db.execute("DELETE FROM research_deployments WHERE id=?", (key,))
        elif fault == "moved":
            db.execute("UPDATE research_deployments SET host='other' WHERE id=?", (key,))
        elif fault == "missing-audit":
            db.execute("DELETE FROM audit" + match, (key,))
        elif fault == "extra-audit":
            db.execute("INSERT INTO audit SELECT * FROM audit" + match, (key,))
        else:
            db.execute("UPDATE audit SET actor=?" + match, (digest("other"), key))
    with patch.object(transport, "_run", side_effect=AssertionError):
        with pytest.raises(Problem, match="DEPLOYMENT_CHANGED"):
            storage_budget.configure(peer.home, peer.host.id, None, False, None)
        assert "DEPLOYMENT_CHANGED" in verification.verify(peer.home)["issues"]
        assert room(peer) is None


@pytest.mark.parametrize("phase", ["SUCCEEDED", "FAILED", "CANCELLED"])
def test_terminal_receipts_return_unused_output_but_not_unknown_cache(peer, phase):
    base = room(peer)["storage"]
    plan = launch(peer)
    run = plan["run"]
    cost = records.cost(plan)
    if phase == "CANCELLED":
        control.recover(peer.home, run, "cancel", peer.recovery(run))
        assert room(peer)["pending_bytes"] == cost
        for kind in ("cancel_requested", "signal_sent"):
            peer.events.append(evidence.event(peer.ref, peer.events, kind, {}))
    code = {"SUCCEEDED": 0, "FAILED": 1, "CANCELLED": -15}[phase]
    finish(peer, run, notify=False, code=code)
    assert control.recover(peer.home, run, "status", peer.recovery(run))["phase"] == phase
    result = room(peer)
    assert result["pending_bytes"] == result["held"] == 0
    assert result["declared"] == base + cost
    source = plan["contract"]["inputs"]["manifest"]["bytes"]
    assert result["storage"] == base + source + 65 * MIB + 3 * len(peer.raw)
    assert result["storage"] < result["declared"]
    assert (
        control.prepare(peer.home, peer.input)["choice"]["candidates"][0]["budget"]["storage"]
        == result["storage"]
    )
    assert room(peer) == result


def test_no_reservation_on_preview_and_no_refund_for_ambiguous_submission(peer):
    old = room(peer)
    plan, confirm, key = peer.prepare()
    assert room(peer) == old
    peer.mode = "lose-submit"
    with pytest.raises(Problem, match="SSH_TIMEOUT"):
        control.apply(peer.home, plan["id"], confirm, key)
    assert room(peer)["pending_bytes"] == records.cost(plan)
    with pytest.raises(Problem, match="DEPLOYMENT_BUSY"):
        usage.selection(peer.home, peer.host.id)
    change(peer, 250)
    with pytest.raises(Problem, match="RECONCILE_FIRST"):
        control.prepare(peer.home, peer.input)
    assert peer.commands.count("submit") == 1


def test_rejection_keeps_published_source_and_receipt(peer):
    initial = room(peer)["storage"]
    plan, confirm, key = peer.prepare()
    peer.mode = "lose-submit"
    with pytest.raises(Problem, match="SSH_TIMEOUT"):
        control.apply(peer.home, plan["id"], confirm, key)
    peer.events = peer.events[:1]
    peer.events.append(
        evidence.event(peer.ref, peer.events, "rejected", dict(code="LAUNCH_FAILURE"))
    )
    peer.live = False
    run = plan["run"]
    assert control.recover(peer.home, run, "status", peer.recovery(run))["phase"] == "REJECTED"
    assert room(peer)["storage"] == initial + MIB + plan["contract"]["inputs"]["manifest"]["bytes"]


@pytest.mark.parametrize("problem", ["LIMIT", "UNSAFE", "MISSING", "IO", "CHANGED", "SENSITIVE"])
def test_unknown_file_size_is_not_zero(peer, problem):
    plan = launch(peer)
    run = plan["run"]
    finish(peer, run, notify=False)
    data = peer.events.pop()["data"]
    data["files"][2].update(error=problem, sha256=None, bytes=None, identity=None)
    peer.events.append(evidence.event(peer.ref, peer.events, "exited", data))
    control.recover(peer.home, run, "status", peer.recovery(run))
    result = room(peer)
    assert (result["storage"] < result["declared"]) == (problem == "MISSING")


def test_unknown_output_and_large_checkpoint_both_count(peer):
    plan = launch(peer)
    run = plan["run"]
    finish(peer, run, notify=False)
    data = peer.events.pop()["data"]
    data["files"][2].update(error="IO", sha256=None, bytes=None, identity=None)
    data["files"][-1]["bytes"] = 2 * GIB
    peer.events.append(evidence.event(peer.ref, peer.events, "exited", data))
    control.recover(peer.home, run, "status", peer.recovery(run))
    observed = room(peer)
    assert observed["storage"] == observed["declared"] + 2 * GIB - plan["scratch_bytes"]


def test_large_remote_checkpoint_can_exhaust_budget_without_a_download(peer):
    change(peer, 1)
    run = begin(peer)
    finish(peer, run, notify=False)
    data = peer.events.pop()["data"]
    data["files"][-1]["bytes"] = 2 * GIB
    peer.events.append(evidence.event(peer.ref, peer.events, "exited", data))
    control.recover(peer.home, run, "status", peer.recovery(run))
    assert room(peer)["storage"] > 2 * GIB and room(peer)["remaining"] == 0
    plan = control.prepare(peer.home, peer.input)
    assert "STORAGE_BUDGET" in plan["choice"]["candidates"][0]["blocked"]
    budget = views.preview(Catalog(peer.home), plan)["choices"][0]["budget"]
    assert budget["shortfall"] == room(peer)["storage"] + budget["requested"] - GIB
    assert not plan["ready"] and "read" not in peer.commands
    measure(peer)
    assert room(peer)["storage"] > 2 * GIB
    change(peer, 4)
    assert control.prepare(peer.home, peer.input)["ready"]


def measure(peer, scratch=0, *, refused=False):
    def receive(argv, payload, timeout, **kwargs):
        if argv[-1] != usage.command():
            return peer.receive(argv, payload, timeout, **kwargs)
        request = decode(payload)
        n = len(request["attempts"])
        groups = {
            key: dict(files=0, directories=0, logical=0, allocated=0) for key in retained.CATEGORIES
        }
        groups["runner"].update(files=1, logical=peer.proof["bytes"])
        groups["metadata"].update(files=n + 1, directories=n + 1, logical=1000, allocated=4096)
        groups["scratch"].update(files=1, logical=1, allocated=scratch)
        result = dict(request=digest(request), groups=groups, attempts=n)
        if refused:
            result = dict(refused="UNEXPECTED_OBJECT")
        return None, transport.Capture(wire.frame(result), b"", 0, "OK", sent=True)

    with patch.object(transport, "_run", side_effect=receive):
        review = actions.preview(peer.home, "measure", dict(host=peer.host.id))
        return actions.perform(peer.home, review, actions.approved(review, "terminal"))


def test_measured_coverage_is_exact_idempotent_and_does_not_credit_later_attempts(peer):
    initial = room(peer)["storage"]
    plan = launch(peer)
    finish(peer, plan["run"])
    original = control.existing(peer.home, plan["run"])
    unmeasured = room(peer)
    measure(peer)
    counted = room(peer)
    source = plan["contract"]["inputs"]["manifest"]["bytes"]
    assert counted["storage"] == initial + MIB + source + 4 * len(peer.raw)
    assert counted["declared"] == unmeasured["declared"]
    assert counted["measured_attempts"] == 1
    measure(peer)
    assert room(peer) == counted
    peer.events, peer.live = [], True
    new = launch(peer)
    assert room(peer)["storage"] == counted["storage"] + records.cost(new)
    finish(peer, new["run"])
    after = room(peer)
    assert after["storage"] == counted["storage"] + unmeasured["storage"] - initial
    assert after["measured_attempts"] == 1
    measure(peer)
    assert room(peer)["measured_attempts"] == 2
    assert room(peer)["storage"] == 2 * counted["storage"] - initial
    assert control.existing(peer.home, plan["run"]) == original
    assert verification.verify(peer.home)["ok"]


def test_measurement_can_increase_cost_and_invalidate_a_review(peer):
    run = begin(peer)
    finish(peer, run)
    plan, confirm, grant = peer.prepare()
    measure(peer, 2 * GIB)
    observed = room(peer)
    assert observed["storage"] > 2 * GIB
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        control.apply(peer.home, plan["id"], confirm, grant)
    assert peer.commands.count("submit") == 1
    with pytest.raises(Problem, match="MEASURE_UNEXPECTED_OBJECT"):
        measure(peer, refused=True)
    assert room(peer)["storage"] >= observed["storage"]


def test_failed_measurement_withdraws_savings_until_verified_again(peer):
    run = begin(peer)
    finish(peer, run)
    estimate = room(peer)
    measure(peer)
    counted = room(peer)
    assert counted["storage"] < estimate["storage"]
    with pytest.raises(Problem, match="MEASURE_UNEXPECTED_OBJECT"):
        measure(peer, refused=True)
    rolled_back = room(peer)
    # The original cost returns, but the reason for the charge is now different.
    parts = dict(estimate["breakdown"])
    parts["estimated"] = parts["installations"] = parts["measured"]
    parts["fallback"] = dict(bytes=estimate["storage"], deployments=1, attempts=1)
    assert rolled_back == dict(estimate, breakdown=parts)
    measure(peer)
    assert room(peer) == counted


def test_legacy_observation_is_display_only(peer):
    run = begin(peer)
    finish(peer, run)
    before = room(peer)
    old = dict(deployment=digest(peer.plan["target"]), scope=digest("old"), totals={"attempts": 1})
    access.keep(peer.home, peer.host, "retained", peer.binding, old)
    assert room(peer) == before
    assert views.index(peer.home)["nodes"][0]["retention"]["totals"] == old["totals"]
    assert verification.verify(peer.home)["ok"]


def test_offline_verifier_requires_covered_attempt_history(peer):
    run = begin(peer)
    finish(peer, run)
    measure(peer)
    with records.transaction(peer.home) as db:
        db.execute("DELETE FROM research_runs WHERE id=?", (run,))
    assert "MEASUREMENT_CONFLICT" in verification.verify(peer.home)["issues"]


@pytest.mark.parametrize("damage", ["body", "audit", "seal", "observation", "duplicate"])
def test_measurement_tampering_cannot_free_storage(peer, damage):
    run = begin(peer)
    finish(peer, run)
    measure(peer, 2 * GIB)
    with records.transaction(peer.home) as db:
        row = access.latest(db, peer.host.id, "retained")
        if damage == "body":
            body = row["body"]
            body["totals"]["groups"]["scratch"]["allocated"] = 0
            db.execute(
                "UPDATE research_observations SET body=?, digest=? WHERE id=?",
                (encode(body), digest(body), row["id"]),
            )
        elif damage == "observation":
            db.execute("DELETE FROM research_observations WHERE id=?", (row["id"],))
        elif damage == "duplicate":
            db.execute(
                "INSERT INTO audit SELECT * FROM audit WHERE operation=?", (usage.ACCOUNTING,)
            )
        else:
            op = usage.ACCOUNTING if damage == "seal" else "research-retained"
            db.execute("DELETE FROM audit WHERE operation=?", (op,))
    assert room(peer) is None
    with pytest.raises(Problem, match="MEASUREMENT_CONFLICT"):
        control.prepare(peer.home, peer.input)
    assert "MEASUREMENT_CONFLICT" in verification.verify(peer.home)["issues"]
