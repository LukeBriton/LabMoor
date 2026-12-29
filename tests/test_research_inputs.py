"""V3 selects exact files in a local project and never consults an arbitrary path from HTTP."""

import subprocess

import pytest

from labmoor.private import Problem
from labmoor.research import protocol as wire
from labmoor.research import workspace


@pytest.fixture
def project(tmp_path):
    home = tmp_path.resolve() / "controller"
    folder = tmp_path.resolve() / "研究 项目"
    home.mkdir(mode=0o700)
    folder.mkdir()
    (folder / "入口.py").write_text("print(1)", encoding="utf8")
    return home, folder


def test_freeze_explicit_large_selection_and_detect_drift(project):
    home, root = project
    files = ["入口.py"]
    for i in range(75):
        name = f"folder-{i}.txt"
        (root / name).write_bytes(b"long text\n" * 2000)
        files.append(name)
    workspace.register(home, "lab", root, files)
    profile = workspace.stored(home, "projects", "lab")
    selected, raw = workspace.select(home, profile, files)
    assert len(raw) > 1024**2
    settings = workspace.defaults("lab", files, "入口.py", ["alpha"])
    inputs = workspace.job(settings, selected["manifest"])
    workspace.freeze(home, inputs, raw)
    (root / "入口.py").write_text("print(2)")
    assert workspace.select(home, profile, files)[0] != selected
    assert workspace.frozen(home, inputs) == raw
    dest = workspace.directory(home, "snapshots") / selected["snapshot"]
    dest.write_bytes(b"wrong")
    with pytest.raises(Problem, match="INPUT_CHANGED"):
        workspace.frozen(home, inputs)


def test_unregistered_or_sensitive(project):
    home, root = project
    workspace.register(home, "lab", root, ["入口.py"])
    for name in (
        "other.py",
        "../etc",
        "/a",
        "secrets.txt",
        "a.py:stream",
        ".env",
        "CON.txt",
        "checkpoint.pt",
        "data/config.toml",
        "id_rsa.txt",
        "logs/a.txt",
    ):
        with pytest.raises(Problem):
            workspace.select(home, workspace.stored(home, "projects", "lab"), [name])
    (root / "bad.py").write_text("password = 'not-a-real-value'")
    with pytest.raises(Problem, match="SENSITIVE_CONTENT"):
        workspace.register(home, "danger", root, ["bad.py"])
    with pytest.raises(Problem, match="PATH_COLLISION"):
        wire.paths(["Folder/a.py"] + [f"{i}.py" for i in range(64)] + ["folder/A.py"])


def test_git_selected_dirty_and_ignored(project):
    home, root = project

    def git(*args):
        return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)

    git("init", "-q")
    git("add", "--", "入口.py")
    (root / "入口.py").write_text("print(3)")
    (root / ".gitignore").write_text("hidden.py\n")
    (root / "hidden.py").write_text("print(2)")
    (root / "extra.py").write_text("print(4)")
    workspace.register(home, "lab", root, ["入口.py", "extra.py"])
    info, data = workspace.select(
        home, workspace.stored(home, "projects", "lab"), ["入口.py", "extra.py"]
    )
    assert b"print(3)" in data and b"print(4)" in data
    assert info["head"] is None
    with pytest.raises(Problem, match="IGNORED_OR_MISSING"):
        workspace.register(home, "lab", root, ["hidden.py"])


@pytest.mark.parametrize(
    "field,value",
    [
        ("gpu_count", 2),
        ("min_free_mib", 100),
        ("cpu", True),
        ("cpu", 0),
        ("cpu", 2**20 + 1),
        ("memory_mib", wire.MEMORY_MAX + 1),
        ("seconds", -1),
        ("seconds", False),
        ("seconds", 2**53),
        ("argv", ["--token=not-a-real-value"]),
        ("outputs", ["../report.txt"]),
        ("checkpoints", ["result.py"]),
        ("imports", ["os"]),
        ("libraries", True),
        ("references", [dict(name="abc", kind="arbitrary")]),
        ("env", {"PATH": "evil"}),
    ],
)
def test_reject_unreviewed_contract(project, field, value):
    home, root = project
    settings = workspace.defaults("x", ["入口.py"], "入口.py", ["first"])
    settings[field] = value
    source, _ = workspace.select(home, dict(root=str(root), files=["入口.py"]), ["入口.py"])
    with pytest.raises(Problem):
        workspace.job(settings, source["manifest"])
