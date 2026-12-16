"""Remote Linux helper and atomic receipt store. No network or installation code."""

import base64
import hashlib
import os
import secrets
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, BinaryIO

from ..private import Problem, Record, decode, encode, read, require
from .codec import (
    ERRORS,
    FRAME_LIMIT,
    RUNNER,
    fingerprint,
    frame,
    identifier,
    now,
    parse,
    reference,
    sha,
    uuid,
    validate_request,
    validate_submission,
)
from .evidence import event, replay

ROOT = ".labmoor-runner-v1"


def uid() -> int:
    if sys.platform != "linux":
        raise Problem("UNSUPPORTED_RUNTIME", 5)
    return os.getuid()


def boot() -> str:
    value = Path("/proc/sys/kernel/random/boot_id").read_text("ascii").strip()
    uuid(value)
    return value


def process(pid: int, *, parent: int | None = None, running: bool = True) -> Record:
    proc = Path("/proc") / str(pid)
    fields = (proc / "stat").read_bytes().rsplit(b") ", 1)[1].split()
    owner = proc.stat().st_uid
    require(
        owner == uid()
        and (parent is None or int(fields[1]) == parent)
        and (not running or fields[0] not in (b"Z", b"X"))
        and int(fields[19]) > 0,
        "IDENTITY_MISMATCH",
        5,
    )
    return dict(pid=pid, start=int(fields[19]), uid=owner)


def matches(saved: Record, parent: int | None = None) -> bool:
    try:
        return process(saved["pid"], parent=parent) == saved
    except (Problem, OSError, IndexError, ValueError):
        return False


def private(path: Path, *, directory: bool = False) -> None:
    st = path.lstat()
    kind = stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode) and st.st_nlink == 1
    require(kind and st.st_uid == uid() and not st.st_mode & 0o077, "IDENTITY_MISMATCH", 5)


def checked_file(path: Path, *, binary: bool) -> str:
    st = path.lstat()
    require(
        stat.S_ISREG(st.st_mode)
        and st.st_size <= 128 * 1024 * 1024
        and st.st_uid in (0, uid())
        and not st.st_mode & 0o6022
        and (not binary or os.access(path, os.X_OK)),
        "INPUT_CHANGED",
        5,
    )
    with path.open("rb") as stream:
        if binary:
            require(stream.read(4) == b"\x7fELF", "INPUT_CHANGED", 5)
            stream.seek(0)
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(sub: Record) -> Record:
    s = sub["spec"]
    require(s["uid"] == uid(), "IDENTITY_MISMATCH", 5)
    try:
        for name in ("cwd", "executable", "entry"):
            if s[name]:
                path = Path(s[name])
                require(path.resolve(strict=True) == path, "INPUT_CHANGED", 5)
                directories = [path, *path.parents] if name == "cwd" else path.parents
                for directory in directories:
                    st = directory.stat()
                    require(
                        st.st_uid in (0, uid())
                        and (
                            not st.st_mode & 0o022
                            or (directory != path and st.st_mode & stat.S_ISVTX)
                        ),
                        "INPUT_CHANGED",
                        5,
                    )
        require(Path(s["cwd"]).is_dir(), "INPUT_CHANGED", 5)
        exe = checked_file(Path(s["executable"]), binary=True)
        entry = checked_file(Path(s["entry"]), binary=False) if s["entry"] else ""
        require(exe == s["executable_sha256"] and entry == s["entry_sha256"], "INPUT_CHANGED", 5)
    except (OSError, RuntimeError) as exc:
        raise Problem("INPUT_CHANGED", 5) from exc
    require(now() < sub["expires_at"], "APPROVAL_EXPIRED", 3)
    return dict(uid=uid(), executable_sha256=exe, entry_sha256=entry, boot=boot())


def sync(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Receipt:
    def __init__(self, folder: Path, sub: Record, claim: str, events: list[Record]):
        self.folder = folder
        self.sub = sub
        self.claim = claim
        self.events = events

    @classmethod
    def load(cls, folder: Path) -> "Receipt":
        path = folder / "receipt.json"
        require(path.exists(), "MISSING_RECEIPT", 5)
        private(folder, directory=True)
        private(path)
        try:
            raw = read(path, FRAME_LIMIT)
            d = decode(raw)
            require(
                set(d) == {"submission", "claim", "events"} and raw == encode(d),
                "INVALID_RECEIPT",
                5,
            )
            validate_submission(d["submission"])
            sha(d["claim"])
            require(folder.name == d["submission"]["attempt_id"], "INVALID_RECEIPT", 5)
            replay(d["submission"], d["events"])
            return cls(folder, d["submission"], d["claim"], d["events"])
        except (Problem, ValueError, TypeError, KeyError) as exc:
            raise Problem("INVALID_RECEIPT", 5) from exc

    def append(self, kind: str, **payload: Any) -> None:
        events = [*self.events, event(self.sub, self.events, kind, **payload)]
        replay(self.sub, events)
        raw = encode(dict(submission=self.sub, claim=self.claim, events=events))
        require(len(raw) <= FRAME_LIMIT, "PERSISTENCE", 5)
        with tempfile.NamedTemporaryFile(dir=self.folder, delete=False) as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(stream.name, self.folder / "receipt.json")
        sync(self.folder)
        self.events = events

    def pending(self) -> bool:
        marker = self.folder / "cancel"
        if not marker.exists():
            return False
        private(marker)
        return True

    def status(self, op: str, data: Record) -> Record:
        require(reference(data) == reference(self.sub), "CONFLICT", 5)
        facts = replay(self.sub, self.events)
        current = boot()
        live = bool(
            facts["execution"] in ("STARTING", "RUNNING")
            and current == facts["boot"]
            and facts["supervisor"]
            and matches(facts["supervisor"])
            and (not facts["child"] or matches(facts["child"], facts["supervisor"]["pid"]))
        )
        if op == "cancel":
            require(
                live and facts["execution"] == "RUNNING",
                "IDENTITY_MISMATCH",
                5,
            )
            try:
                with (self.folder / "cancel").open("xb") as marker:
                    os.fsync(marker.fileno())
                sync(self.folder)
            except FileExistsError:
                pass
        result: Record = dict(
            events=self.events, boot=current, live=live, cancel_pending=self.pending()
        )
        if op == "logs":
            path = self.folder / data["stream"]
            require(path.exists(), "LOG_UNAVAILABLE", 5)
            private(path)
            with path.open("rb") as stream:
                stream.seek(data["offset"])
                raw = stream.read(data["limit"])
            result["log"] = dict(
                stream=data["stream"], offset=data["offset"], base64=base64.b64encode(raw).decode()
            )
        return result


def launch(receipt: Receipt, secret: str) -> None:
    subprocess.Popen(
        [sys.executable, "-I", "-S", "-B", sys.argv[0], "supervise", receipt.folder.name],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env={
            "HOME": str(receipt.folder.parent.parent),
            "LABMOOR_CLAIM": secret,
            "LC_ALL": "C.UTF-8",
        },
        close_fds=True,
        start_new_session=True,
        cwd="/",
    )


def submit(folder: Path, sub: Record) -> Receipt:
    if folder.exists():
        return Receipt.load(folder)
    actual = verify(sub)
    try:
        folder.mkdir(mode=0o700)
    except FileExistsError:
        return Receipt.load(folder)
    sync(folder.parent)
    secret = secrets.token_hex(32)
    receipt = Receipt(folder, sub, fingerprint("claim", secret), [])
    receipt.append("accepted", **actual)
    try:
        launch(receipt, secret)
    except OSError:
        receipt.append("launch_error", reason="SUPERVISOR_LAUNCH")
    return receipt


def dispatch(root: Path, digest: str, op: str, data: Record) -> Record:
    validate_request(op, data)
    private(root, directory=True)
    if op == "hello":
        process(os.getpid())
        return dict(version=RUNNER, runner=digest, uid=uid(), boot=boot())
    folder = root / data["attempt_id"]
    if op == "submit":
        require(digest == data["runner"], "INCOMPATIBLE", 5)
        receipt = submit(folder, data)
    else:
        receipt = Receipt.load(folder)
    require(
        receipt.sub["runner"] == digest and receipt.sub["spec"]["uid"] == uid(),
        "IDENTITY_MISMATCH",
        5,
    )
    return receipt.status(op, data)


def serve(root: Path, digest: str, stream: BinaryIO) -> bytes:
    request_id, op = identifier(), "hello"
    try:
        request = parse(stream.read(FRAME_LIMIT + 1))
        request_id, op = request["request_id"], request["operation"]
        result = dispatch(root, digest, op, request["payload"])
        return frame(request_id, op, result, reply=True)
    except Problem as exc:
        code = exc.code if exc.code in ERRORS else "UNKNOWN"
    except OSError:
        code = "PERSISTENCE"
    except (KeyError, ValueError, TypeError, IndexError):
        code = "INVALID_MESSAGE"
    return frame(request_id, op, {}, reply=True, error=code)


def main() -> None:
    from .supervisor import supervise

    os.umask(0o077)
    root = Path.home() / ROOT
    archive = Path(sys.argv[0])
    require(uid() != 0 and root.resolve(strict=True) == root, "UNSUPPORTED_RUNTIME", 5)
    private(root, directory=True)
    private(archive)
    digest = hashlib.sha256(read(archive, 262144)).hexdigest()
    require(archive == root / (digest + ".pyz"), "INCOMPATIBLE", 5)
    if len(sys.argv) == 3 and sys.argv[1] == "supervise":
        uuid(sys.argv[2])
        receipt = Receipt.load(root / sys.argv[2])
        require(receipt.sub["runner"] == digest, "INCOMPATIBLE", 5)
        supervise(receipt, os.environ.pop("LABMOOR_CLAIM"))
    elif len(sys.argv) == 1:
        sys.stdout.buffer.write(serve(root, digest, sys.stdin.buffer))
    else:
        raise SystemExit(2)
