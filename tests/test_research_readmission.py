"""Site review of synthetic, fully local v3 records. All transport is simulated."""

from copy import copy, deepcopy
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from test_research_absence import act
from test_research_absence import expired as expired
from test_research_absence import lost as lost
from test_research_control import Local
from test_research_control import peer as peer
from test_research_reading import begin, finish
from test_research_refusals import historic
from test_research_storage import component

from labmoor import state, transport
from labmoor.execution import codec, ledger
from labmoor.private import Problem, digest, encode
from labmoor.research import (
    absence,
    access,
    control,
    deployment,
    offline,
    planning,
    readmission,
    records,
    refusals,
    requalification,
    verification,
    workspace,
)
from labmoor.research import protocol as wire
from labmoor.scheduling import store


class SurveyPeer(Local):
    """Use full ordinary survey shapes, including the components from / through the root."""

    def update(self):
        self.node.update(
            arch="x86_64",
            python=[1, 18, 0, 0, 0o100755],
            machine=digest([self.node["boot"], "fixture"]),
        )
        chain = [component(20, 0o755), component(21, 0o755), component(22, 0o700, self.node["uid"])]
        chain[0]["mount"]["id"] += 1
        self.profile["root"] = "/研究/数据"
        self.data["path"].update(physical=self.profile["root"], chain=chain)
        self.report.update(catalog={}, at=int(state.now().timestamp()))
        super().update()


@pytest.fixture
def old(tmp_path):
    peer = SurveyPeer(tmp_path, legacy=True)
    with patch.object(transport, "_run", side_effect=peer.receive):
        yield peer.setup()


def profile(peer):
    return workspace.host_profile(peer.home, peer.host.id)


def survey(peer, report=None, **kwargs):
    if report is None:
        report = deepcopy(peer.report)
        boot = codec.identifier()
        report["node"].update(boot=boot, machine=digest([boot, "fixture"]))
        for level in report["storage"]["result"]["path"]["chain"]:
            level["mount"]["id"] += 17
    access.keep(
        peer.home,
        peer.host,
        "survey",
        kwargs.pop("binding", peer.binding),
        dict(scope=kwargs.pop("scope", digest(peer.profile)), report=report),
        **kwargs,
    )
    return report


def diagnose(peer):
    with offline.calls(peer.home) as db:
        before = db.total_changes
        result = readmission.diagnose(db, peer.home, peer.host.id, profile(peer))
        assert db.total_changes == before and db.execute("PRAGMA query_only").fetchone() == (1,)
    return result


def prepare(peer, summary):
    return readmission.prepare(peer.home, peer.host.id, profile(peer), False, summary["digest"])


def grant(peer, review, **changes):
    now = state.now()
    params = dict(
        actions=review.operations,
        issued=now.isoformat(),
        expires=(now + timedelta(minutes=5)).isoformat(),
        source=review.authority,
        scope=review.scope,
    )
    params.update(changes)
    return access.record(peer.home, access.declaration(peer.home, peer.host, **params))


def future(peer, review):
    new = copy(peer)
    new.node = review.item["node"]
    new.plan = review.item
    new.proof = deepcopy(peer.proof)
    new.proof.update(binding=digest(new.plan["target"]), bytes=new.plan["bytes"])
    new.proof["archive"][1] += 100
    new.proof["directory"][1] += 100
    new.commands, new.events, new.live = [], [], True
    return new


def perform(peer, review, new):
    home = peer.home
    with access.writer(home), patch.object(transport, "_run", side_effect=new.receive):
        readmission.recheck(home, review)
        key = grant(peer, review)
        try:
            readmission.consume(home, review, key)
            if review.saved:
                result = deployment.qualify(
                    home, peer.host, review.item["target"]["folder"], key, review.scope
                )
            else:
                result = deployment.deploy(home, peer.host, review.item, key)
            readmission.recheck(home, review, result=result)
            return result
        finally:
            access.revoke(home, key)


def test_new_deployment_keeps_terminal_history_and_original_drift(old):
    home = old.home
    run = begin(old)
    finish(old, run)
    original = control.existing(home, run)
    report = survey(old)
    with patch.object(transport, "_run", side_effect=AssertionError):
        summary = diagnose(old)
        assert summary["eligible"] and not summary["error"] and not summary["retry"], summary
        assert summary["changes"] == ["BOOT_CHANGED", "MACHINE_CHANGED", "MOUNT_ID_CHANGED"]
        assert summary["mount_id_changes"] == len(report["storage"]["result"]["path"]["chain"])
        assert summary == diagnose(old)
        codec.sha(summary["digest"])
        review = prepare(old, summary)
        assert review.operations == ["install", "hello"] and not review.saved
        assert review.item["version"] == wire.VERSION
        assert review.item["target"]["folder"] != profile(old)["install"]
        assert review.scope == wire.h("install", review.item)
        for value in [
            str(home),
            old.host.id,
            old.host.address,
            old.profile["root"],
            old.node["boot"],
            report["node"]["machine"],
            profile(old)["install"],
            run,
        ]:
            assert encode(value) not in encode(summary)
    new = future(old, review)
    result = perform(old, review, new)
    assert result["state"] == "VERIFIED"
    assert profile(old)["install"] == old.plan["target"]["folder"]
    workspace.associate(home, old.host.id, old.profile, install=result["target"]["folder"])
    with pytest.raises(Problem):
        prepare(old, summary)
    with offline.view(home) as db:
        assert deployment.load(db, old.plan["target"]["folder"]) == review.previous
        assert records.load(db, run) == original
        with pytest.raises(Problem, match="DEPLOYMENT_DRIFT"):
            requalification.require_original(db, review.previous)
        requalification.require_original(db, result)
    with patch.object(transport, "_run", side_effect=AssertionError):
        with pytest.raises(Problem, match="DEPLOYMENT_DRIFT"):
            control.recover(home, run, "status", old.recovery(run))
    with patch.object(transport, "_run", side_effect=new.receive):
        another = begin(new)
        finish(new, another)
    assert (
        run != another
        and control.existing(home, another)[0]["deployment"] == profile(old)["install"]
    )
    assert new.commands.count("submit") == old.commands.count("submit") == 1
    assert verification.verify(home)["ok"]


def check_archived_evidence(peer, run, issue):
    home = peer.home
    plan, entry = control.existing(home, run)
    key = plan["deployment"]

    def idle():
        with offline.calls(home) as db:
            item = deployment.load(db, key)
            return readmission._idle(db, home, {key: item}, {key}, item, item, None)

    with patch.object(transport, "_run", side_effect=AssertionError):
        assert verification.verify(home, run)["ok"]
        codec.sha(idle())
        proof = entry["refusal"]
        journal = proof["journals"][-1] if issue == absence.INVALID else proof["journal"]
        (home / "transport" / (journal + ".json")).unlink()
        assert issue in verification.verify(home, run)["runs"][0]["issues"]
        with pytest.raises(Problem, match=issue):
            idle()
        assert control.existing(home, run) == (plan, entry)


def test_idle_replays_submit_refusal(peer):
    run = historic(peer)
    preview = refusals.reconcile(peer.home, run, None)
    refusals.reconcile(peer.home, run, preview["confirm"])
    check_archived_evidence(peer, run, refusals.INVALID)


def test_idle_replays_expired_handshake_inspection(expired):
    act(expired, "inspect-absence", run=expired.run)
    preview = absence.reconcile(expired.home, expired.run, None)
    absence.reconcile(expired.home, expired.run, preview["confirm"])
    check_archived_evidence(expired, expired.run, absence.INVALID)


def test_failed_hello_needs_another_review_and_only_hello(old):
    survey(old)
    first = prepare(old, diagnose(old))
    new = future(old, first)
    new.mode = "incompatible"
    with pytest.raises(Problem, match="HANDSHAKE_MISMATCH"):
        perform(old, first, new)
    assert new.commands == ["install", "hello"]
    assert profile(old)["install"] == old.plan["target"]["folder"]
    with pytest.raises(Problem):
        prepare(old, first.summary)
    second = prepare(old, diagnose(old))
    assert second.saved and second.summary["retry"] and second.operations == ["hello"]
    assert second.item["state"] == "INSTALLED" and second.scope == digest(second.item)
    with pytest.raises(Problem, match="HANDSHAKE_MISMATCH"):
        perform(old, second, new)
    third = prepare(old, diagnose(old))
    assert third.summary["digest"] != second.summary["digest"]
    new.mode = None
    verified = perform(old, third, new)
    assert verified["state"] == "VERIFIED"
    # A local interruption before association also requires a new, hello-only decision.
    final = prepare(old, diagnose(old))
    assert final.saved and final.item == verified
    assert perform(old, final, new) == verified
    assert new.commands == ["install", "hello", "hello", "hello", "hello"]


@pytest.mark.parametrize("field", ["boot", "machine", "uid", "pidfd", "python", "system", "arch"])
def test_only_the_boot_and_derived_machine_may_change(old, field):
    report = survey(old)
    node = report["node"]
    node[field] = {
        "boot": old.node["boot"],
        "machine": old.node["machine"],
        "uid": old.node["uid"] + 1,
        "pidfd": not old.node["pidfd"],
        "python": [1, 123, 0, 0, 0o100755],
        "system": [3, 11, 8],
        "arch": "aarch64",
    }[field]
    survey(old, report)
    row = diagnose(old)
    assert not row["eligible"] and not row["digest"] and row["error"] == "NODE_REVIEW_REQUIRED"
    with pytest.raises(Problem):
        prepare(old, row)


@pytest.mark.parametrize(
    "change",
    [
        lambda data, chain: data.update(owner=False),
        lambda data, chain: data.update(local=False),
        lambda data, chain: data.update(writable=False),
        lambda data, chain: data.update(free_bytes=True),
        lambda data, chain: data.update(free_bytes=1024**3 - 1),
        lambda data, chain: data["path"].update(physical="/other"),
        lambda data, chain: data["path"].update(aliases={"/a": "/b"}),
        lambda data, chain: chain.pop(),
        lambda data, chain: chain[0].update(extra="ignored"),
        lambda data, chain: chain[-1]["identity"].__setitem__(2, 0),
        lambda data, chain: chain[-1]["identity"].__setitem__(4, 0o40500),
        lambda data, chain: chain[1]["identity"].__setitem__(1, 144),
        lambda data, chain: chain[1]["identity"].__setitem__(0, True),
        lambda data, chain: chain[0]["acl"].update(access=digest("other")),
        lambda data, chain: chain[0]["acl"].update(default=""),
        lambda data, chain: chain[0]["mount"].update(source=digest("other")),
        lambda data, chain: chain[0]["mount"].update(id=True),
        lambda data, chain: chain[-1]["mount"].update(id=999),
        lambda data, chain: chain[0]["mount"].update(id=chain[-1]["mount"]["id"]),
        lambda data, chain: chain[1]["mount"].update(fs="xfs"),
        lambda data, chain: chain[1]["mount"].update(noexec=True),
        lambda data, chain: chain[-1]["mount"].update(readonly=True),
    ],
)
def test_chain_and_actual_access_must_survive_revalidation(old, change):
    report = survey(old)
    data = report["storage"]["result"]
    change(data, data["path"]["chain"])
    survey(old, report)
    summary = diagnose(old)
    assert not summary["eligible"] and summary["error"] and summary["digest"] is None
    assert old.commands == ["install", "hello"]


def test_no_fallback_to_an_earlier_success_or_different_scope(old):
    report = survey(old)
    summary = diagnose(old)
    for kwargs in [dict(scope=digest("other")), dict(binding=digest("other"))]:
        survey(old, report, **kwargs)
        assert not diagnose(old)["eligible"]
        with pytest.raises(Problem):
            prepare(old, summary)
    access.keep(old.home, old.host, "survey", old.binding, {}, "PRIVATE_REMOTE_FAILURE")
    refused = diagnose(old)
    assert not refused["eligible"] and "PRIVATE_REMOTE_FAILURE" not in str(refused)
    with pytest.raises(Problem):
        prepare(old, summary)
    # Losing the latest row must not make an earlier valid result usable again.
    survey(old, report)
    survey(old, report)
    with records.transaction(old.home) as db:
        db.execute(
            "DELETE FROM research_observations WHERE id=?",
            (access.latest(db, old.host.id, "survey")["id"],),
        )
    assert not diagnose(old)["eligible"]


def test_review_is_bound_to_sample_order_full_digest_and_utc_expiry(old):
    report = survey(old)
    row = diagnose(old)
    decision = prepare(old, row)
    for bad in [True, None, "yes", row["digest"][:12], "0" * 64]:
        with pytest.raises(Problem, match="SITE_REVIEW_REQUIRED"):
            prepare(old, dict(row, digest=bad))
    with pytest.raises(Problem, match="SITE_REVIEW_REQUIRED"):
        readmission.prepare(old.home, old.host.id, profile(old), True, row["digest"])
    survey(old, report)
    assert diagnose(old)["digest"] != row["digest"]
    with pytest.raises(Problem, match="SITE_REVIEW_REQUIRED"):
        readmission.recheck(old.home, decision)
    latest = prepare(old, diagnose(old))
    expired = state.now() + timedelta(seconds=planning.SURVEY_AGE)
    with patch.object(state, "now", return_value=expired):
        assert diagnose(old)["error"] == "SURVEY_STALE"
        with pytest.raises(Problem):
            readmission.recheck(old.home, latest)
    survey(old, report, at=(state.now() + timedelta(seconds=120)).isoformat())
    assert not diagnose(old)["eligible"]


@pytest.mark.parametrize("action", ["preparing", "running", "ambiguous", "cancel"])
def test_held_or_ambiguous_attempt_stays_held(old, action):
    if action in ("running", "cancel"):
        run = begin(old)
        if action == "cancel":
            control.recover(old.home, run, "cancel", old.recovery(run))
    else:
        plan, stamp, key = old.prepare()
        run = plan["run"]
        if action == "preparing":
            control.reservation(old.home, plan["id"], stamp, key)
        else:
            old.mode = "lose-submit"
            with pytest.raises(Problem, match="SSH_TIMEOUT"):
                control.apply(old.home, plan["id"], stamp, key)
    original = control.existing(old.home, run)
    survey(old)
    blocked = diagnose(old)
    assert blocked["error"] == "DEPLOYMENT_BUSY" and not blocked["digest"]
    assert control.existing(old.home, run) == original
    assert original[1]["phase"] in records.HELD


@pytest.mark.parametrize("match", ["old", "new", "group", "host", "legacy"])
def test_all_ways_of_matching_reservations_block_the_final_check(old, match):
    report = survey(old)
    review = prepare(old, diagnose(old))
    hold = dict(host="another", capacity_group=digest("another"), boot=codec.identifier())
    if match == "host":
        hold["host"] = old.host.id.upper()
    elif match == "group":
        hold["capacity_group"] = old.plan["capacity_group"]
    elif match == "legacy":
        hold["legacy_address"] = True
    else:
        hold["boot"] = old.node["boot"] if match == "old" else report["node"]["boot"]
    with patch.object(store, "reservations", return_value=[hold]):
        with pytest.raises(Problem, match="DEPLOYMENT_BUSY"):
            readmission.recheck(old.home, review)
        assert not diagnose(old)["eligible"]


@pytest.mark.parametrize("match", ["old", "new", "group", "host", "unrelated"])
def test_unconfirmed_deployments_include_other_logical_names(old, match):
    report = survey(old)
    additional = deepcopy(old.plan)
    additional["host"] = "another"
    additional["capacity_group"] = digest("another")
    additional["node"]["boot"] = codec.identifier()
    if match in ("old", "new"):
        additional["node"]["boot"] = old.node["boot"] if match == "old" else report["node"]["boot"]
    elif match == "host":
        additional["host"] = old.host.id
    elif match == "group":
        additional["capacity_group"] = old.plan["capacity_group"]
    key = "lm3-" + "c" * 32
    additional["target"].update(folder=key, node=digest(additional["node"]))
    with records.transaction(old.home) as db:
        db.execute(
            "INSERT INTO research_deployments VALUES(?,?,?,?,?)",
            (key, additional["host"], "IN_FLIGHT", digest(additional), encode(additional)),
        )
        ledger.audit(db, key, "research-install", "IN_FLIGHT")
    summary = diagnose(old)
    if match == "unrelated":
        assert summary["eligible"]
    else:
        assert summary["error"] == "INSTALL_UNCONFIRMED" and summary["digest"] is None


@pytest.mark.parametrize(
    "damage", ["audit", "baseline", "actor", "phase", "archive", "host", "run", "approval"]
)
def test_no_eligibility_on_incomplete_or_conflicting_evidence(old, damage):
    run = begin(old)
    finish(old, run)
    survey(old)
    summary = diagnose(old)
    assert summary["eligible"]
    with records.transaction(old.home) as db:
        if damage in ("audit", "baseline"):
            key = (
                old.plan["survey"]
                if damage == "baseline"
                else access.latest(db, old.host.id, "survey")["id"]
            )
            db.execute("DELETE FROM audit WHERE subject=?", (key,))
        elif damage == "actor":
            db.execute("UPDATE audit SET actor='other' WHERE operation='research-hosts'")
        elif damage == "phase":
            db.execute("DELETE FROM audit WHERE operation='research-handshake'")
        elif damage == "archive":
            archive = old.home / "research" / "archives" / (old.plan["target"]["runner"] + ".pyz")
            archive.write_bytes(b"wrong")
        elif damage == "host":
            db.execute("UPDATE research_deployments SET host='unrelated'")
        elif damage == "approval":
            _, entry = records.load(db, run)
            db.execute(
                "DELETE FROM audit WHERE subject=? AND operation='research-authority'",
                (entry["approval"]["grant"],),
            )
        else:
            db.execute("DELETE FROM research_runs WHERE id=?", (run,))
    assert not diagnose(old)["eligible"]
    with pytest.raises(Problem):
        prepare(old, summary)


@pytest.mark.parametrize("damage", ["source", "scope", "actions", "window", "revoked", "audit"])
def test_consumption_checks_exact_new_terminal_grant(old, damage):
    survey(old)
    review = prepare(old, diagnose(old))
    changes = {
        "actions": dict(actions=[*review.operations, "submit"]),
        "source": dict(source=digest("unrelated")),
        "scope": dict(scope=digest("other")),
        "window": dict(expires=(state.now() + timedelta(minutes=6)).isoformat()),
    }
    key = grant(old, review, **changes.get(damage, {}))
    if damage == "revoked":
        access.revoke(old.home, key)
    if damage == "audit":
        with records.transaction(old.home) as db:
            db.execute("DELETE FROM audit WHERE subject=?", (key,))
    with pytest.raises(Problem):
        readmission.consume(old.home, review, key)
    assert diagnose(old) == review.summary


def test_one_site_confirmation_cannot_start_two_new_deployments(old):
    survey(old)
    summary = diagnose(old)
    first, second = prepare(old, summary), prepare(old, summary)
    assert first.item["target"]["folder"] != second.item["target"]["folder"]
    key1, key2 = grant(old, first), grant(old, second)
    readmission.consume(old.home, first, key1)
    with pytest.raises(Problem):
        readmission.consume(old.home, first, key1)
    access.revoke(old.home, key1)
    with pytest.raises(Problem):
        readmission.consume(old.home, second, key2)
    with pytest.raises(Problem):
        prepare(old, summary)
    assert old.commands == ["install", "hello"]


def test_lost_install_is_not_a_new_install_or_a_retry(old):
    survey(old)
    review = prepare(old, diagnose(old))
    new = future(old, review)
    new.receive = lambda *args, **kwargs: (
        None,
        transport.Capture(b"", b"", None, "SSH_TIMEOUT", sent=True),
    )
    with pytest.raises(Problem, match="SSH_TIMEOUT"):
        perform(old, review, new)
    assert diagnose(old)["error"] == "INSTALL_UNCONFIRMED"
    survey(old)
    assert diagnose(old)["error"] == "INSTALL_UNCONFIRMED"
    assert profile(old)["install"] == old.plan["target"]["folder"]


def test_installed_but_unrelated_directory_cannot_be_adopted(old):
    survey(old)
    review = prepare(old, diagnose(old))
    other = future(old, review)
    # A matching version, node, storage and proof without the consumed site decision.
    with patch.object(transport, "_run", side_effect=other.receive):
        deployment.deploy(old.home, old.host, review.item, grant(old, review))
    assert diagnose(old)["error"] == "DEPLOYMENT_REVIEW_REQUIRED"
    assert profile(old)["install"] == old.plan["target"]["folder"]


@pytest.mark.parametrize("damage", ["item", "profile", "grant", "after", "result", "reuse"])
def test_rechecks_reject_replacement_at_each_boundary(old, damage):
    report = survey(old)
    review = prepare(old, diagnose(old))
    home = old.home
    new = future(old, review)
    key = grant(old, review)
    if damage == "item":
        review.item["target"]["cooperative"] = True
        with pytest.raises(Problem):
            readmission.recheck(home, review)
    elif damage == "profile":
        workspace.associate(home, old.host.id, old.profile, install=profile(old)["install"])
        with pytest.raises(Problem):
            readmission.recheck(home, review)
    elif damage == "grant":
        survey(old, report)
        with pytest.raises(Problem):
            readmission.consume(home, review, key)
    else:
        readmission.consume(home, review, key)
        if damage == "reuse":
            new.proof["directory"] = old.proof["directory"]
        with patch.object(transport, "_run", side_effect=new.receive):
            result = deployment.deploy(home, old.host, review.item, key)
        if damage == "after":
            survey(old, report)
        if damage == "result":
            result["target"]["folder"] = profile(old)["install"]
        with pytest.raises(Problem):
            readmission.recheck(home, review, result=result)
    access.revoke(home, key)
    assert profile(old)["install"] == old.plan["target"]["folder"]


@pytest.mark.parametrize("quarantine", [True, False])
def test_identity_quarantine_and_trust_replacement_are_not_reviewable(old, quarantine):
    survey(old)
    summary = diagnose(old)
    registered = profile(old)
    with patch.object(transport, "_run", side_effect=AssertionError):
        if quarantine:
            location = state.record_path(old.home, old.host, "unverified")
            location.parent.mkdir(exist_ok=True)
            location.write_bytes(b"{}")
        else:
            Path(old.host.known_hosts).write_text("other-fixture-trust")
        with offline.calls(old.home) as db:
            changed = readmission.diagnose(db, old.home, old.host.id, registered)
        assert not changed["eligible"] and not changed["digest"]
        with pytest.raises(Problem):
            readmission.prepare(old.home, old.host.id, registered, False, summary["digest"])


def test_mount_numbers_alone_are_diagnostic_but_never_authority(old):
    survey(old, old.report)
    assert not diagnose(old)["eligible"]
    report = survey(old)
    report["node"] = old.node
    survey(old, report)
    summary = diagnose(old)
    assert summary["changes"] == ["MOUNT_ID_CHANGED"]
    assert summary["error"] == "NODE_REVIEW_REQUIRED" and not summary["digest"]


def test_newer_survey_intent_with_no_observation_fails_closed(old):
    survey(old)
    review = prepare(old, diagnose(old))
    with records.transaction(old.home) as db:
        key = "f" * 32
        db.execute(
            "INSERT INTO research_calls VALUES(?,?,?,?,NULL,NULL,NULL)",
            (key, old.host.id, "missing", encode({})),
        )
        ledger.audit(db, key, "research-survey", digest({}))
    with pytest.raises(Problem, match="SURVEY_REQUIRED"):
        readmission.recheck(old.home, review)


def test_verified_not_sent_is_history_and_remains_charged_only_by_original_policy(old):
    old.mode = "low"
    plan, confirm, key = old.prepare()
    with pytest.raises(Problem):
        control.apply(old.home, plan["id"], confirm, key)
    original = control.existing(old.home, plan["run"])
    assert original[1]["phase"] == "NOT_SENT"
    survey(old)
    assert diagnose(old)["eligible"]
    with patch.object(access, "MAX_STORAGE", 1):
        assert diagnose(old)["error"] == "STORAGE_BUDGET"
    assert control.existing(old.home, plan["run"]) == original


@pytest.mark.parametrize("version", [deployment.MULTICORE, wire.VERSION])
def test_cooperative_storage_cannot_be_switched_to_a_different_policy(tmp_path, version):
    peer = SurveyPeer(tmp_path, version=version, cooperative=True)
    with patch.object(transport, "_run", side_effect=peer.receive):
        peer.setup()
        report = survey(peer)
        report["storage"]["result"]["path"] = peer.data["path"]
        survey(peer, report)
        summary = diagnose(peer)
        assert summary["eligible"] and not summary["mount_id_changes"]
        with pytest.raises(Problem, match="SITE_REVIEW_REQUIRED"):
            prepare(peer, summary)
        review = readmission.prepare(
            peer.home, peer.host.id, profile(peer), True, summary["digest"]
        )
        assert review.item["target"]["cooperative"] is True
        assert review.previous["version"] == version


@pytest.mark.parametrize("field", ["resources", "environments", "aliases"])
def test_disallow_inheriting_unreviewed_input_bindings(old, field):
    target = deepcopy(old.profile)
    if field == "environments":
        target[field]["env"] = dict(prefix="/python", python="python", cooperative=False)
    else:
        target["resources"]["data"] = target["root"] + "/data"
        if field == "aliases":
            target[field][target["resources"]["data"]] = target["root"] + "/actual"
    workspace.associate(old.home, old.host.id, target, install=profile(old)["install"])
    survey(old, scope=digest(target))
    assert diagnose(old)["error"] == "INPUT_REVIEW_REQUIRED"
