"""Exercise offline research matrix approvals in separate operator CLI processes.

Run with python -I -B and either --source or --require-wheel. Optionally supply a
trusted --dev24-wheel and --dev24-sha256 to use its uninstalled v1 client for
individual operations. Only synthetic drafts in a disposable research home are used.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import itertools
import json
import os
import re
import runpy
import subprocess
import sys
import traceback
import zipfile
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch

Record = dict[str, Any]
HERE = Path(__file__).resolve().parent
OFFLINE = runpy.run_path(str(HERE / "check-transfer-review.py"))
OLD = "0.1.0.dev24"
VALUES, UNITS = ("1e-3", "0.003"), ("17", "43", "0")
FROZEN = b"pass  # original-source-marker\n"
# A CLI operation may use the frozen archive, never the changed project file.
ENTRY = """
import os, runpy, sys
from pathlib import Path
source, expected, version, changed = sys.argv[1:5]
del sys.argv[1:5]
def offline(event, args):
    if event in ("subprocess.Popen", "os.system", "os.posix_spawn") or event.startswith("socket."):
        os._exit(91)
    if event == "open" and isinstance(args[0], (str, bytes)):
        if os.path.normcase(os.path.abspath(os.fsdecode(args[0]))) == os.path.normcase(changed):
            os._exit(92)
sys.addaudithook(offline)
if source:
    sys.path.insert(0, source)
import labmoor
assert Path(labmoor.__file__).resolve() == Path(expected) and labmoor.__version__ == version
runpy.run_module("labmoor", run_name="__main__")
"""


@dataclass(frozen=True)
class Client:
    path: Path
    version: str
    installed: bool = False


def previous(folder: Path, wheel: Path, pin: str) -> Client:
    """The archive verifier needs physical .py files. Materialize only package sources."""
    assert wheel.name == f"labmoor-{OLD}-py3-none-any.whl"
    read = runpy.run_path(str(HERE / "install-local.py"))["package"]
    root = folder / "previous"
    root.mkdir(mode=0o700)
    with zipfile.ZipFile(io.BytesIO(read(wheel, pin))) as archive:
        assert sum(item.file_size for item in archive.infolist()) <= 32 * 1024**2
        for item in archive.infolist():
            if not item.filename.startswith("labmoor/") or not item.filename.endswith(".py"):
                continue
            assert re.fullmatch(r"labmoor/(?:[a-zA-Z0-9_]+/)*[a-zA-Z0-9_]+\.py", item.filename)
            location = root / item.filename
            location.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with location.open("xb") as target:
                target.write(archive.read(item))
    return Client(root / "labmoor/__init__.py", OLD)


def baseline(home: Path, source: Path) -> Record:
    """Only register synthetic local inputs. No observation, deployment or grant."""
    from labmoor import inventory
    from labmoor.research import drafts, workspace
    from labmoor.research.exposure import Catalog

    reference, trust = home / "reference", home / "trust"
    reference.write_bytes(b"fixture")
    trust.write_bytes(b"fixture-trust")
    host = inventory.Host(
        "internalworker",
        "Internalworker",
        "internalworker",
        "node.invalid",
        22,
        "mockuser",
        str(reference),
        str(trust),
        "external-overlay",
    )
    inventory.save(home, host, host.profile)
    workspace.associate(
        home,
        host.id,
        dict(
            root="/fixture",
            catalog={},
            aliases={},
            resources={"sampledata": "/fixture/data"},
            environments={
                "localenv": dict(prefix="/fixture/env", cooperative=False, python="python3")
            },
        ),
    )
    source.parent.mkdir(mode=0o700)
    source.write_bytes(FROZEN)
    workspace.register(home, "sample", source.parent, [source.name])
    settings = workspace.defaults("sample", [source.name], source.name, [host.id])
    settings.update(
        argv=["--rate", "0.025", "--seed", "9", "--steps", "3", "--model", "base", "--fold", "1"],
        environment="localenv",
        references=[dict(kind="dataset", name="sampledata")],
        cpu=2,
        memory_mib=256,
        seconds=0,
        outputs=["metrics.json"],
    )
    public = Catalog(home).settings(settings)
    assert public is not None
    draft = drafts.save(home, public)
    assert draft["settings"] == public and draft["local_source"] and not draft["can_launch"]
    source.write_bytes(b"raise AssertionError('changed-source-marker')\n")
    return draft


class Case:
    def __init__(self, folder: Path, current: Client, previous: Client | None):
        self.current = current
        self.single = previous or current
        self.stage = "setup"
        self.calls = 0
        self.home = folder / "研究根 & draft"
        self.source = folder / "合成项目" / "train.py"
        self.env = {
            k: os.environ[k]
            for k in ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT")
            if k in os.environ
        }
        for key in ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "TEMP", "TMP", "TMPDIR"):
            self.env[key] = str(folder)
        self.env["PATH"] = os.pathsep.join([str(Path(sys.executable).parent), os.defpath])

    def call(
        self,
        op: str,
        *args: str,
        single: bool = False,
        status: int = 0,
        error: str | None = None,
    ) -> Record:
        self.calls += 1
        client = self.single if single else self.current
        self.stage = f"{op} #{self.calls}"
        readonly = op in ("matrix-view", "verify", "snapshot", "drafts") or (
            op == "matrix" and "--save" not in args
        )
        before = OFFLINE["fingerprint"](self.home) if readonly else None
        process = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-X",
                "utf8",
                "-c",
                ENTRY,
                "" if client.installed else str(client.path.parent.parent),
                client.path,
                client.version,
                self.source,
                "--home",
                self.home,
                "research",
                op,
                *args,
                "--json",
            ],
            cwd=self.home.parent,
            env=self.env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=30,
        )
        assert not readonly or before == OFFLINE["fingerprint"](self.home)
        assert not process.stderr and 0 < len(process.stdout) <= 131072
        body = json.loads(process.stdout)
        assert (
            isinstance(body, dict)
            and process.returncode == status
            and body["ok"] is (error is None)
        )
        visible = json.dumps(body, ensure_ascii=False).lower()
        for marker in (
            "source-marker",
            "internalworker",
            "node.invalid",
            "mockuser",
            "fixture-trust",
            "/fixture",
            self.home.parent.name,
        ):
            assert marker.lower() not in visible
        if error is not None:
            assert body["error"]["code"] == error and "matrix" not in body
        else:
            assert body["schema_version"] == 1
        return body

    def check(self, total: int, closed: int, *, single: bool = False) -> None:
        report = self.call("verify", single=single)["verification"]
        assert (
            report["ok"] and not report["issues"] and not report["runs"] and not report["runners"]
        )
        assert report["plans"] == dict(total=total, linked=0, closed=closed, open=total - closed)

    def directories(self) -> None:
        """Verify old-reader refusal, full replacement and rollback on a disposable profile."""
        import tomllib

        from labmoor.research import configuration, workspace

        host = "internalworker"
        original = workspace.host_profile(self.home, host)

        def export(*, single: bool = False) -> tuple[Path, Record]:
            item = self.call("config-copy", "--host", host, single=single)["configuration"]
            path = self.home / item["file"]
            raw = path.read_bytes()
            assert hashlib.sha256(raw).hexdigest() == item["sha256"]
            return path, tomllib.loads(raw.decode())

        path, data = export(single=True)
        before = dict(data["resources"])
        assert before == original["target"]["resources"]
        data["resources"].update({f"Weights{i:02d}": f"/fixture/模型/v{i}" for i in range(1, 65)})
        args = ["--host", host, "--file", str(path)]
        path.write_bytes(configuration.render("host", data))
        self.call("configure", *args, status=3, error="RESOURCE_DIRECTORY_LIMIT")
        assert workspace.host_profile(self.home, host) == original
        data["resources"].pop("Weights64")
        path.write_bytes(configuration.render("host", data))
        stage = self.call("configure", *args, "--stage")["registration"]
        assert stage["resources"] == 64 and stage["changes"]["resources"]["added"] == 63
        assert workspace.host_profile(self.home, host) == original
        saved = self.call("configure", *args, "--confirm", stage["confirm"])["registration"]
        assert saved["saved"] and saved["resources"] == 64
        if self.single != self.current:
            self.call("config-copy", "--host", host, single=True, status=3, error="INVALID_SCOPE")
        path, expanded = export()
        assert expanded["resources"] == data["resources"]
        self.call("configure", *args, status=3, error="CONFIG_STALE")
        expanded["resources"] = before
        path.write_bytes(configuration.render("host", expanded))
        args[-1] = str(path)
        preview = self.call("configure", *args)["registration"]
        assert preview["changes"]["resources"]["removed"] == 63
        restored = self.call("configure", *args, "--confirm", preview["confirm"])["registration"]
        assert restored["saved"] and restored["resources"] == 1
        assert workspace.host_profile(self.home, host) == original
        assert export(single=True)[1]["resources"] == before

    def exercise(self) -> Record:
        self.call("init")
        parent = baseline(self.home, self.source)
        self.directories()
        base = ["--plan", parent["id"], "--confirm", parent["confirm"]]
        args = [
            *base,
            "--position",
            "2",
            *repeated("--value", VALUES),
            "--axis",
            "seed",
            "--unit-position",
            "4",
            *repeated("--unit", UNITS),
        ]
        preview = self.call("matrix", *args)["matrix"]
        validate(self.home, parent, preview, 2, VALUES, "seed", 4, UNITS)
        assert self.call("matrix", *args)["matrix"] == preview
        key = preview["id"]
        save = [*args, "--save", key]
        lookup = ["--matrix", key]
        self.call("matrix-view", *lookup, error="UNKNOWN_MATRIX", status=3)
        models = ("gru", "rnn", "mlp", "linear_2")
        folds = ("3", "1", "2", "0")
        wide = self.call(
            "matrix",
            *base,
            "--position",
            "8",
            *repeated("--value", models),
            "--axis",
            "fold",
            "--unit-position",
            "10",
            *repeated("--unit", folds),
        )["matrix"]
        validate(self.home, parent, wide, 8, models, "fold", 10, folds)
        assert wide["id"] != key
        self.call("matrix", *save, "--save", wide["id"], status=2, error="INVALID_ARGUMENTS")
        self.call("matrix-view", *lookup, "--save", key, status=2, error="INVALID_ARGUMENTS")
        for old, new, reason in (
            ("17", "017", "INVALID_MATRIX"),
            ("0.003", "0.001", "INVALID_MATRIX"),
            ("0.003", "internalworker", "PRIVATE_INPUT"),
        ):
            self.call("matrix", *(new if x == old else x for x in args), status=3, error=reason)
        reordered = [*args[: -2 * len(UNITS)], *repeated("--unit", UNITS[::-1])]
        self.call("matrix", *reordered, "--save", key, status=3, error="REVIEW_REQUIRED")
        self.check(1, 0)
        # Simulate a lost receipt: recover by digest before repeating the exact save.
        self.call("matrix", *save)
        saved = self.call("matrix-view", *lookup)["matrix"]
        self.members(parent, preview, saved)
        # Equivalent numbers with different spellings still produce different argv.
        respelled = ["0.001" if x == "1e-3" else x for x in save]
        self.call("matrix", *respelled, status=3, error="REVIEW_REQUIRED")
        assert self.call("matrix", *save)["matrix"] == saved
        if self.single != self.current:
            self.call("matrix-view", *lookup, status=2, error="INVALID_ARGUMENTS", single=True)
        self.check(7, 0, single=True)
        rows = saved["rows"]
        first, second = rows[:2]
        for _ in range(2):
            result = self.call(
                "replan", "--plan", first["current"], "--confirm", first["confirm"], single=True
            )
            child = result["plan"]
            assert result["closed"] == child["previous_plan"] == first["current"]
            assert child["input"] == first["input"] and child["snapshot"] == saved["snapshot"]
            assert "matrix" not in child and not child["can_launch"]
            first.update(current=child["id"], confirm=child["confirm"], phase="REPLANNED")
            assert self.call("matrix-view", *lookup)["matrix"] == saved
        for plan, confirm in (
            (second["draft"], second["confirm"]),
            (parent["id"], parent["confirm"]),
        ):
            result = self.call("withdraw", "--plan", plan, "--confirm", confirm, single=True)
            assert result["closed"] == plan and result["plan"] is None
        second["phase"] = "WITHDRAWN"
        assert self.call("matrix-view", *lookup)["matrix"] == saved
        assert self.call("matrix", *save)["matrix"] == saved
        self.check(9, 4)
        if self.single != self.current:
            self.check(9, 4, single=True)
        self.damage(rows[-1]["draft"], lookup, save)
        return dict(
            calls=self.calls,
            registered=64,
            oversized_refused=True,
            legacy_after_rollback=self.single != self.current,
            drafts=len(rows),
            largest=wide["count"],
            replanned=2,
            withdrawn=2,
            lost_receipt=True,
            incomplete_rejected=True,
            runs=0,
        )

    def members(self, parent: Record, preview: Record, saved: Record) -> None:
        from labmoor.research import offline, records

        items = self.call("drafts", single=True)["drafts"]
        plans = {row["id"]: row for row in items["plans"]}
        assert not items["before"] and plans[parent["id"]]["confirm"] == parent["confirm"]
        assert len(plans) == len(items["plans"]) == 7
        for name in ("run", "attempt"):
            assert len({plan[name] for plan in plans.values()}) == len(plans)
        expected = []
        with offline.view(self.home) as db:
            original = records.plan(db, parent["id"])
            for row in preview["rows"]:
                plan = plans[row["draft"]]
                assert (
                    plan["input"] == row["input"]
                    and plan["local_source"]
                    and not plan["can_launch"]
                )
                assert plan["settings"] == dict(preview["settings"], argv=row["argv"])
                if self.single == self.current:
                    assert plan["matrix"] == dict(id=saved["id"], index=row["index"], count=6)
                else:
                    assert "matrix" not in plan
                raw = records.plan(db, plan["id"])
                assert raw["draft_version"] == 1 and not raw["ready"] and raw["placement"] is None
                assert (
                    raw["contract"] is None
                    and raw["waiting_manifest"] == original["waiting_manifest"]
                )
                assert raw["settings"] == dict(original["settings"], argv=row["argv"])
                expected.append(
                    dict(row, current=plan["id"], confirm=plan["confirm"], phase="DRAFT")
                )
        assert saved == dict(preview, saved=True, rows=expected)
        for row in expected:
            view = self.call("snapshot", "--plan", row["draft"], single=True)["snapshot"]
            assert view["current"] == dict(
                plan=row["draft"],
                confirm=row["confirm"],
                snapshot=saved["snapshot"],
                count=1,
                bytes=len(FROZEN),
            )
            assert view["files"][0]["after"]["sha256"] == hashlib.sha256(FROZEN).hexdigest()

    def damage(self, key: str, lookup: list[str], save: list[str]) -> None:
        from labmoor.research import records

        # Remove one unused original and its audit together. Ordinary plan counts still agree.
        with records.transaction(self.home) as db:
            for table in (
                "research_grants",
                "research_calls",
                "research_observations",
                "research_deployments",
                "research_runs",
                "research_segments",
            ):
                assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,)
            assert db.execute("DELETE FROM research_plans WHERE id=?", (key,)).rowcount == 1
            assert (
                db.execute(
                    "DELETE FROM audit WHERE subject=? AND operation='research-plan'", (key,)
                ).rowcount
                == 1
            )
        before = OFFLINE["fingerprint"](self.home)
        self.call("matrix-view", *lookup, status=5, error="MATRIX_HISTORY")
        self.call("matrix", *save, status=5, error="MATRIX_HISTORY")
        bad = self.call("verify", status=5, error="LOCAL_CHECK_FAILED")["verification"]
        assert not bad["ok"] and bad["issues"] == ["PLAN_HISTORY"]
        assert OFFLINE["fingerprint"](self.home) == before


def repeated(option: str, values: tuple[str, ...]) -> list[str]:
    return [item for value in values for item in (option, value)]


def validate(
    home: Path,
    parent: Record,
    result: Record,
    position: int,
    values: tuple[str, ...],
    axis: str,
    unit_position: int,
    units: tuple[str, ...],
) -> None:
    from labmoor.execution import codec
    from labmoor.research import offline, records, workspace
    from labmoor.research import protocol as wire

    with offline.view(home) as db:
        original = records.plan(db, parent["id"])
    codec.sha(result["id"])
    expected = []
    for i, (value, unit) in enumerate(itertools.product(values, units), 1):
        settings = parent["settings"]
        argv = settings["argv"].copy()
        argv[position - 1], argv[unit_position - 1] = value, unit
        inputs = workspace.job(dict(settings, argv=argv), original["waiting_manifest"])
        identity = wire.h(
            "input",
            dict(
                inputs=inputs,
                environment=settings["environment"],
                references=settings["references"],
                gpu_count=settings["gpu_count"],
            ),
        )
        draft = result["rows"][i - 1]["draft"]
        codec.uuid(draft)
        expected.append(
            dict(
                index=i,
                value=value,
                unit=unit,
                argv=argv,
                input=identity,
                draft=draft,
                current=None,
                confirm=None,
                phase="PREVIEW",
                run=None,
                attempt=None,
            )
        )
    assert len({parent["id"], *(row["draft"] for row in expected)}) == 1 + len(expected)
    assert result == dict(
        id=result["id"],
        saved=False,
        parent=parent["id"],
        confirm=parent["confirm"],
        snapshot=parent["snapshot"],
        settings=parent["settings"],
        count=len(expected),
        rows=expected,
        position=position,
        values=list(values),
        axis=axis,
        unit_position=unit_position,
        units=list(units),
    )


def main() -> None:
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Run with python -I -B without optimization.")
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--source", action="store_true")
    mode.add_argument("--require-wheel", action="store_true")
    parser.add_argument("--dev24-wheel", type=Path)
    parser.add_argument("--dev24-sha256", help="trusted SHA-256 of the optional dev24 wheel")
    args = parser.parse_args()
    if (args.dev24_wheel is None) != (args.dev24_sha256 is None):
        parser.error("Provide --dev24-wheel and --dev24-sha256 together")
    if args.dev24_sha256 is not None and not re.fullmatch("[0-9a-fA-F]{64}", args.dev24_sha256):
        parser.error("Expected a 64-digit SHA-256 for --dev24-sha256")
    case = None
    try:
        package = OFFLINE["select"](args.require_wheel)
        from labmoor import __version__, transport

        current = Client(package, __version__, args.require_wheel)
        with (
            TemporaryDirectory(prefix="lm-matrix-") as tmp,
            patch.object(transport, "_run", side_effect=AssertionError),
        ):
            folder = Path(tmp).resolve()
            old = (
                previous(folder, args.dev24_wheel, args.dev24_sha256) if args.dev24_wheel else None
            )
            case = Case(folder, current, old)
            result = case.exercise()
    except Exception as exc:
        stage = case.stage if case else "package selection"
        frames = traceback.extract_tb(exc.__traceback__)
        line = next((t.lineno for t in reversed(frames) if t.filename == __file__), None)
        raise SystemExit(f"Research matrix check failed during {stage} (line {line})") from None
    print(json.dumps(dict(edition="source" if args.source else "wheel", dev24=bool(old), **result)))


if __name__ == "__main__":
    main()
