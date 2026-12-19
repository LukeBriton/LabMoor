"""A local, metadata-only project draft cannot register files or enlarge a run."""

import json
import os
import subprocess
import tomllib
from pathlib import Path
from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_inputs import project as project

from labmoor import transport
from labmoor.private import Problem
from labmoor.research import protocol as wire
from labmoor.research import selection, workspace
from labmoor.snapshot import source


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True).stdout


def draft(home, result):
    file = home / result["file"]
    assert file.parent == home / "research" / "selections"
    assert file.name.endswith(".local.toml") and file.stat().st_nlink == 1
    if os.name == "posix":
        assert not file.stat().st_mode & 0o077
    return tomllib.loads(file.read_text(encoding="utf-8"))


def test_select_is_metadata_only_then_register_checked_current_bytes(project, capsys):
    home, root = project
    (root / "来源.toml").write_bytes(b"value = 7")
    private = root / "入口.py"
    private.write_bytes(b"password = 'forbidden example'\n")
    args = [
        "select",
        "--directory",
        root,
        "--project",
        "demo",
        "--file",
        "入口.py",
        "--file",
        "来源.toml",
    ]
    original = Path.open

    def only_controller(path, *args, **kwargs):
        assert not path.is_relative_to(root)
        return original(path, *args, **kwargs)

    with (
        patch.object(Path, "open", only_controller),
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(source, "git", side_effect=AssertionError),
    ):
        selected = call(capsys, home, *args)["selection"]
    assert not selected["registered"] and not selected["submitted"]
    assert selected["tracked"] == 0 and selected["files"] == 2
    assert selected["estimated_bytes"] == sum(f.stat().st_size for f in root.iterdir())
    assert all(
        name not in json.dumps(selected, ensure_ascii=False)
        for name in (root.name, private.name, "来源.toml", "demo")
    )
    assert draft(home, selected) == dict(
        project="demo", root=root.as_posix(), files=["入口.py", "来源.toml"]
    )
    register = ["register", "--file", home / selected["file"]]
    assert call(capsys, home, *register, status=3)["error"]["code"] == "SENSITIVE_CONTENT"
    assert not workspace.projects(home)
    private.write_bytes(b"print('reviewed')\n")
    review = call(capsys, home, *register)["registration"]
    assert review["files"] == 2 and not workspace.projects(home)
    call(capsys, home, *register, "--confirm", review["confirm"])
    assert workspace.projects(home)["demo"]["files"] == ["入口.py", "来源.toml"]
    old = (home / selected["file"]).read_bytes()
    again = call(capsys, home, *args)["selection"]
    assert again["file"] != selected["file"]
    assert (home / selected["file"]).read_bytes() == old


def tracked_tree(root):
    git(root, "init", "-q")
    (root / "src").mkdir()
    (root / "src" / "支持").mkdir()
    (root / "src" / "支持" / "util.py").write_bytes(b"step=1")
    (root / "src" / "settings.yaml").write_bytes(b"name: constant")
    (root / "src" / "secret.py").write_bytes(b"x=2")
    (root / "src" / "runner.py").write_bytes(b"print(1)")
    (root / "src" / "vanished.py").write_bytes(b"x=3")
    (root / ".gitignore").write_bytes(b"ignored.py\n")
    git(root, "add", "--", "src", "入口.py")
    (root / "src" / "vanished.py").unlink()
    (root / "src" / "ignored.py").write_bytes(b"ignored")
    (root / "src" / "untracked.py").write_bytes(b"untracked")


def test_tracked_python_only_no_filters_hooks_or_untracked_walk(project):
    home, root = project
    tracked_tree(root)
    (root / "src" / "runner.py").write_bytes(b"print('edited')\n")
    git(root, "config", "core.fsmonitor", "touch ran-monitor")
    git(root, "config", "filter.test.clean", "touch ran-filter")
    (root / ".gitattributes").write_bytes(b"*.py filter=test\n")
    selected = selection.prepare(home, "demo", root, ["src/settings.yaml"], ["src"])
    assert selected["files"] == selected["tracked"] == 3 and selected["excluded_python"] == 2
    data = draft(home, selected)
    assert data["files"] == ["src/runner.py", "src/settings.yaml", "src/支持/util.py"]
    _, payload = workspace.select(home, data, data["files"])
    assert b"edited" in payload
    broad = selection.prepare(home, "other", root, ["src/untracked.py"], ["."])
    names = draft(home, broad)["files"]
    assert broad["files"] == 4 and broad["tracked"] == 3
    assert names == ["src/runner.py", "src/untracked.py", "src/支持/util.py", "入口.py"]
    for path in ["ran-monitor", "ran-filter"]:
        assert not (root / path).exists()
    with pytest.raises(Problem, match="IGNORED_OR_MISSING"):
        selection.prepare(home, "bad", root, ["src/ignored.py"], [])


def test_never_select_known_credential_even_with_python_extension(project):
    home, root = project
    tracked_tree(root)
    credential = root / "src" / "runner.py"
    with patch.object(workspace, "source_root", return_value=[credential]):
        result = selection.prepare(home, "demo", root, [], ["src"])
        assert "src/runner.py" not in draft(home, result)["files"]
        assert result["excluded_python"] == 3
        with pytest.raises(Problem, match="PROTECTED_FILE"):
            selection.prepare(home, "demo", root, ["src/runner.py"], [])


@pytest.mark.parametrize(
    "files,trees",
    [
        ([], []),
        (["../other.py"], []),
        (["a.py", "A.py"], []),
        (["results/a.py"], []),
        (["入口.py"], ["."]),
        (["入口.py"], ["src", "src"]),
        (["入口.py"], ["p"] * 9),
        (["a.py"] * 257, []),
        ([".ssh/a.py"], []),
        (["*.py"], []),
        (["foo;test.py"], []),
        (["data.pt"], []),
    ],
)
def test_bad_input_no_partial_result(project, files, trees):
    home, root = project
    with pytest.raises(Problem):
        selection.prepare(home, "demo", root, files, trees)
    assert not (home / "research" / "selections").exists()


def test_limits_and_protected_directories(project):
    home, root = project
    for bad in (home, home.parent):
        with pytest.raises(Problem, match="INVALID_ROOT"):
            selection.prepare(home, "demo", bad, ["入口.py"], [])
    target = root / "入口.py"
    with target.open("r+b") as stream:
        stream.truncate(wire.PER_FILE + 1)
    with pytest.raises(Problem, match="FILE_LIMIT"):
        selection.prepare(home, "demo", root, ["入口.py"], [])
    target.write_bytes(b"x")
    os.link(target, root / "alias.py")
    with pytest.raises(Problem, match="UNSAFE_PATH"):
        selection.prepare(home, "demo", root, ["入口.py"], [])
    assert not (home / "research" / "selections").exists()


def test_git_literal_directory_and_protocol_bounds(project):
    home, root = project
    tracked_tree(root)
    with pytest.raises(Problem, match="OVERLAPPING_SELECTION"):
        selection.prepare(home, "demo", root, [], ["src", "src/支持"])
    for name in ("", "../", "..", "/absolute", "src\\..", ":!src", "src*", ".git"):
        with patch.object(source, "git", side_effect=AssertionError):
            with pytest.raises(Problem):
                selection.prepare(home, "demo", root, [], [name])
    for data in [
        b"100644 " + b"a" * 40 + b" 0\telsewhere.py\0",
        b"bad",
        b"bad\tbad.py\0",
        b"120000 " + b"0" * 40 + b" 0\tsrc/link.py\0",
        b"100644 " + b"0" * 40 + b" 2\tsrc/a.py\0",
        b"100644 " + b"0" * 40 + b" 0\tsrc/\xff.py\0",
    ]:
        with patch.object(source, "git", return_value=data):
            with pytest.raises(Problem):
                selection.prepare(home, "demo", root, [], ["src"])
    assert not (home / "research" / "selections").exists()


@pytest.mark.skipif(os.name == "nt", reason="unprivileged symlink test")
def test_symlink_targets_out_of_bounds(project):
    home, root = project
    tracked_tree(root)
    linked = root / "src" / "runner.py"
    linked.unlink()
    linked.symlink_to(root / "入口.py")
    selected = selection.prepare(home, "demo", root, [], ["src"])
    assert "src/runner.py" not in draft(home, selected)["files"]
    with pytest.raises(Problem, match="UNSAFE_PATH"):
        selection.prepare(home, "demo", root, ["src/runner.py"], [])
    (root / "linked").symlink_to(root / "src", target_is_directory=True)
    with pytest.raises(Problem, match="UNSAFE_PATH"):
        selection.prepare(home, "demo", root, [], ["linked"])
