"""Prepare a local trusted-head validation without executing project code or contacting a host."""

from unittest.mock import patch

import pytest
from test_research_access import target
from test_research_cli import call

from labmoor import state, transport
from labmoor.private import Problem, write
from labmoor.research import head_check, registration, workspace

SOURCE = b"""raise RuntimeError('never import a project during registration')
class SuperbBaseModel:
    def __init__(self, input_size, output_size, hidden_size): pass
    def forward(self, sample): return sample
"""


@pytest.fixture
def head(tmp_path):
    home = tmp_path / "controller"
    host = target(home)
    config = dict(
        root="/lab",
        environments=dict(runtime=dict(prefix="/prefix", cooperative=True, python="python3")),
        aliases={},
        catalog={},
        resources={},
    )
    workspace.associate(home, host.id, config)
    write(state.record_path(home, host, "unverified"), {"version": 1})
    root = tmp_path / "真实 项目"
    root.mkdir()
    (root / "head.py").write_bytes(SOURCE)
    (root / "other.txt").write_text("never selected")
    dest = tmp_path / "冻结副本 & 1"
    with patch.object(transport, "_run", side_effect=AssertionError):
        yield (home, "validate", root, "head.py", dest, host.id, "runtime")


def test_preparation_separate_from_registration(head, capsys):
    home, project, root, name, dest, host, env = head
    args = [
        "prepare-head",
        "--project",
        project,
        "--directory",
        root,
        "--file",
        name,
        "--copy-to",
        dest,
        "--host",
        host,
        "--environment",
        env,
    ]
    preview = call(capsys, home, *args)["preparation"]
    assert not dest.exists() and not preview["prepared"] and not preview["git"]
    assert str(root) not in str(preview) and host not in str(preview)
    saved = call(capsys, home, *args, "--confirm", preview["confirm"])["preparation"]
    assert saved["prepared"] and not saved["registered"] and not saved["submitted"]
    assert sorted(p.name for p in dest.iterdir()) == ["check_head.py", "project_head.py"]
    assert (dest / "project_head.py").read_bytes() == (root / name).read_bytes() == SOURCE
    assert not list((home / "research" / "projects").glob("*.json"))
    private = home / saved["records"]
    review = registration.prepare(home, private / "project.local.toml", None, staged=True)
    assert review["summary"]["snapshot"] == preview["snapshot"]
    settings = workspace.from_toml(home, private / "run.local.toml")
    assert settings["hosts"] == [host] and settings["argv"] == ["--device", "cpu"]
    assert settings["outputs"] == ["metrics.json"] and settings["checkpoints"] == ["head.pt"]
    with pytest.raises(Problem, match="DESTINATION_EXISTS"):
        head_check.prepare(*head, confirm=preview["confirm"])


@pytest.mark.parametrize(
    "failure",
    [
        "source",
        "environment",
        "switch-device",
        "traversal",
        "control-root",
        "source-root",
        "private",
        "bad-signature",
        "missing",
    ],
)
def test_prepare_leaves_no_copy_on_error(head, failure):
    home, project, root, name, dest, host, env = head
    preview = head_check.prepare(*head)
    if failure == "source":
        (root / name).write_bytes(SOURCE + b"# edit\n")
    if failure == "environment":
        env = "unknown"
    if failure == "control-root":
        dest = home / "new"
    if failure == "source-root":
        dest = root / "new"
    if failure == "traversal":
        name = "../head.py"
    if failure == "private":
        (root / name).write_bytes(SOURCE + b"# secret = should-block\n")
    if failure == "bad-signature":
        (root / name).write_text("class Wrong: pass")
    if failure == "missing":
        name = "missing.py"
    with pytest.raises((Problem, FileNotFoundError)):
        head_check.prepare(
            home,
            project,
            root,
            name,
            dest,
            host,
            env,
            gpu=failure == "switch-device",
            confirm=preview["confirm"],
        )
    assert not dest.exists() and not (home / "research" / "preparations").exists()
