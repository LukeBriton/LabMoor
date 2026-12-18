"""Local configuration, redacted CLI evidence and explicit terminal gate."""

import json
from unittest.mock import patch

from test_research_control import Local, target
from test_research_control import peer as peer

from labmoor import inventory, transport
from labmoor.cli import main
from labmoor.research import control, workspace


def call(capsys, home, *options, status=0):
    code = main(["--home", str(home), "research", *map(str, options), "--json"])
    raw = capsys.readouterr()
    assert code == status, raw.out
    assert str(home) not in raw.err and not raw.err
    data = json.loads(raw.out)
    assert data["ok"] == (status == 0)
    return data


def test_offline_config_and_explicit_registration(tmp_path, capsys):
    home = tmp_path / "local"
    host = target(home)
    config = tmp_path / "private.toml"
    config.write_text(
        'root="/work"\n[environments.train]\nprefix="/environment"\n'
        'cooperative=false\npython="python3.11"\n[resources]\ncorpus="/work/audio"\n'
        "[aliases]\n[catalog]\n"
    )
    project = tmp_path / "project"
    project.mkdir()
    code = project / "run.py"
    code.write_text("print('safe')")
    spec = tmp_path / "project.toml"
    spec.write_text(f"project='train'\nroot='{project.as_posix()}'\nfiles=['run.py']\n")
    with patch.object(transport, "_run", side_effect=AssertionError):
        args = ["configure", "--host", host.id, "--file", config]
        first = call(capsys, home, *args)["registration"]
        assert not first["saved"] and first["environments"] == 1
        assert call(capsys, home, *args, "--confirm", first["confirm"])["registration"]["saved"]
        assert "train" in workspace.host_profile(home, host.id)["target"]["environments"]
        args = ["register", "--file", spec]
        first = call(capsys, home, *args)["registration"]
        code.write_text("print('changed')")
        assert (
            call(capsys, home, *args, "--confirm", first["confirm"], status=3)["error"]["code"]
            == "REVIEW_REQUIRED"
        )
        fresh = call(capsys, home, *args)["registration"]
        assert call(capsys, home, *args, "--confirm", fresh["confirm"])["registration"]["saved"]
        idx = call(capsys, home, "dashboard")["dashboard"]
        assert len(idx["projects"]) == 1 and idx["nodes"][0]["state"] == "UNKNOWN"
        assert not any(
            s in json.dumps(idx) for s in [host.user, host.address, "/work", "/environment"]
        )
        report = call(capsys, home, "refresh", "--host", host.id, status=3)
        assert report["error"]["code"] == "OPERATOR_REQUIRED"
        assert len(inventory.inventory(home)) == 1


def test_plan_and_existing_recovery(peer, tmp_path, capsys):
    file = tmp_path / "plan.toml"
    file.write_text(
        "project='example'\nentry='run.py'\nfiles=['run.py']\nhosts=['worker']\n"
        "outputs=['metrics.json']\ncheckpoints=['epoch.pt']\n"
    )
    args = ["plan", "--file", file]
    proposal = call(capsys, peer.home, *args)["plan"]
    assert proposal["ready"]
    launch = ["launch", "--plan", proposal["id"], "--confirm", proposal["confirm"]]
    assert call(capsys, peer.home, *launch, status=3)["error"]["code"] == "OPERATOR_REQUIRED"
    assert "submit" not in peer.commands
    with patch("labmoor.operation.confirm") as approve:
        run = call(capsys, peer.home, *launch)["experiment"]["run"]
        for op in ("status", "sync", "cancel"):
            item = call(capsys, peer.home, op, "--run", run)["experiment"]
            assert item["attempt"] == proposal["attempt"]
        assert approve.call_count == 4
    assert call(capsys, peer.home, "detail", "--run", run)["experiment"]["held"]
    assert call(capsys, peer.home, "locate", "--run", run)["recorded"]
    assert (
        call(capsys, peer.home, "export", "--run", run, "--name", "epoch.pt", status=3)["error"][
            "code"
        ]
        == "NOT_VERIFIED"
    )
    assert control.existing(peer.home, run)[1]["copies"]["stdout"]["offset"] == len(peer.raw)


def test_deployment_does_not_repeat(tmp_path, capsys):
    fake = Local(tmp_path)
    workspace.associate(fake.home, fake.host.id, fake.profile)
    args = ["install", "--host", fake.host.id]
    # The fixture only attests its own exclusive allocation.
    allocation = fake.plan["target"]["folder"].removeprefix("lm3-")
    with (
        patch.object(transport, "_run", side_effect=fake.receive),
        patch("labmoor.research.deployment.token_hex", return_value=allocation),
    ):
        assert call(capsys, fake.home, *args, status=3)["error"]["code"] == "OPERATOR_REQUIRED"
        with patch("labmoor.operation.confirm"):
            assert call(capsys, fake.home, *args)["deployment"]["state"] == "VERIFIED"
        assert call(capsys, fake.home, *args, status=3)["error"]["code"] == "ALREADY_ASSOCIATED"
        assert fake.commands == ["install", "hello"]
