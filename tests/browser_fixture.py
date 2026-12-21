"""Disposable transport-only browser fixture. No real credentials, SSH, GPU or operator state."""

import hashlib
import json
import sys
import tempfile
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


def training_session() -> bool:
    """Two physically distinct synthetic devices and a checked, growing stream."""
    from test_research_control import Local
    from test_research_dual import dual
    from test_research_gpu_choices import GPU1, GPU2
    from test_research_reading import begin
    from test_research_readmission import SurveyPeer, survey
    from test_workbench_http import live

    from labmoor import transport
    from labmoor.private import encode
    from labmoor.research import control

    with tempfile.TemporaryDirectory() as folder:
        drifted = SurveyPeer(Path(folder), legacy=True)
        with patch.object(transport, "_run", side_effect=drifted.receive):
            drifted.setup()
            survey(drifted)
        with patch.object(transport, "_run", side_effect=AssertionError) as offline:
            with live(drifted.home) as app:
                print(app.session.launcher.as_uri(), flush=True)
                if sys.stdin.readline().strip() != "continue":
                    return False
            offline.assert_not_called()

    with tempfile.TemporaryDirectory() as folder:
        peer = Local(Path(folder))
        with patch.object(transport, "_run", side_effect=peer.receive):
            peer.setup()
            dual(peer, [GPU2, GPU1])
            peer.input.update(description="对照微调 · 第三折", dataset_label="合成语音样本")
            run = begin(peer)
            events = [
                dict(
                    stage="train",
                    epoch=2,
                    epochs=5,
                    step=i,
                    steps=100,
                    elapsed_seconds=i * 2,
                    train=dict(
                        loss=round(2 / (1 + i / 12) + 0.1 * (i % 4), 3),
                        accuracy=round(0.3 + i / 150, 4),
                    ),
                    validation=dict(
                        loss=round(2.4 / (1 + i / 10) + 0.03 * (i % 3), 3),
                        uar=round(0.28 + i / 160, 4),
                    ),
                    lr=0.001 / (1 + i / 80),
                    ignored="/private/input",
                )
                for i in range(1, 65)
            ]
            peer.payloads.update(stdout=b"".join(encode(e) + b"\n" for e in events), stderr=b"")
            control.recover(peer.home, run, "read", peer.recovery(run), names=["stdout", "stderr"])
            peer.payloads["stdout"] += (
                encode(
                    dict(
                        stage="test",
                        step=65,
                        steps=100,
                        elapsed_seconds=133,
                        test=dict(accuracy=0.75, wf1=0.71),
                    )
                )
                + b"\n"
            )
            prior = len(peer.commands)
            with live(peer.home) as app:
                print(app.session.launcher.as_uri(), flush=True)
                if sys.stdin.readline().strip() != "continue":
                    return False
            assert peer.commands[prior:] == ["hello", "read"]
    return True


def project_session() -> bool:
    """Three registrations sharing one snapshot. Allow no transport from the browser."""
    from test_research_control import SAMPLE, Local
    from test_research_reading import begin, finish
    from test_workbench_http import live

    from labmoor import transport
    from labmoor.research import control, records, workspace

    with tempfile.TemporaryDirectory() as folder:
        peer = Local(Path(folder))
        source = Path(folder) / "第二个来源"
        source.mkdir()
        (source / "run.py").write_bytes(SAMPLE)
        with patch.object(transport, "_run", side_effect=peer.receive):
            peer.setup()
            for index, name in enumerate(("example", "example", "vision")):
                if index:
                    workspace.register(peer.home, name, source, ["run.py"])
                peer.events = []
                peer.live = True
                peer.pending = False
                peer.update()
                peer.input.update(project=name, group=f"sample-{index}")
                run = begin(peer)
                finish(peer, run)
                if not index:
                    control.recover(peer.home, run, "read", peer.recovery(run), names=["stdout"])
        with patch.object(transport, "_run", side_effect=AssertionError) as network:
            with live(peer.home) as app:
                print(app.session.launcher.as_uri(), flush=True)
                if sys.stdin.readline().strip() != "lose-registration":
                    return False
                with records.transaction(peer.home) as db:
                    db.execute(
                        "DELETE FROM audit WHERE operation='research-projects' AND subject='vision'"
                    )
                print("registration-lost", flush=True)
                if sys.stdin.readline().strip() != "continue":
                    return False
            network.assert_not_called()
        return True


def main() -> None:
    here = Path(__file__).resolve().parent
    sys.path[:0] = [str(here.parent / "src"), str(here)]
    from test_agent_live import ask, share
    from test_research_control import SAMPLE, Local, capacity
    from test_research_gpu_choices import GPU2, gpu, hardware
    from test_research_reading import begin, finish
    from test_research_routes import register as add_route
    from test_research_runtime import configure, observe
    from test_research_storage import component, observed_root
    from test_workbench_http import live
    from test_workbench_observations import inventory_set, receive
    from test_workbench_reopen import rotate

    from labmoor import state, transport
    from labmoor.agent import grants, proposals
    from labmoor.execution import codec
    from labmoor.private import decode, digest, encode
    from labmoor.research import (
        access,
        control,
        object_reader,
        object_wire,
        records,
        registration,
        selection,
        workspace,
    )

    if not training_session() or not project_session():
        return
    with tempfile.TemporaryDirectory() as folder:
        shared = Local(Path(folder))
        with patch.object(transport, "_run", side_effect=shared.receive):
            shared.setup()
            configure(shared)
            begin(shared)
            # The first job has only allocated part of its 8192 MiB budget.
            observe(shared, 18432, 100)
        with patch.object(transport, "_run", side_effect=AssertionError) as network:
            with live(shared.home) as app:
                print(app.session.launcher.as_uri(), flush=True)
                if sys.stdin.readline().strip() != "continue":
                    return
            network.assert_not_called()
    with tempfile.TemporaryDirectory() as folder:
        fixture = Local(Path(folder), root_observation=observed_root(), cooperative=True)
        fixture.raw = b'{"step":1,"loss":1.2}\n<script>prompt(1)</script>\n{"step":2,"loss":0.3}\n'

        def channel(argv, payload, timeout, **options):
            if "object_limit" not in options:
                return fixture.receive(argv, payload, timeout, **options)
            assert argv[-1] == object_wire.command()
            req = decode(payload)
            object_reader.validate(req)
            assert req["object"]["name"] == "epoch.pt" and req["ref"] == fixture.ref
            fixture.commands.append("download")
            data = fixture.payloads["epoch.pt"]
            header = dict(
                version=object_reader.VERSION,
                request=digest(req),
                source=digest("fixture"),
                sha256=hashlib.sha256(data).hexdigest(),
            )
            return SimpleNamespace(pid=7), transport.Capture(
                encode(header) + b"\n" + data, b"", 0, "OK", sent=True
            )

        with patch.object(transport, "_run", side_effect=channel):
            fixture.setup()
            fixture.profile["resources"]["Samples"] = "/fixture/set"
            fixture.report["resources"]["Samples"] = dict(
                ok=True,
                result=dict(
                    path=dict(
                        physical="/fixture/set",
                        aliases={},
                        chain=[*fixture.data["path"]["chain"], component(3, 0o700, 101)],
                    )
                ),
            )
            workspace.associate(
                fixture.home,
                fixture.host.id,
                fixture.profile,
                install=fixture.plan["target"]["folder"],
            )
            fixture.update()
            for _ in range(2):
                with live(fixture.home) as app:
                    print(app.session.launcher.as_uri(), flush=True)
                    if sys.stdin.readline().strip() != "continue":
                        return
            # The job exits normally before the cancellation request is confirmed.
            fixture.payloads["stdout"] = (
                fixture.raw
                + b"step 3\n" * 79000
                + b"step 7042\n"
                + b"step 4\n" * 999
                + b"2026-12-19T15:00:00+08:00 step 4\n"
            )
            fixture.payloads["epoch.pt"] = bytes(range(256)) * 4096
            fixture.payloads["metrics.json"] = json.dumps(
                dict(
                    labmoor_checkpoints_v1={
                        "epoch.pt": dict(
                            bytes=len(fixture.payloads["epoch.pt"]),
                            sha256=hashlib.sha256(fixture.payloads["epoch.pt"]).hexdigest(),
                        )
                    },
                    accuracy=0.75,
                    step=36,
                    samples=24,
                    uar=0.75,
                    split="test",
                    best_step=9,
                    confusion=[[7, 1, 0], [0, 6, 2], [1, 2, 5]],
                    history=[
                        dict(
                            step=i,
                            steps=36,
                            loss=round(0.4 + 1 / i, 5),
                            accuracy=round(0.88 - 0.003 * abs(i - 9), 3),
                        )
                        for i in range(1, 37)
                    ],
                )
            ).encode()
            fixture.payloads["trend.csv"] = b"epoch,accuracy,extra\n1,31%,private\n2,62.5%,hidden\n"
            finish(fixture, fixture.ref["run"], outputs=("metrics.json", "trend.csv"))
            with live(fixture.home) as app:
                print(app.session.launcher.as_uri(), flush=True)
                if sys.stdin.readline().strip() != "continue":
                    return
            # Reopen against a changed working file. Let a real review expire in the browser.
            locations = fixture.home / "research" / "locations"
            saved_path = locations / (fixture.ref["run"] + ".json")
            assert list(locations.iterdir()) == [saved_path]
            location = json.loads(saved_path.read_bytes())
            assert location["attempt"] == fixture.ref["attempt"]
            assert location["output"].endswith("/" + fixture.ref["attempt"] + "/output")
            assert location["files"][-1]["name"] == "epoch.pt"
            assert location["files"][-1]["sha256"] is None
            assert fixture.commands.count("download") == 1
            downloaded = list((fixture.home / "research" / "downloads").glob("*/verified.bin"))
            assert (
                len(downloaded) == 1 and downloaded[0].read_bytes() == fixture.payloads["epoch.pt"]
            )
            count = len(fixture.commands)
            (Path(folder) / "项目" / "run.py").write_bytes(b"print('changed')\n")
            access.keep(
                fixture.home,
                fixture.host,
                "system",
                fixture.binding,
                capacity(),
                at=(state.now() - timedelta(seconds=108)).isoformat(),
            )
            with live(fixture.home) as app:
                print(app.session.launcher.as_uri(), flush=True)
                if sys.stdin.readline().strip() != "continue":
                    return
            assert len(fixture.commands) == count
            assert fixture.commands.count("submit") == 1
            assert fixture.commands.count("cancel") == 1
            assert fixture.commands.count("read") == 4
            # A separate completed test record for the read-only comparison page.
            (Path(folder) / "项目" / "run.py").write_bytes(SAMPLE)
            fixture.update()
            fixture.events = []
            fixture.pending = False
            fixture.live = True
            fixture.input.update(argv=["--seed", "42"], group="control")
            second = begin(fixture)
            fixture.payloads = {
                "metrics.json": b'{"step":36,"split":"test","samples":24,"accuracy":0.625}'
            }
            finish(fixture, second)
            control.recover(
                fixture.home, second, "read", fixture.recovery(second), names=["metrics.json"]
            )
            count = len(fixture.commands)
            host_path = Path(folder) / "host.toml"
            host_path.write_text(
                "root='/fixture'\n[environments.Prefix]\nprefix='/private-input'\n"
                "cooperative=true\npython='python3.11'\n[resources]\n[aliases]\n[catalog]\n"
            )
            registration.register(fixture.home, host_path, fixture.host.id, stage=True)
            root = Path(folder).resolve() / "项目"
            (root / "分析 层").mkdir()
            selected = ["run.py"]
            for idx in range(12):
                name = f"分析 层/Filter-{idx:02}.py"
                (root / name).write_bytes(b"weight=0.1\n")
                selected.append(name)
            draft = selection.prepare(fixture.home, "visual", root, selected, [])
            registration.register(fixture.home, fixture.home / draft["file"], None, stage=True)
            with live(fixture.home) as app:
                print(app.session.launcher.as_uri(), flush=True)
                if sys.stdin.readline().strip() != "continue":
                    return
            assert len(fixture.commands) == count
            assert "visual" in workspace.projects(fixture.home)
            reports = list((fixture.home / "research" / "reports").glob("*/report.json"))
            assert len(reports) == 2
            for report in reports:
                document = report.read_bytes()
                assert hashlib.sha256(document).hexdigest() == report.parent.name
                saved = json.loads(document)
                table = (report.parent / "measurements.csv").read_bytes()
                assert hashlib.sha256(table).hexdigest() == saved["csv"]["sha256"]
                assert b"private" not in table and b"hidden" not in table
                assert saved["csv"]["rows"] == len(saved["experiments"]) + 1
                events = report.parent / "tensorboard"
                manifest = json.loads((events / "index.json").read_bytes())
                assert manifest["report_sha256"] == report.parent.name
                assert manifest["files"] == 1
                series = next(row for row in manifest["experiments"] if row["file"])
                assert series["axis"] == "epoch" and series["tags"] == ["epoch/accuracy"]
                data = (events / series["file"]).read_bytes()
                assert hashlib.sha256(data).hexdigest() == series["sha256"]
            with live(fixture.home) as app:
                print(app.session.launcher.as_uri(), flush=True)
                if sys.stdin.readline().strip() != "continue":
                    return
            assert fixture.commands[count:] == ["hello", "read"]
            count = len(fixture.commands)
            _, synced = control.existing(fixture.home, second)
            assert set(synced["copies"]) == {"stdout", "stderr", "metrics.json"}
            assert all(item["verified"] for item in synced["copies"].values())
            profile = workspace.host_profile(fixture.home, fixture.host.id)
            assert not profile["target"]["environments"] and profile["install"]
            # Independent local placement preview. The larger synthetic device is busy.
            hardware(
                fixture,
                [
                    gpu(total_mib=24576, free_mib=24000, utilization=98),
                    gpu(GPU2, free_mib=4096, utilization=0),
                ],
            )
            past = state.now() - timedelta(minutes=6)
            with (
                patch.object(state, "now", return_value=past),
                patch.object(codec, "now", return_value=past.isoformat()),
            ):
                for i in range(28):
                    control.prepare(fixture.home, dict(fixture.input, group=f"draft-{i}"))
            with live(fixture.home) as app:
                print(app.session.launcher.as_uri(), flush=True)
                if sys.stdin.readline().strip() != "continue":
                    return
            assert len(fixture.commands) == count
            # Remove the shared source in this disposable controller only.
            fixture.update()
            plan, _ = control.existing(fixture.home, second)
            (fixture.home / "research" / "snapshots" / plan["snapshot"]).unlink()
            with live(fixture.home) as app:
                print(app.session.launcher.as_uri(), flush=True)
                if sys.stdin.readline().strip() != "continue":
                    return
            assert len(fixture.commands) == count
            settings = hardware(fixture, [gpu(GPU2)])
            paused = control.prepare(fixture.home, dict(settings, group="paused-target"))
            assert paused["ready"]
            mark = state.record_path(fixture.home, fixture.host, "unverified")
            mark.parent.mkdir(exist_ok=True)
            mark.write_text('{"version":1}')
            with live(fixture.home) as app:
                print(app.session.launcher.as_uri(), flush=True)
                if sys.stdin.readline().strip() != "continue":
                    return
            assert mark.exists() and len(fixture.commands) == count
            other = Path(folder) / "error"
            other.mkdir(mode=0o700)
            failed = Local(other)
            with patch.object(transport, "_run", side_effect=failed.receive):
                failed.setup()
                failed.payloads["stderr"] = (
                    b'Traceback (most recent call last):\n  File "private-name", line 12\n'
                    b"RuntimeError: CUDA out of memory. <script>alert(1)</script>\n"
                )
                run = begin(failed)
                finish(failed, run, code=1)
                count = failed.commands.count("submit")
                with live(failed.home) as app:
                    print(app.session.launcher.as_uri(), flush=True)
                    if sys.stdin.readline().strip() != "continue":
                        return
                    rotate(app)
                    print(app.session.launcher.as_uri(), flush=True)
                    if sys.stdin.readline().strip() != "continue":
                        return
                assert failed.commands.count("submit") == count == 1
                assert failed.commands.count("read") == 1
                assert "cancel" not in failed.commands
                # Remove a run only from this synthetic database. Restore the exact row from
                # the fixture after the browser has verified the failure, never via the API.
                with records.transaction(failed.home) as db:
                    row = db.execute("SELECT * FROM research_runs").fetchone()
                    db.execute("DELETE FROM research_runs")
                count = len(failed.commands)
                with live(failed.home) as app:
                    print(app.session.launcher.as_uri(), flush=True)
                    if sys.stdin.readline().strip() != "restore-fixture":
                        return
                    with records.transaction(failed.home) as db:
                        assert db.execute("SELECT count(*) FROM research_runs").fetchone() == (0,)
                        db.execute("INSERT INTO research_runs VALUES(?,?,?,?,?)", row)
                    print("fixture-ready", flush=True)
                    if sys.stdin.readline().strip() != "continue":
                        return
                assert len(failed.commands) == count
            home = Path(folder) / "cluster"
            inventory_set(home)
            project = Path(folder) / "local"
            project.mkdir()
            (project / "main.py").write_bytes(SAMPLE)
            workspace.register(home, "example", project, ["main.py"])

            def partial(*args, **kwargs):
                if remote.call_count == 2:
                    return None, transport.Capture(b"", b"", None, "SSH_TIMEOUT", sent=True)
                return receive(*args, **kwargs)

            with patch.object(transport, "_run", side_effect=partial) as remote, live(home) as app:
                print(app.session.launcher.as_uri(), flush=True)
                if sys.stdin.readline().strip() != "continue":
                    return
                assert remote.call_count == 5
            area = Path(folder) / "agent"
            area.mkdir(mode=0o700)
            operator = Local(area)
            with patch.object(transport, "_run", side_effect=operator.receive):
                operator.setup()
                run = begin(operator)
                finish(operator, run)
                add_route(operator, run)
                before = list(operator.commands)
                with live(operator.home) as app:
                    print(app.session.launcher.as_uri(), flush=True)
                    if sys.stdin.readline().strip() != "propose":
                        return
                    key = share(
                        operator.home, [run], hosts=[operator.host.id], prepare=True, request=True
                    )
                    ask(operator, key, "create_draft", run=1, budget=dict(seconds=16))
                    ask(operator, key, "request_status", run=1)
                    ask(operator, key, "request_sync", run=1, object=3)
                    from test_agent_study import open_study

                    study_key = open_study(operator)
                    assert before == operator.commands
                    print("requests-ready", flush=True)
                    if sys.stdin.readline().strip() != "continue":
                        return
                assert operator.commands[len(before) :] == ["hello", "read", "hello", "status"]
                assert operator.commands.count("submit") == 1
                from labmoor.agent import study_tools

                assert not study_tools.definitions(operator.home, study_key, True)
                assert (grants.folder(operator.home) / (key + ".closed")).exists()
                with records.transaction(operator.home) as db:
                    assert [r["state"] for r in proposals.history(db, key)] == [
                        "DECLINED",
                        "RETURNED",
                    ]
            print("isolated-browser-ok", flush=True)


if __name__ == "__main__":
    main()
