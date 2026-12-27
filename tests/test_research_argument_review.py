"""Training role hints are positional evidence from one frozen entry, never an approval."""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest
from test_research_control import peer as peer
from test_research_matrix import baseline
from test_research_provenance import current_file
from test_research_verification import offline_state

from labmoor import cli, transport
from labmoor.private import Problem, digest, encode
from labmoor.research import argument_review as review
from labmoor.research import argument_tokens as tokens
from labmoor.research import drafts, workspace
from labmoor.snapshot import policy
from labmoor.workbench.service import Service

SOURCE = b"""
import argparse as ap
import missing_project_library

def configure():
    p = ap.ArgumentParser()
    p.add_argument('-l', '--lr', default=0.2, type=float, required=True)
    p.add_argument(
        '--random_seed', type=int,
        help="operator only",
    )
    p.add_argument('--fold', type=int)
    p.add_argument('--internal-flag', type=int, required=True)
    p.add_argument('--debug', action='store_true')
    p.add_argument('--optimizer', choices=['adam', 'sgd'])
    return p.parse_args()

raise RuntimeError("never execute")
"""
ARGV = ["--lr", "1e-5", "--random_seed", "0", "--fold", "2", "--debug"]


def test_review_only_frozen_bytes_and_confirmed_original_no_write(peer, capsys):
    home = peer.home
    current_file(peer).write_bytes(SOURCE)
    parent = baseline(peer, argv=ARGV)
    spec = dict(plan=parent["id"], confirm=parent["confirm"])
    current_file(peer).write_bytes(b"print('do not inspect active tree')\n")
    before = offline_state(home)
    with (
        patch.object(transport, "_run", side_effect=AssertionError),
        patch.object(workspace, "select", side_effect=AssertionError),
        patch.object(workspace, "freeze", side_effect=AssertionError),
    ):
        result = review.inspect(home, spec)
        assert Service(home).handle("argument-review", spec) == result
        with pytest.raises(Problem, match="OPERATOR_REQUIRED"):
            Service(home, lambda _: None).handle("argument-review", spec)
        cmd = [
            "--home",
            str(home),
            "research",
            "argument-review",
            "--plan",
            spec["plan"],
            "--confirm",
            spec["confirm"],
            "--json",
        ]
        assert cli.main(cmd) == 0
        assert json.loads(capsys.readouterr().out)["arguments"] == result
        assert cli.main([*cmd, "--plan", spec["plan"]]) == 2
        assert "INVALID_ARGUMENTS" in capsys.readouterr().out
        assert result["snapshot"] == parent["snapshot"]
        assert result["entry"] == policy.hash_bytes(SOURCE)
        assert result["status"] == "PARTIAL"
        assert result["declarations"] == 6
        assert result["missing"] == [13]
        assert [r["line"] for r in result["rows"]] == [7, 8, 12, 14]
        assert [r["value"] for r in result["rows"]] == [2, 4, 6, None]
        assert [r["use"] for r in result["rows"]] == ["parameter", "seed", "fold", None]
        assert [r["role"] for r in result["rows"]] == ["rate", "seed", "fold", "other"]
        raw = encode(result)
        for denied in (b"internal", b"library", b"random_seed", b"1e-5", b"operator", b"--lr"):
            assert denied not in raw
        assert result.pop("digest") == digest(result)
        assert before == offline_state(home)
        with pytest.raises(Problem, match="REVIEW_REQUIRED"):
            review.inspect(home, dict(spec, confirm="a" * 64))
        with pytest.raises(Problem):
            review.inspect(home, dict(spec, path="file"))
    drafts.change(home, "withdraw", spec["plan"], spec["confirm"])
    with pytest.raises(Problem):
        review.inspect(home, spec)


def test_recently_hidden_settings_stop_before_inspecting_source(peer):
    current_file(peer).write_bytes(SOURCE)
    parent = baseline(peer, argv=[*ARGV, "HiddenOwner"])
    spec = dict(plan=parent["id"], confirm=parent["confirm"])
    assert review.inspect(peer.home, spec)["rows"][0]["value"] == 2
    profile = dict(
        peer.profile,
        environments={
            "Next": dict(prefix="/home/HiddenOwner/env", python="python", cooperative=False)
        },
    )
    workspace.associate(peer.home, peer.host.id, profile, install=peer.plan["target"]["folder"])
    with (
        patch.object(tokens, "read", side_effect=AssertionError),
        pytest.raises(Problem, match="PRIVATE_INPUT"),
    ):
        review.inspect(peer.home, spec)


def test_missing_or_replaced_snapshot_never_uses_worktree(peer):
    current_file(peer).write_bytes(SOURCE)
    parent = baseline(peer, argv=ARGV)
    spec = dict(plan=parent["id"], confirm=parent["confirm"])
    path = peer.home / "research" / "snapshots" / parent["snapshot"]
    path.write_bytes(SOURCE + b"# replacement")
    with pytest.raises(Problem, match="SNAPSHOT_UNAVAILABLE"):
        review.inspect(peer.home, spec)
    path.unlink()
    with pytest.raises(Problem, match="SNAPSHOT_UNAVAILABLE"):
        review.inspect(peer.home, spec)


@pytest.mark.parametrize(
    ("args", "code"),
    [
        (["--lr", "inf"], "CHECK_REAL"),
        (["--lr", "1e999"], "CHECK_REAL"),
        (["--lr", "0.0"], "OUTSIDE_MATRIX"),
        (["--lr", "-0.5"], "OUTSIDE_MATRIX"),
        (["--lr=0.1"], "INLINE"),
        (["--lr"], "MISSING_VALUE"),
        (["--lr", "--debug"], "MISSING_VALUE"),
        (["--random_seed", "1.0"], "CHECK_INTEGER"),
        (["--fold", "-2"], "CHECK_UNIT"),
        (["--fold", "01"], "CHECK_UNIT"),
        (["--fold", "1000000"], "CHECK_UNIT"),
        (["--debug"], "SWITCH"),
        (["--optimizer", "adam"], "CUSTOM"),
        (["--learn", "4"], "UNDECLARED"),
        (["-l", "2", "--lr", "1"], "REPEATED"),
        (["--lr", "--", "--lr", "1"], "MISSING_VALUE"),
    ],
)
def test_ambiguous_or_incompatible_options_have_no_assignment(args, code):
    result = review.match(SOURCE, args)
    assert result["rows"][0]["code"] == code
    assert all(row["use"] is None for row in result["rows"])


@pytest.mark.parametrize(
    "data",
    [
        SOURCE.replace(b"type=float", b"type=int"),
        SOURCE.replace(b"'--lr'", b"'--batch-size'"),
    ],
)
def test_unexpected_role_type(data):
    row = review.match(data, ["-l", "1"])["rows"][0]
    assert row["code"] == "CHECK_TYPE" and row["use"] is None


def test_mixed_seed_and_fold_aliases_require_manual_review():
    data = SOURCE.replace(b"'--fold'", b"'--seed', '--fold'")
    result = review.match(data, ["--seed", "7"])
    assert result["rows"][0]["code"] == "CUSTOM"
    assert result["rows"][0]["use"] is None


def test_separate_equal_values_and_positional_tail():
    data = b"""from argparse import ArgumentParser as Options
options = Options()
options.add_argument("--lr", type=float, default=get_rate(3, 4))
options.add_argument("--batch-size", type=int)
options.add_argument("--seed", type=int)
"""
    result = review.match(
        data, ["--lr", "1", "--batch-size", "1", "--seed", "1", "--", "--lr", "2"]
    )
    assert result["status"] == "LEXICAL" and result["unmapped"] == 3
    assert [r["value"] for r in result["rows"]] == [2, 4, 6]
    assert [r["role"] for r in result["rows"]] == ["rate", "batch", "seed"]


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (b"# p.add_argument('--seed',type=int)\n", "UNSUPPORTED"),
        (b"p = argparser()\np.add_argument('--seed',type=int)", "UNSUPPORTED"),
        (b"p.add_argument('--lr',type=float)", "UNSUPPORTED"),
        (SOURCE + b"\nq=ap.ArgumentParser()\n", "MULTIPLE_PARSERS"),
        (SOURCE.replace(b"'--fold'", b"'--lr'"), "DUPLICATE_DECLARATION"),
        (SOURCE.replace(b"ap.ArgumentParser()", b"ap.ArgumentParser().other()"), "UNSUPPORTED"),
        (SOURCE.replace(b"ap.ArgumentParser()", b"ap.ArgumentParser(**settings)"), "UNSUPPORTED"),
        (
            SOURCE.replace(b"import argparse as ap", b"def unused():\n    import argparse as ap"),
            "UNSUPPORTED",
        ),
        (SOURCE.replace(b"def configure():", b"ap = other\ndef configure():"), "UNSUPPORTED"),
        (SOURCE + b"\nint = text\n", "UNSUPPORTED"),
        (b"# coding: latin-1\n" + SOURCE, "UNSUPPORTED"),
        (SOURCE + b"\x81", "UNSUPPORTED"),
        (SOURCE + b"\nvalue=(\n", "UNSUPPORTED"),
        (b"x\n" * (tokens.MAX_TOKENS + 1), "SOURCE_LIMIT"),
        (b"#" * (tokens.MAX_BYTES + 1), "SOURCE_LIMIT"),
        (SOURCE + b"\n" + b"x=1;" * 513, "SOURCE_LIMIT"),
    ],
)
def test_unsupported_does_not_emit_help_names_or_recommendations(data, reason):
    result = review.match(data, ARGV)
    assert result["status"] == reason
    assert result["declarations"] == 0 and result["missing"] == []
    assert not any(item["use"] for item in result["rows"])
    assert b"never execute" not in encode(result)
