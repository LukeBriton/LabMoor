"""No SSH. Exercise the exact Linux inspection command with synthetic trust roots."""

import os
import shlex
import subprocess
import sys

import pytest

from labmoor.private import Problem, decode, digest, encode
from labmoor.research import physical, survey

linux = pytest.mark.skipif(
    sys.platform != "linux" or getattr(os, "getuid", lambda: 0)() == 0,
    reason="ordinary Linux account",
)


def profile(root, **kwargs):
    result = dict(root=str(root), resources={}, environments={}, aliases={}, catalog={})
    result.update(kwargs)
    return result


@pytest.mark.parametrize(
    "invalid",
    [
        "relative",
        "/",
        "//net",
        "/x/../y",
        "/x\nb",
        "/x\\b",
        "/x/./A",
        "/x/$(id)",
        "/x/;",
        "/x/p:",
        "/x//t",
        "/x/~",
    ],
)
def test_invalid_paths(invalid):
    with pytest.raises(Problem):
        survey.validate(profile(invalid))


def test_scope_and_transport():
    x = profile("/root1", resources={"samples": "/root1/数据"})
    assert survey.validate(x) == digest(x)
    assert shlex.split(survey.command())[:6] == ["exec", "/usr/bin/python3", "-I", "-S", "-B", "-c"]
    assert len(shlex.split(survey.command())) == 7
    assert len(survey.command()) < 24000
    with pytest.raises(Problem, match="RESOURCE_OUTSIDE_ROOT"):
        survey.validate(profile("/root1", resources={"samples": "/root10/data"}))
    with pytest.raises(Problem):
        survey.validate(
            profile(
                "/root1", environments={"a": dict(prefix="/prefix", cooperative=1, python="python")}
            )
        )


def make_env(prefix):
    (prefix / "bin").mkdir(parents=True)
    (prefix / "lib/python3.11/site-packages/torch").mkdir(parents=True)
    (prefix / "lib/python3.11/site-packages/torch/__init__.py").write_text("raise RuntimeError")
    (prefix / "lib/python3.11/site-packages/not-run.pth").write_text("import missing_package")
    (prefix / "lib/python3.11/site-packages/torch-2.6.0+cu124.dist-info").mkdir()
    (prefix / "conda-meta").mkdir()
    (prefix / "conda-meta/history").write_text("metadata")
    (prefix / "bin/python3.11").write_text("raise SystemExit")
    (prefix / "bin/python3.11").chmod(0o755)
    (prefix / "bin/python").symlink_to("python3.11")
    (prefix / "bin/copy").hardlink_to(prefix / "bin/python3.11")


@linux
def test_actual_linux_survey(tmp_path):
    import pwd

    prefix = tmp_path / "普通 目录"
    make_env(prefix)
    (tmp_path / "alias").symlink_to(prefix)
    target = profile(
        tmp_path,
        environments={
            "env": dict(prefix=str(tmp_path / "alias"), cooperative=True, python="python")
        },
        aliases={str(tmp_path / "alias"): str(prefix)},
        catalog={"root": str(tmp_path)},
        resources={"ref": str(prefix)},
    )
    survey.validate(target)
    request = dict(target=target, account=pwd.getpwuid(os.getuid()).pw_name, nonce="fixture")

    def run(req):
        result = subprocess.run(
            shlex.split(survey.command())[1:],
            input=encode(req),
            capture_output=True,
            timeout=10,
            check=True,
        )
        assert result.stderr == b""
        return result.stdout

    raw = run(request)
    data = survey.verify(raw, request)
    assert data["storage"]["result"]["owner"]
    assert data["resources"]["ref"]["ok"]
    assert data["catalog"]["root"]["result"]["directories"] == [prefix.name]
    evidence = data["environments"]["env"]["result"]["evidence"]
    assert evidence["ignored_hooks"] == 1
    assert evidence["python"]["file"]["links"] == 2
    assert evidence["core"] == ["torch-2.6.0+cu124.dist-info"]
    assert evidence["shared"]
    assert evidence["version"] == "python3.11"
    with pytest.raises(Problem, match="INVALID_OBSERVATION"):
        survey.verify(raw + b"\n", request)
    with pytest.raises(Problem, match="INVALID_OBSERVATION"):
        survey.verify(raw, dict(request, nonce="replay"))
    changed = decode(raw)
    changed["data"]["environments"]["env"]["result"]["evidence"]["version"] = "other"
    with pytest.raises(Problem):
        survey.verify(encode(changed) + b"\n", request)
    wrong = dict(request, account="no-such-fixture")
    with pytest.raises(Problem, match="ACCOUNT_MISMATCH"):
        survey.verify(run(wrong), wrong)


@linux
def test_scoped_exception_and_recheck(tmp_path):
    prefix = tmp_path / "base"
    make_env(prefix)
    prefix.chmod(0o777)
    alias = tmp_path / "alias"
    alias.symlink_to(prefix)
    with pytest.raises(physical.Refused, match="ALIAS_UNBOUND"):
        physical.environment(str(alias), {}, True)
    with pytest.raises(physical.Refused, match="ALIAS_CHANGED"):
        physical.environment(str(alias), {str(alias): "/unrelated"}, True)
    with pytest.raises(physical.Refused, match="SHARED_WRITABLE"):
        physical.environment(str(prefix), {}, False)
    f = physical.environment(str(prefix), {}, True)
    assert f == physical.environment(str(prefix), {}, True)
    (prefix / "conda-meta/history").write_text("new packages")
    assert f["fingerprint"] != physical.environment(str(prefix), {}, True)["fingerprint"]
    (prefix / "bin/python").unlink()
    (prefix / "bin/python").symlink_to("/usr/bin/python3")
    with pytest.raises(physical.Refused, match="INVALID_INTERPRETER"):
        physical.environment(str(prefix), {}, True)


@linux
def test_catalog_does_not_follow_symlinks_or_read_files(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").symlink_to("/etc")
    (tmp_path / "secret.txt").touch()
    (tmp_path / "project.toml").touch(mode=0)
    (tmp_path / "archive.zip").touch()
    report = physical.catalog(str(tmp_path), {})
    assert report["directories"] == ["a"]
    assert report["files"] == ["project.toml"]
    assert not report["truncated"]


@linux
def test_multiple_libraries_follow_only_verified_interpreter(tmp_path):
    prefix = tmp_path / "base"
    make_env(prefix)
    (prefix / "lib/python3.9").mkdir()
    evidence = physical.environment(str(prefix), {}, True)["evidence"]
    assert evidence["version"] == "python3.11"
    assert set(evidence["library_versions"]) == {"python3.9", "python3.11"}
    (prefix / "bin/python").unlink()
    (prefix / "bin/python").write_text("unqualified")
    (prefix / "bin/python").chmod(0o755)
    with pytest.raises(physical.Refused, match="AMBIGUOUS_PYTHON"):
        physical.environment(str(prefix), {}, True)


@linux
def test_select_python_under_the_same_approved_prefix(tmp_path):
    prefix = tmp_path / "recognized"
    make_env(prefix)
    (prefix / "lib/python3.1").mkdir()
    evidence = physical.environment(str(prefix), {}, True, "python3.11")["evidence"]
    assert evidence["executable"] == str(prefix / "bin/python3.11")
    (tmp_path / "readonly.tar.gz").touch()
    (tmp_path / "alias").symlink_to("/etc")
    counts = physical.catalog(str(tmp_path), {})["counts"]
    assert counts["archives"] == 1 and counts["links"] == 1
