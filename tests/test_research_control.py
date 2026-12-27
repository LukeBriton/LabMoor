"""Production controller with local, isolated inventories. No actual SSH."""

import json
import os
import shlex
import time
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from test_research_access import target
from test_research_worker import SAMPLE, linux, local_boot

from labmoor import state, transport
from labmoor.execution import codec
from labmoor.private import Problem, digest
from labmoor.research import (
    access,
    actions,
    control,
    deployment,
    evidence,
    records,
    results,
    survey,
    views,
    worker,
    workspace,
)
from labmoor.research import protocol as wire
from labmoor.scheduling import store
from labmoor.snapshot import policy


def authorize(home, host, actions, scope, attempt=None):
    start = state.now()
    return access.record(
        home,
        access.declaration(
            home,
            host,
            actions,
            start.isoformat(),
            (start + timedelta(hours=1)).isoformat(),
            digest(codec.identifier()),
            scope,
            recovery=attempt,
        ),
    )


def register(home, project, host):
    project.mkdir(mode=0o700)
    (project / "run.py").write_bytes(SAMPLE)
    workspace.register(home, "example", project, ["run.py"])
    settings = workspace.defaults("example", ["run.py"], "run.py", [host.id])
    settings.update(
        argv=["$(exit 4) ; 'safe'", "a b"],
        outputs=["metrics.json"],
        checkpoints=["epoch.pt"],
        seconds=30,
        memory_mib=64,
    )
    return settings


def capacity():
    return dict(cpu=4, memory_mib=16384, gpus=None)


class Local:
    """Deterministic protocol peer. Use separate real Linux process tests for execution."""

    def __init__(
        self, tmp_path, *, root_observation=None, cooperative=False, legacy=False, version=None
    ):
        self.home = tmp_path.resolve() / "控制器"
        self.host = target(self.home)
        self.binding = access.endpoint(self.home, self.host)
        self.commands = []
        self.input = register(self.home, tmp_path.resolve() / "项目", self.host)
        self.node = dict(uid=101, boot=codec.identifier(), system=[3, 12, 3], pidfd=True)
        self.data = root_observation or dict(
            path=dict(
                chain=[dict(identity=[1, 42, 101, 1, 0o40700], writable=False, acl={})],
                physical="/fixture",
                aliases={},
            ),
            owner=True,
            writable=True,
            local=True,
            free_bytes=8 * 1024**3,
        )
        self.profile = dict(root="/fixture", catalog={}, resources={}, aliases={}, environments={})
        self.report = dict(
            node=self.node, storage=dict(ok=True, result=self.data), resources={}, environments={}
        )
        self.update()
        if legacy:
            version = "research-3.1"
        self.plan = deployment.preview(
            self.home,
            self.host,
            cooperative=cooperative,
            **({"version": version} if version and version != wire.VERSION else {}),
        )
        self.proof = dict(
            binding=digest(self.plan["target"]),
            directory=[1, 2, 101, 1, 0o40700],
            archive=[1, 5, 101, 1, 0o100600],
            bytes=self.plan["bytes"],
        )
        self.install_grant = authorize(
            self.home, self.host, ["install", "hello"], wire.h("install", self.plan)
        )
        self.mode = None
        self.events = []
        self.raw = b"hello\n"
        self.measured_memory = 8192
        self.pending = False
        self.environment = None
        self.device = None
        self.cuda = None
        self.payloads = {}
        self.live = True

    def update(self):
        access.keep(self.home, self.host, "system", self.binding, capacity())
        access.keep(
            self.home,
            self.host,
            "survey",
            self.binding,
            dict(scope=survey.validate(self.profile), report=self.report),
        )

    def setup(self):
        install = deployment.deploy(self.home, self.host, self.plan, self.install_grant)
        workspace.associate(
            self.home, self.host.id, self.profile, install=install["target"]["folder"]
        )
        return self

    def prepare(self):
        plan = control.prepare(self.home, self.input)
        assert plan["ready"]
        scope = records.plan_digest(plan)
        grant = authorize(self.home, self.host, ["hello", "preflight", "submit"], scope)
        return plan, scope, grant

    def recovery(self, run):
        plan, entry = control.existing(self.home, run)
        return authorize(
            self.home,
            self.host,
            ["hello", "status", "read", "cancel"],
            control.recovery_scope(entry),
            plan["attempt"],
        )

    def receive(self, argv, payload, timeout, *, request_limit, bulk=False):
        assert argv[-1] == deployment.command()
        header, data = payload.split(b"\n", 1)
        if json.loads(header)["op"] == "install":
            assert data == (
                deployment.archive()
                if self.plan["version"] == wire.VERSION
                else deployment.archive(self.plan["version"])
            )
            self.commands.append("install")
            return None, transport.Capture(
                wire.frame(dict(installed=self.proof)), b"", 0, "OK", sent=True
            )
        msg = wire.parse(data, wire.REQUEST)
        op = msg["op"]
        self.commands.append(op)
        body = msg.get("body")
        if op == "hello":
            answer = worker.hello(self.plan["target"], self.proof, self.node)
            if self.plan["version"] in (
                "research-3.1",
                "research-3.2",
                "research-3.3",
                "research-3.4",
            ):
                answer["limits"].update(stream=64 * 1024**2, artifact=16 * 1024**2)
            if self.plan["version"] == "research-3.4" and wire.VERSION != "research-3.4":
                answer.update(version="research-3.4", capabilities=wire.CAPABILITIES[:10])
            if self.plan["version"] in ("research-3.1", "research-3.2"):
                answer.update(
                    version=self.plan["version"],
                    capabilities=[
                        "direct-python",
                        "prefix",
                        "cuda-uuid",
                        "indexed-output",
                        "incremental-read",
                    ],
                )
                answer["limits"]["seconds"] = 7200
                if self.plan["version"] == "research-3.2":
                    answer["capabilities"].append("cpu-capacity")
            if self.plan["version"] == "research-3.3" and wire.VERSION != "research-3.3":
                answer.update(version=wire.SHARING, capabilities=wire.CAPABILITIES[:9])
            if self.mode == "incompatible":
                answer["version"] = "p03.1"
        elif op == "preflight":
            answer = dict(
                contract=wire.h("contract", body["contract"]),
                observed=dict(
                    cpu=4,
                    memory_mib=self.measured_memory,
                    environment=self.environment,
                    gpu=self.device,
                    references=[],
                ),
            )
            if self.mode == "drift":
                self.update()
            if self.mode == "low":
                answer["observed"]["memory_mib"] = 1
        else:
            if op == "submit":
                sub = body["submission"]
                assert wire.unb64(body["source"], wire.SOURCE) == SAMPLE
                self.ref = wire.reference(sub)
                for k, v in [
                    ("accepted", dict(uid=101, boot=self.node["boot"])),
                    ("supervisor", dict(pid=234, uid=101, start=1)),
                    (
                        "spawn",
                        dict(
                            child=dict(pid=235, uid=101, start=2),
                            executable=[2, 3],
                            capacity=dict(
                                cpu=4,
                                memory_mib=self.measured_memory,
                                gpu=self.device,
                                environment=self.environment,
                                references=[],
                            ),
                        ),
                    ),
                    (
                        "ready",
                        dict(
                            pid=235,
                            executable=[2, 3],
                            python=[3, 11, 1],
                            packages=[],
                            gpu=self.cuda,
                        ),
                    ),
                    ("started", {}),
                ]:
                    self.events.append(evidence.event(self.ref, self.events, k, v))
            else:
                assert self.ref == body["ref"]
            if self.mode == "lose-" + op:
                return None, transport.Capture(b"", b"", None, "SSH_TIMEOUT", sent=True)
            if op == "cancel":
                self.pending = True
            answer = dict(
                ref=self.ref,
                events=self.events,
                live=self.live,
                pending=self.pending,
                boot=self.node["boot"],
            )
            if self.mode == "old":
                answer["events"] = self.events[:-1]
            if op == "read":
                chunks = []
                for req in body["reads"]:
                    source = self.payloads.get(req["name"], self.raw)
                    raw = source[req["offset"] : req["offset"] + wire.CHUNK]
                    chunks.append(
                        dict(
                            req,
                            identity=digest("stream"),
                            length=len(raw),
                            available=len(source),
                            sha256=policy.hash_bytes(raw),
                            data=wire.b64(raw),
                        )
                    )
                if self.mode == "bad-chunk":
                    chunks[-1]["sha256"] = digest("wrong")
                answer = dict(status=answer, chunks=chunks)
        return None, transport.Capture(wire.reply(msg, answer), b"", 0, "OK", sent=True)


@pytest.fixture
def peer(tmp_path):
    fixture = Local(tmp_path)
    with patch.object(transport, "_run", side_effect=fixture.receive):
        yield fixture.setup()


def test_loss_prevents_resubmission_and_releases_nothing(peer):
    plan, confirm, grant = peer.prepare()
    peer.mode = "lose-submit"
    with pytest.raises(Problem, match="SSH_TIMEOUT"):
        control.apply(peer.home, plan["id"], confirm, grant)
    before = len(peer.commands)
    result = control.apply(peer.home, plan["id"], confirm, grant)
    assert result["phase"] == "AMBIGUOUS" and result["held"]
    with pytest.raises(Problem, match="RECONCILE_FIRST"):
        peer.prepare()
    with pytest.raises(Problem, match="RECONCILE_FIRST"):
        control.abandon_unsent(peer.home, plan["run"])
    with records.transaction(peer.home) as db:
        assert len(store.reservations(db, "p01-cache")) == 1
    assert before == len(peer.commands) and peer.commands.count("submit") == 1
    rec = peer.recovery(plan["run"])
    got = control.recover(peer.home, plan["run"], "status", rec)
    assert got["execution"] == "RUNNING" and got["attempt"] == plan["attempt"]
    peer.mode = "old"
    with pytest.raises(Problem, match="RECEIPT_CONFLICT"):
        control.recover(peer.home, plan["run"], "status", rec)
    assert control.existing(peer.home, plan["run"])[1]["status"]["execution"] == "RUNNING"


@pytest.mark.parametrize("case", ["incompatible", "drift", "low"])
def test_no_submit_before_fence(peer, case):
    plan, confirm, grant = peer.prepare()
    peer.mode = case
    with pytest.raises(Problem):
        control.apply(peer.home, plan["id"], confirm, grant)
    result = control.apply(peer.home, plan["id"], confirm, grant)
    assert result["phase"] == "NOT_SENT" and not result["held"]
    assert not peer.commands.count("submit")


def test_source_and_approval_change(peer):
    plan, confirm, grant = peer.prepare()
    before = len(peer.commands)
    with pytest.raises(Problem, match="APPROVAL_MISMATCH"):
        control.apply(peer.home, plan["id"], digest("wrong"), grant)
    path = Path(workspace.stored(peer.home, "projects", "example")["root"]) / "run.py"
    path.write_text("print('changed')")
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        control.apply(peer.home, plan["id"], confirm, grant)
    assert before == len(peer.commands)


def test_abort_before_fence_and_refuse_install_retry(peer):
    plan, confirm, grant = peer.prepare()
    with access.writer(peer.home):
        control.reservation(peer.home, plan["id"], confirm, grant)
    control.abandon_unsent(peer.home, plan["run"])
    assert control.existing(peer.home, plan["run"])[1]["phase"] == "NOT_SENT"
    with pytest.raises(Problem, match="INSTALL_ALREADY_ATTEMPTED"):
        deployment.deploy(peer.home, peer.host, peer.plan, peer.install_grant)
    assert peer.commands.count("install") == 1


def test_renewed_recovery_cannot_submit_or_cancel_silently(peer):
    plan, confirm, grant = peer.prepare()
    view = control.apply(peer.home, plan["id"], confirm, grant)
    rec = peer.recovery(view["run"])
    access.revoke(peer.home, grant)
    with pytest.raises(Problem, match="RECOVERY_ONLY"):
        control.recover(peer.home, view["run"], "submit", rec)
    with pytest.raises(Problem, match="NOT_AUTHORIZED"):
        control.recover(peer.home, view["run"], "status", grant)
    peer.mode = "lose-cancel"
    with pytest.raises(Problem, match="SSH_TIMEOUT"):
        control.recover(peer.home, view["run"], "cancel", rec)
    recovered = control.recover(peer.home, view["run"], "status", rec)
    assert recovered["control"] == "CANCEL_REQUESTED" and recovered["execution"] == "RUNNING"
    with pytest.raises(Problem, match="CANCEL_UNVERIFIED"):
        control.recover(peer.home, view["run"], "cancel", rec)
    assert peer.commands.count("cancel") == 1


def test_incremental_chunks_and_atomic_failure(peer):
    plan, confirm, grant = peer.prepare()
    run = control.apply(peer.home, plan["id"], confirm, grant)["run"]
    rec = peer.recovery(run)

    def read():
        return control.recover(peer.home, run, "read", rec)

    read()
    read()
    first = peer.raw
    peer.raw += b"next\n"
    peer.mode = "bad-chunk"
    with pytest.raises(Problem, match="INVALID_CHUNK"):
        read()
    with records.transaction(peer.home) as db:
        entry = records.load(db, run)[1]
        assert all(results.content(db, entry, n) == first for n in wire.LOGS)
    peer.mode = None
    read()
    with records.transaction(peer.home) as db:
        entry = records.load(db, run)[1]
        assert results.content(db, entry, "stdout") == peer.raw
        with pytest.raises(Problem):
            results.requests(db, entry, ["../invalid"])
    with pytest.raises(Problem, match="NOT_VERIFIED"):
        results.export(peer.home, run, "stdout")


@linux
def test_linux_adapted_controller_end_to_end(tmp_path):
    import pwd
    from dataclasses import asdict, replace

    from labmoor.private import write

    home = tmp_path.resolve() / "controller"
    root = tmp_path.resolve() / "lab"
    root.mkdir(mode=0o700)
    dataset = root / "input"
    dataset.mkdir()
    alias = root / "alias"
    alias.symlink_to(dataset)
    original = target(home)
    host = replace(original, user=pwd.getpwuid(os.getuid()).pw_name)
    write(home / "inventory.json", dict(version=1, hosts=[asdict(host)]))
    config = dict(
        root=str(root),
        resources={"samples": str(alias)},
        aliases={str(alias): str(dataset)},
        catalog={},
        environments={},
    )
    scope = survey.validate(config)
    auth = authorize(home, host, ["survey", "observe"], scope)
    real_run = transport._run

    def local(argv, payload, timeout, **options):
        assert argv[-2] == host.address
        return real_run(shlex.split(argv[-1])[1:], payload, timeout, **options)

    with patch.object(transport, "_run", side_effect=local):
        report = survey.inspect(home, host, auth, config)
        access.observe(home, host, auth, scope)
        fs = report["storage"]["result"]["path"]["chain"][-1]["mount"]["fs"]
        if not report["storage"]["result"]["local"]:
            report["storage"]["result"]["local"] = True
            access.keep(
                home, host, "survey", access.endpoint(home, host), dict(scope=scope, report=report)
            )
        with patch.object(deployment, "command", return_value=local_boot(fs)):
            install = deployment.preview(home, host, cooperative=True)
            key = authorize(home, host, ["install", "hello"], wire.h("install", install))
            info = deployment.deploy(home, host, install, key)
            workspace.associate(home, host.id, config, install=info["target"]["folder"])
            settings = register(home, tmp_path.resolve() / "project", host)
            settings["references"] = [dict(name="samples", kind="dataset")]
            plan = control.prepare(home, settings)
            assert plan["ready"]
            ref = plan["contract"]["references"][0]
            assert ref["path"] == str(dataset)
            # The launch contract contains only the original physical path.
            alias.unlink()
            alias.symlink_to(tmp_path)
            confirm = records.plan_digest(plan)
            grant = authorize(home, host, ["hello", "preflight", "submit"], confirm)
            view = control.apply(home, plan["id"], confirm, grant)
            assert view["run"] == plan["run"]
            entry = control.existing(home, view["run"])[1]
            recovery = authorize(
                home,
                host,
                ["hello", "status", "read"],
                control.recovery_scope(entry),
                view["attempt"],
            )
            for _ in range(12):
                result = control.recover(home, view["run"], "status", recovery)
                if not result["held"]:
                    break
                time.sleep(0.12)
            assert result["execution"] == "SUCCEEDED"
            result = control.recover(
                home, view["run"], "read", recovery, names=["stdout", "stderr", "metrics.json"]
            )
            assert result["phase"] == "SUCCEEDED"
            assert results.export(home, view["run"], "stdout").read_bytes() == b"before\nafter\n"
            metrics = results.export(home, view["run"], "metrics.json")
            assert json.loads(metrics.read_bytes()) == {"loss": 0.25}
            with records.transaction(home) as db:
                assert not store.reservations(db, "p01-cache")
            review = actions.preview(home, "measure", dict(host=host.id))
            before = views.index(home)["nodes"][0]["budget"]
            totals = actions.perform(home, review, actions.approved(review, "terminal"))
            assert totals["attempts"] == 1
            assert totals["groups"]["source"]["logical"] == len(SAMPLE)
            assert totals["groups"]["logs"]["logical"] == len(b"before\nafter\nerror message\n")
            node = views.index(home)["nodes"][0]
            assert node["retention"]["totals"] == totals
            assert node["budget"]["measured_attempts"] == 1
            assert node["budget"]["declared"] == before["declared"]
            assert totals["allocated"] <= node["budget"]["storage"] < before["storage"]
