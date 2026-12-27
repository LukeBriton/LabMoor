"""Exercise signed measurement import in an isolated root using the current interpreter.

Use python -I -B tools/check-controller-series.py [--require-wheel]. No SSH, existing
controller, external datasets, providers or third-party test dependencies are needed.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import secrets
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "src"
ENTRY = "import sys;sys.path.insert(0,sys.argv.pop(1));from labmoor.cli import main;exit(main())"


def sha(data):
    return hashlib.sha256(data).hexdigest()


@contextmanager
def disposable(prefix):
    """An exited Windows service may briefly retain its synthetic working directory."""
    tmp = tempfile.TemporaryDirectory(prefix=prefix)
    path = Path(tmp.name).resolve(strict=True)
    original = path.stat()
    try:
        yield path
    finally:
        for attempt in range(6):
            try:
                tmp.cleanup()
                break
            except PermissionError as error:
                if (
                    os.name != "nt"
                    or attempt == 5
                    or getattr(error, "winerror", None) not in (5, 32)
                ):
                    raise
                time.sleep(0.02 * 2**attempt)
                current = path.lstat()
                if (
                    not os.path.samestat(original, current)
                    or not stat.S_ISDIR(current.st_mode)
                    or getattr(current, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    or path.resolve(strict=True) != path
                ):
                    raise


def app(wheel):
    if not wheel:
        sys.path.insert(0, str(SOURCE))
    import labmoor

    path = Path(labmoor.__file__).resolve()
    if wheel:
        dist = importlib.metadata.distribution("labmoor")
        assert dist.read_text("WHEEL") and dist.version == labmoor.__version__
        assert path == Path(dist.locate_file("labmoor/__init__.py")).resolve()
        assert path.is_relative_to(Path(sys.prefix).resolve()) and SOURCE not in path.parents
        return ["-m", "labmoor"]
    assert path == SOURCE / "labmoor" / "__init__.py"
    return ["-c", ENTRY, str(SOURCE)]


def fixture():
    # Exactly 1 MiB and 22 parts. Deliberate whitespace and mixed endings test provenance.
    rows = []
    for index in range(1024):
        segment, step = divmod(index, 512)
        row = dict(
            segment=segment,
            split="val" if segment else "train",
            step=step * 10,
            samples=step * 16,
            loss=(step % 41) / 100,
            accuracy=None if step % 2 else (step % 19) / 20,
        )
        suffix = b"" if index == 1023 else b"\n" if index % 2 else b"\r\n"
        rows.append(json.dumps(row).encode().ljust(1024 - len(suffix)) + suffix)
    assert len(b"".join(rows)) == 1024**2
    return rows


class Check:
    def __init__(self, entry, folder):
        self.entry = entry
        self.folder = folder
        self.home = folder / "离线核对 & CPU"
        self.env = {
            key: os.environ[key]
            for key in ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT")
            if key in os.environ
        }
        self.env.update(
            HOME=str(folder),
            USERPROFILE=str(folder),
            LOCALAPPDATA=str(folder),
            APPDATA=str(folder),
            TEMP=str(folder),
            TMP=str(folder),
            TMPDIR=str(folder),
            PATH=os.pathsep.join([str(Path(sys.executable).parent), os.defpath]),
        )
        self.stage = "setup"

    def call(self, action, *args, error=None):
        self.stage = action
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-X",
                "utf8",
                *self.entry,
                "controller",
                "--home",
                self.home,
                action,
                *map(str, args),
                "--json",
            ],
            cwd=self.folder,
            env=self.env,
            timeout=70,
            stdin=subprocess.DEVNULL,
            capture_output=True,
        )
        assert not result.stderr and 0 < len(result.stdout) < 131072
        assert b"private-input" not in result.stdout and b"private-copy" not in result.stdout
        payload = json.loads(result.stdout)
        if error is not None:
            assert result.returncode and not payload["ok"] and payload["error"]["code"] == error
        else:
            assert result.returncode == 0 and payload["ok"]
        return payload

    def control(self, command, item, **kwargs):
        return self.call(
            "series-" + command,
            "--series",
            item["id"],
            "--revision",
            item["revision"],
            "--request",
            secrets.token_hex(16),
            **kwargs,
        )

    def exercise(self):
        rows = fixture()
        data = b"".join(rows)
        path = self.folder / "private-input 资料 & 1.jsonl"
        path.write_bytes(data)
        chosen = ["--file", path, "--label", "重启边界", "--format", "jsonl"]
        preview = self.call("series-import", *chosen)["preview"]
        assert preview["size"] == len(data) and preview["sha256"] == sha(data)
        assert preview["summary"]["rows"] == 1024 and not self.home.exists()
        self.call("series-import", *chosen, "--accept", sha(data), error="INVALID_REQUEST")
        assert not self.home.exists()
        self.call("init")
        try:
            self.call("start")
            assert self.call("pause")["mode"] == "PAUSED"
            payload = [*chosen, "--accept", sha(data), "--request", secrets.token_hex(16)]
            start = self.call("series-import", *payload, "--max-parts", 1)
            item = start["series"]
            assert start["parts"] == 1 and item["received"] == 49152 and item["rows"] == 48
            assert self.call("series-import", *payload, "--max-parts", 1)["series"] == item
            select = ["--series", item["id"]]
            paused = self.control("pause", item)["series"]
            assert paused["state"] == "PAUSED"
            self.control("resume", item, error="SERIES_CONFLICT")
            self.call("restart")
            assert self.call("series-info", *select)["series"] == paused
            assert self.control("resume", paused)["series"]["state"] == "RECEIVING"
            changed = data.replace(b'"loss": 0.0,', b'"loss": 0.7,', 1)
            assert changed != data and len(changed) == len(data)
            path.write_bytes(changed)
            self.call("series-import", *select, *payload, error="SERIES_DIGEST")
            self.call(
                "series-import",
                *select,
                *chosen,
                "--accept",
                sha(changed),
                "--request",
                secrets.token_hex(16),
                error="SERIES_CHANGED",
            )
            path.write_bytes(data)
            resumed = self.call(
                "series-import",
                *select,
                *chosen,
                "--accept",
                sha(data),
                "--request",
                secrets.token_hex(16),
            )
            assert resumed["parts"] == 21 and resumed["series"]["state"] == "QUEUED"
            assert resumed["series"]["received"] == len(data)
            output = self.folder / "private-copy 副本.jsonl"
            save = ["series-export", *select, "--out", output]
            self.call(*save, error="SERIES_NOT_READY")
            assert not output.exists()
            self.cancel_partial(len(data), item["id"])
            assert self.call("resume")["mode"] == "RUNNING"
            deadline = time.monotonic() + 35
            while True:
                report = self.call("series-info", *select)
                if report["series"]["state"] == "READY":
                    break
                assert time.monotonic() < deadline
                time.sleep(0.15)
            assert (
                report["summary"] == preview["summary"] and len(report["series"]["receipt"]) == 64
            )
            page = self.call("series-data", *select, "--after", 510, "--limit", 4)
            assert page["next"] == 514 and len(page["items"]) == 4
            for index, point in enumerate(page["items"], start=510):
                assert point["index"] == point["line"] == index + 1
                assert point["offset"] == index * 1024 and point["length"] == 1024
                assert point["sha256"] == sha(rows[index]) and point["segment"] == index // 512
            curve = self.call(
                "series-curve", *select, "--segment", 1, "--split", "val", "--metric", "accuracy"
            )["curve"]
            assert curve["method"] == "minmax" and len(curve["samples"]) <= 200
            assert curve["n"] == curve["missing"] == 256
            assert curve["samples"][0]["step"] == 0 and curve["samples"][-1]["step"] == 5100
            saved = self.call(*save)
            assert saved["verified"] and saved["size"] == len(data) and saved["sha256"] == sha(data)
            self.call(*save, error="OUTPUT_EXISTS")
            assert output.read_bytes() == data
        finally:
            stage = self.stage
            if (self.home / "runtime.json").exists():
                assert self.call("stop")["service"] == "STOPPED"
            self.stage = stage

    def cancel_partial(self, ready_size, original):
        raw = b"step,split,loss\n" + b"".join(f"{i},val,0.2\n".encode() for i in range(6000))
        path = self.folder / "private-input 取消.csv"
        path.write_bytes(raw)
        item = self.call(
            "series-import",
            "--file",
            path,
            "--format",
            "csv",
            "--label",
            "保留证据",
            "--request",
            secrets.token_hex(16),
            "--accept",
            sha(raw),
            "--max-parts",
            1,
        )["series"]
        page = self.call("series-list", "--limit", 1)
        assert page["items"] == [item] and page["budget"]["reserved"] == len(raw) - item["received"]
        older = self.call("series-list", "--before", page["next"])
        assert older["next"] is None and older["items"][0]["id"] == original
        assert self.control("cancel", item)["series"]["state"] == "CANCELLED"
        budget = self.call("series-list")["budget"]
        assert budget["reserved"] == 0 and budget["used"] == ready_size + item["received"]


def main():
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Run with python -I -B without optimization.")
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--require-wheel", action="store_true")
    args = parser.parse_args()
    case = None
    try:
        entry = app(args.require_wheel)
        with disposable("lm-series-") as tmp:
            case = Check(entry, tmp)
            case.exercise()
    except Exception:
        stage = case.stage if case else "installation"
        raise SystemExit(f"Measurement check failed during {stage}") from None
    source = "wheel" if args.require_wheel else "source"
    print(
        f"{source}: 1 MiB in 22 parts, restart, cursor, cancellation, rows, curve and export passed"
    )


if __name__ == "__main__":
    main()
