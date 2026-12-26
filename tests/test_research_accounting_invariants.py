"""Offline storage identity recovery with multiple early 3.1 deployments per endpoint."""

from unittest.mock import patch

import pytest
from test_research_budget import alias
from test_research_control import SAMPLE, Local, authorize, capacity
from test_research_reading import begin, finish
from test_research_storage_budget import measure

from labmoor import transport
from labmoor.private import Problem, digest, encode
from labmoor.research import (
    access,
    control,
    deployment,
    limits,
    offline,
    records,
    storage_budget,
    usage,
    workspace,
)
from labmoor.research import protocol as wire


def pair(tmp_path, *, review=()):
    """Build two separate installations of a single endpoint, plus a different address."""
    owner = Local(tmp_path, legacy=True)
    keys, plans = [], []
    with patch.object(transport, "_run", side_effect=owner.receive):
        for index in (0, 1):
            if index:
                owner.plan = deployment.preview(owner.home, owner.host, version=deployment.LEGACY)
                owner.proof["binding"] = digest(owner.plan["target"])
                owner.install_grant = authorize(
                    owner.home, owner.host, ["install", "hello"], wire.h("install", owner.plan)
                )
            owner.setup()
            keys.append(owner.plan["target"]["folder"])
            if index in review:
                plan = control.prepare(owner.home, owner.input)
                assert plan["ready"] and plan["deployment"] == keys[-1]
                plans.append(plan)
    other = alias(owner)
    other.proof["bytes"] = other.plan["bytes"]
    with patch.object(transport, "_run", side_effect=other.receive):
        other.setup()
    return owner, other, keys, plans


def early(home, keys):
    # Early 3.1 stored capacity_group only on reviewed placements.
    with records.transaction(home) as db:
        for key in keys:
            item = deployment.load(db, key)
            del item["capacity_group"], item["state"]
            db.execute(
                "UPDATE research_deployments SET digest=?,body=? WHERE id=?",
                (digest(item), encode(item), key),
            )


def unavailable(owner):
    original = access.endpoint

    def binding(home, host):
        if host.id == owner.host.id:
            raise Problem("IDENTITY_UNVERIFIED", 3)
        return original(home, host)

    return patch.object(access, "endpoint", side_effect=binding)


@pytest.mark.parametrize("reviewed", [0, 1])
def test_an_audited_placement_on_either_install_recovers_the_exact_binding(tmp_path, reviewed):
    owner, other, keys, plans = pair(tmp_path, review=[reviewed])
    home = owner.home
    unrelated = control.prepare(home, other.input)
    early(home, keys)
    args = home, other.host.id, None, False, None
    expected = storage_budget.configure(*args)
    assert expected["charged_bytes"] == (
        2 * owner.plan["bytes"] + other.plan["bytes"] + 3 * limits.INSTALL_OVERHEAD
    )
    with patch.object(transport, "_run", side_effect=AssertionError), unavailable(owner):
        with offline.calls(home) as db, patch.object(records, "plan", wraps=records.plan) as audit:
            sites = list(storage_budget.sites(db, None))
            assert db.total_changes == 0
            assert [c.args[1] for c in audit.call_args_list] == [plans[0]["id"]]
            assert unrelated["id"] != plans[0]["id"]
            assert [(key, group) for key, _, group in sites] == [
                (keys[0], owner.plan["capacity_group"]),
                (keys[1], owner.plan["capacity_group"]),
                (other.plan["target"]["folder"], other.plan["capacity_group"]),
            ]
        assert storage_budget.configure(*args) == expected
        assert control.prepare(home, other.input)["ready"]


def test_other_project_still_sees_unresolved_compute_and_storage_once(tmp_path):
    owner, other, keys, _ = pair(tmp_path)
    home = owner.home
    project = tmp_path / "第二个项目"
    project.mkdir()
    (project / "run.py").write_bytes(SAMPLE)
    workspace.register(home, "second", project, ["run.py"])
    other.input.update(project="second", cpu=3, memory_mib=8192)
    for node in (owner, other):
        access.keep(home, node.host, "system", node.binding, dict(capacity(), memory_mib=12288))
    args = home, owner.host.id, 2, False
    storage_budget.configure(*args, storage_budget.configure(*args, None)["confirm"])
    owner.input.update(cpu=2, memory_mib=8192)
    plan, confirm, grant = owner.prepare()
    owner.mode = "lose-submit"
    with (
        patch.object(transport, "_run", side_effect=owner.receive),
        pytest.raises(Problem, match="SSH_TIMEOUT"),
    ):
        control.apply(home, plan["id"], confirm, grant)
    original = control.existing(home, plan["run"])
    assert original[1]["phase"] == "AMBIGUOUS"
    early(home, keys)
    with patch.object(transport, "_run", side_effect=AssertionError), unavailable(owner):
        current = storage_budget.configure(home, other.host.id, None, False, None)
        assert current["pending_bytes"] == records.cost(plan)
        assert current["limit_bytes"] == 2 * storage_budget.GIB
        assert current["breakdown"]["pending"]["attempts"] == 1
        assert current["breakdown"]["installations"]["deployments"] == 3
        assert current["measurement"]["pending"] == 0
        alternative = control.prepare(home, other.input)
        row = alternative["choice"]["candidates"][0]
        assert not alternative["ready"] and row["status"] == "WAITING"
        assert set(row["waiting"]) == {"CPU_RESERVED", "MEMORY_RESERVED"}
        assert row["available"]["cpu"] == 2 and row["available"]["memory_mib"] == 4096
        assert row["budget"]["storage"] == current["charged_bytes"]
        with pytest.raises(Problem, match="RECONCILE_FIRST"):
            control.prepare(home, dict(other.input, argv=owner.input["argv"]))
        assert control.existing(home, plan["run"]) == original
    assert owner.commands.count("submit") == 1


def test_existing_measured_receipt_is_charged_once_without_access_to_original(tmp_path):
    owner, other, keys, _ = pair(tmp_path)
    home = owner.home
    with patch.object(transport, "_run", side_effect=owner.receive):
        run = begin(owner)
        finish(owner, run)
    original = control.existing(home, run)
    early(home, keys)
    measure(owner, 128 * 1024**2)
    expected = storage_budget.configure(home, owner.host.id, None, False, None)
    with patch.object(transport, "_run", side_effect=AssertionError), unavailable(owner):
        result = storage_budget.configure(home, other.host.id, None, False, None)
        assert result["measurement"]["attempts"] == 0
        assert expected["measurement"]["attempts"] == 1
        assert result["breakdown"] == expected["breakdown"]
        measured = result["breakdown"]["measured"]
        assert measured["attempts"] == measured["deployments"] == 1
        assert measured["bytes"] == 128 * 1024**2 + 4096 + owner.plan["bytes"]
        assert result["charged_bytes"] == (
            measured["bytes"]
            + owner.plan["bytes"]
            + other.plan["bytes"]
            + 2 * limits.INSTALL_OVERHEAD
        )
        with offline.calls(home) as db:
            assert len(usage.measurements(db, verify_coverage=True)) == 1
            assert db.total_changes == 0
        assert control.existing(home, run) == original


def test_a_different_endpoint_on_the_same_boot_cannot_supply_missing_group(tmp_path):
    owner, other, keys, _ = pair(tmp_path)
    assert control.prepare(other.home, other.input)["ready"]
    early(owner.home, keys)
    with offline.calls(owner.home) as db:
        with pytest.raises(Problem, match="DEPLOYMENT_CHANGED"):
            list(storage_budget.sites(db, None))
        with unavailable(owner), pytest.raises(Problem, match="IDENTITY_UNVERIFIED"):
            list(storage_budget.sites(db, owner.home))
        with patch.object(deployment, "bound_group", wraps=deployment.bound_group) as fallback:
            assert len(list(storage_budget.sites(db, owner.home))) == 3
            assert fallback.call_count == 1


@pytest.mark.parametrize(
    "fault,code",
    [
        ("conflicting", "DEPLOYMENT_CHANGED"),
        ("explicit", "DEPLOYMENT_CHANGED"),
        ("same_install", "DEPLOYMENT_CHANGED"),
        ("association", "DEPLOYMENT_CHANGED"),
        ("audit", "PLAN_HISTORY"),
        ("digest", "PLAN_CORRUPT"),
    ],
)
def test_later_damaged_or_contradictory_evidence_cannot_be_silently_skipped(tmp_path, fault, code):
    owner, _, keys, plans = pair(tmp_path, review=[0, 1])
    early(owner.home, keys[1:] if fault == "explicit" else keys)
    plan = control.prepare(owner.home, owner.input) if fault == "same_install" else plans[-1]
    key = plan["id"]
    with records.transaction(owner.home) as db:
        if fault == "audit":
            db.execute("DELETE FROM audit WHERE operation='research-plan' AND subject=?", (key,))
        elif fault == "digest":
            db.execute("UPDATE research_plans SET digest=? WHERE id=?", (digest("other"), key))
        else:
            if fault == "association":
                plan["node"]["uid"] += 1
            else:
                plan["capacity_group"] = digest("different address group")
            stamp = records.plan_digest(plan)
            db.execute(
                "UPDATE research_plans SET body=?,digest=? WHERE id=?", (encode(plan), stamp, key)
            )
            db.execute(
                "UPDATE audit SET outcome=? WHERE operation='research-plan' AND subject=?",
                (stamp, key),
            )
            assert records.plan(db, key) == plan
    with (
        offline.calls(owner.home) as db,
        patch.object(deployment, "bound_group", side_effect=AssertionError),
        pytest.raises(Problem, match=code),
    ):
        limits.allocations(db, home=owner.home)
