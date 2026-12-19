"""Review selected files without acquiring new authority or emitting project content."""

from hashlib import sha256
from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_control import peer as peer
from test_research_provenance import completed, current_file
from test_research_selection import git

from labmoor import transport
from labmoor.private import Problem, digest, encode
from labmoor.research import working, workspace
from labmoor.research.exposure import Catalog
from labmoor.snapshot import source
from labmoor.workbench.service import Service


def query(home):
    entry = Catalog(home).projects()[0]
    return dict(project=entry["name"], files=entry["files"], key=entry["key"])


def test_working_cli_service_and_original_baseline(peer, capsys):
    first = completed(peer)
    main = current_file(peer)
    project = query(peer.home)
    main.write_bytes(b"print('non-public working source')\n")
    service = Service(peer.home)
    with patch.object(transport, "_run", side_effect=AssertionError):
        result = service.handle("working", dict(project, against=first["run"]))
        cli = call(
            capsys,
            peer.home,
            "working",
            "--project",
            "example",
            "--file",
            "run.py",
            "--against",
            first["run"],
        )["working"]
    assert cli == result
    assert result["changes"] == dict(modified=1, unchanged=0, removed=0, added=0)
    assert result["files"][0]["after"]["sha256"] == sha256(main.read_bytes()).hexdigest()
    assert not result["working"]["git"] and result["working"]["against"] == first["run"]
    assert b"non-public" not in encode(result) and str(main.parent).encode() not in encode(result)
    assert not service.reviews


def test_index_head_and_raw_working_data_are_distinct(peer):
    root = current_file(peer).parent
    git(root, "init", "-q")
    git(root, "config", "core.autocrlf", "false")
    (root / "删除.py").write_bytes(b"# originally committed")
    (root / "same.py").write_bytes(b"# same\n")
    git(root, "add", "run.py", "删除.py", "same.py")
    git(
        root,
        "-c",
        "user.email=fixture@example.invalid",
        "-c",
        "user.name=Fixture",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-qm",
        "fixture",
    )
    (root / "run.py").write_bytes(b"# staged\n")
    (root / "extra.py").write_bytes(b"# added")
    git(root, "add", "extra.py", "run.py")
    git(root, "rm", "--cached", "删除.py")
    (root / "other.py").write_bytes(b"# untracked\n")
    (root / "run.py").write_bytes(b"# staged\r\n")
    (root / ".gitattributes").write_bytes(b"*.py filter=test\n")
    git(root, "config", "filter.test.clean", "touch ran-filter")
    names = ["run.py", "same.py", "删除.py", "extra.py", "other.py"]
    workspace.register(peer.home, "example", root, names)
    result = Service(peer.home).handle("working", query(peer.home))
    details = {row["path"]: row["git"] for row in result["files"]}
    head = git(root, "rev-parse", "HEAD").decode().strip()
    assert result["working"]["git"] == dict(head=head, staged=3, changed=1, untracked=2)
    assert details["run.py"] == dict(staged="modified", matches_index=False)
    assert details["extra.py"] == dict(staged="added", matches_index=True)
    assert details["same.py"] == dict(staged=None, matches_index=True)
    assert details["删除.py"] == dict(staged="removed", matches_index=None)
    assert details["other.py"] == dict(staged=None, matches_index=None)
    assert not (root / "ran-filter").exists()
    assert b"# staged" not in encode(result)


def test_unborn_head_and_recheck_index(peer):
    main = current_file(peer)
    root = main.parent
    git(root, "init", "-q")
    git(root, "add", "run.py")
    args = query(peer.home)
    git_info = working.inspect(peer.home, args)["working"]["git"]
    assert git_info == dict(head=None, staged=1, changed=0, untracked=0)
    saved = workspace.source_index(root, ["run.py"])
    with (
        patch.object(workspace, "source_index", side_effect=[saved, (None, {})]),
        pytest.raises(Problem, match="PROJECT_CHANGED"),
    ):
        working.inspect(peer.home, args)
    with (
        patch.object(source, "git", return_value=b"invalid"),
        pytest.raises(Problem, match="GIT_METADATA"),
    ):
        working.tree_ids(root, "a" * 40, ["run.py"])


def test_selection_and_registration_checked_before_source_access(peer):
    root = current_file(peer).parent
    args = query(peer.home)
    (root / "unknown.py").write_bytes(b"extra=1")
    with patch.object(workspace, "source_stat", side_effect=AssertionError):
        for values in [
            dict(project="../outside"),
            dict(key=digest("other")),
            dict(root=str(root)),
            dict(files=["unknown.py"]),
            dict(files=["../unknown.py"]),
            dict(files=[]),
            dict(against=None),
            dict(project=123),
        ]:
            with pytest.raises(Problem):
                Service(peer.home).handle("working", dict(args, **values))
    workspace.register(peer.home, "example", root, ["run.py", "unknown.py"])
    with pytest.raises(Problem, match="PROJECT_CHANGED"):
        working.inspect(peer.home, args)
    current_file(peer).write_bytes(b"password=1")
    with pytest.raises(Problem, match="SENSITIVE_CONTENT"):
        working.inspect(peer.home, query(peer.home))
