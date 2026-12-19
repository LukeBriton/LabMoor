"""Non-Git discovery never reads source content, registers or follows special directories."""

import os
from pathlib import Path
from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_inputs import project as project
from test_research_selection import draft, tracked_tree

from labmoor.private import Problem
from labmoor.research import discovery, selection, workspace
from labmoor.snapshot import source


def test_scan_cli_is_bounded_metadata_only_then_checks_content(project, capsys):
    home, root = project
    for name in (
        "src/中 文",
        "models",
        "local-data",
        ".venv",
        "nested/.git",
        "tools",
        "cache",
        "logs",
    ):
        folder = root / name
        folder.mkdir(parents=True)
        (folder / "net.py").write_bytes(b"ok=1")
    (root / "tools" / "pyvenv.cfg").touch()
    (root / "nested" / "inner.py").touch()
    (root / "src" / "secret.py").touch()
    (root / "src" / "model.pt").touch()
    (root / "src" / "config.yaml").write_bytes(b"n: 1")
    (root / "src" / "trial.py").write_bytes(b"password = 'example in private test fixture'")
    (root / "src" / "linked.py").hardlink_to(root / "src" / "trial.py")
    args = [
        "select",
        "--directory",
        root,
        "--project",
        "test",
        "--scan-python",
        ".",
        "--file",
        "src/config.yaml",
    ]
    original = Path.open

    def check(path, *a, **kw):
        assert not path.is_relative_to(root)
        return original(path, *a, **kw)

    with patch.object(Path, "open", check), patch.object(source, "git", side_effect=AssertionError):
        selected = call(capsys, home, *args)["selection"]
    assert selected["tracked"] == 0 and selected["files"] == 3
    assert selected["skipped_directories"] >= 7 and selected["excluded_python"] == 3
    expected = ["src/config.yaml", "src/中 文/net.py", "入口.py"]
    assert draft(home, selected)["files"] == expected
    assert not workspace.projects(home)
    (root / "src" / "linked.py").unlink()
    choice = selection.prepare(home, "again", root, [], [], scan=["src"])
    assert draft(home, choice)["files"] == ["src/trial.py", "src/中 文/net.py"]
    assert (
        call(capsys, home, "register", "--file", home / choice["file"], status=3)["error"]["code"]
        == "SENSITIVE_CONTENT"
    )
    assert not workspace.projects(home)


def test_scan_refuses_crossing_ignore_and_git_boundaries(project):
    home, root = project
    tracked_tree(root)
    for start, dirs in [(root, ["."]), (root, ["src"]), (root / "src", ["."])]:
        with pytest.raises(Problem, match="DISCOVERY_BOUNDARY"):
            selection.prepare(home, "demo", start, [], [], scan=dirs)
    with pytest.raises(Problem, match="INCOMPATIBLE_SELECTION"):
        selection.prepare(home, "demo", root, [], ["src"], scan=["."])


def test_never_partial_directory_discovery(project):
    home, root = project
    src = root / "src"
    src.mkdir()
    (src / "run.py").write_bytes(b"ok=1")
    for limit in ("MAX_ENTRIES", "MAX_DIRECTORIES"):
        with patch.object(discovery, limit, 1), pytest.raises(Problem, match="DISCOVERY_LIMIT"):
            selection.prepare(home, "demo", root, [], [], scan=["."])
    for dirs in [
        ["../outside"],
        ["/tmp"],
        ["src", "SRC"],
        ["src", "SRC/nested"],
        [".", "src"],
        ["data"],
        [".git"],
    ]:
        with pytest.raises(Problem):
            selection.prepare(home, "demo", root, [], [], scan=dirs)
    (src / ".gitignore").touch()
    with pytest.raises(Problem, match="DISCOVERY_BOUNDARY"):
        selection.prepare(home, "demo", root, [], [], scan=["src"])
    assert not (home / "research" / "selections").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX link, case and byte-level names")
def test_links_non_utf8_and_case_collision(project):
    home, root = project
    sub = home.parent / "outside"
    sub.mkdir()
    (sub / "foreign.py").write_bytes(b"x=1")
    (root / "linked").symlink_to(sub, target_is_directory=True)
    (root / "link.py").symlink_to(sub / "foreign.py")
    (root / os.fsdecode(b"invalid-\xff.py")).touch()
    os.mkfifo(root / "special.py")
    result = selection.prepare(home, "demo", root, [], [], scan=["."])
    assert draft(home, result)["files"] == ["入口.py"]
    with pytest.raises(Problem):
        selection.prepare(home, "demo", root, [], [], scan=["linked"])
    for name in ("Camel.py", "camel.py"):
        (root / name).write_bytes(b"x=1")
    with pytest.raises(Problem, match="PATH_COLLISION"):
        selection.prepare(home, "demo", root, [], [], scan=["."])
