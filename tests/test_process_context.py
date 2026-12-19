"""Only our own short-lived child, in a directory created for this test."""

import json
import os
import shutil
import subprocess
import sys
from unittest.mock import patch

import pytest

from labmoor.research import process_context as context

linux = pytest.mark.skipif(
    not sys.platform.startswith("linux") or os.getuid() == 0,
    reason="requires unprivileged Linux procfs",
)


def test_refuse_unapproved_invalid_or_unknown_platform(tmp_path, capsys):
    with patch.object(context, "snapshot", side_effect=AssertionError):
        for pid in (0, -1, True, 2**32):
            assert context.inspect(pid, tmp_path, authorized=True)["depth"] is None
        assert context.inspect(os.getpid(), tmp_path)["depth"] is None
        assert context.main(["--pid", "123", "--root", "private-directory"]) == 2
        assert "private-directory" not in capsys.readouterr().err
    with patch.object(context.sys, "platform", "win32"):
        assert context.inspect(os.getpid(), tmp_path, authorized=True)["relation"] == "UNSUPPORTED"


@linux
def test_known_external_process_cwd_moves_and_disappears(tmp_path, capsys):
    base = tmp_path.resolve()
    sub = base / "保密 项目"
    sub.mkdir()
    similarly_named = base / "保密"
    similarly_named.mkdir()
    code = (
        "import os,sys\nprint('ready',flush=True)\n"
        "sys.stdin.readline()\nos.chdir('..')\nprint('done',flush=True)\nsys.stdin.readline()"
    )
    with subprocess.Popen(
        [sys.executable, "-I", "-B", "-c", code],
        cwd=sub,
        text=True,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as child:
        try:
            assert child.stdout.readline() == "ready\n"
            pid = child.pid
            assert context.inspect(pid, sub, authorized=True)["relation"] == "ROOT"
            assert context.inspect(pid, similarly_named, authorized=True)["relation"] == "OUTSIDE"
            assert context.main(["--authorized", "--pid", str(pid), "--root", str(base)]) == 0
            row = json.loads(capsys.readouterr().out)
            assert set(row) == {"relation", "observed_at", "depth"}
            assert row["relation"] == "DESCENDANT" and row["depth"] == 1
            assert "保密" not in str(row)
            with patch.object(
                context,
                "snapshot",
                side_effect=[
                    ((1, 1), 10, sub, context.directory(sub, os.getuid())),
                    ((1, 1), 11, sub, context.directory(sub, os.getuid())),
                ],
            ):
                assert context.inspect(pid, sub, authorized=True)["relation"] == "UNAVAILABLE"
            child.stdin.write("move\n")
            child.stdin.flush()
            assert child.stdout.readline() == "done\n"
            assert context.inspect(pid, sub, authorized=True)["relation"] == "OUTSIDE"
        finally:
            child.stdin.close()
            child.wait(timeout=5)
    assert context.inspect(pid, base, authorized=True)["relation"] == "UNAVAILABLE"


@linux
def test_self_check_under_runner_shape(tmp_path):
    root = tmp_path.resolve()
    src = root / "source"
    src.mkdir()
    out = root / "output"
    out.mkdir()
    script = src / "check.py"
    shutil.copyfile(context.__file__, script)
    cmd = [sys.executable, "-I", "-B", "-S", script.name, "--self-check"]
    result = subprocess.run(
        cmd, cwd=src, env={"LABMOOR_OUTPUT_DIR": str(out)}, timeout=5, capture_output=True
    )
    assert result.returncode == 0 and result.stderr == b""
    target = out / "metrics.json"
    assert result.stdout.strip() == target.read_bytes()
    assert json.loads(result.stdout) == dict(step=1, total=1, completed=1, cwd_match=True)
    assert (
        subprocess.run(cmd, cwd=src, env={"LABMOOR_OUTPUT_DIR": str(out)}, timeout=5).returncode
        == 3
    )
