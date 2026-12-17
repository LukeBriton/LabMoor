"""Reproducible Runner-only archive and a fixed, read-only bootstrap."""

import hashlib
import io
import shlex
import zipfile
from pathlib import Path

from ..private import Record, local_file, require
from ..snapshot.policy import VERSION
from .codec import RUNNER, sha

MODULES = ("__init__", "codec", "evidence", "runtime", "supervisor")
BOOTSTRAP = """import hashlib,os,stat,sys
from pathlib import Path
if sys.platform!='linux' or sys.version_info<(3,11) or not os.getuid():
    sys.exit(2)
root=Path.home()/'.labmoor-runner-v1'
digest=sys.argv[1]
archive=root/(digest+'.pyz')
if root.resolve(strict=True)!=root:
    sys.exit(3)
for path in (root,archive):
    st=path.lstat()
    if st.st_uid!=os.getuid() or st.st_mode&0o077:
        sys.exit(3)
if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_size>262144:
    sys.exit(3)
if hashlib.sha256(archive.read_bytes()).hexdigest()!=digest:
    sys.exit(4)
os.execv(sys.executable,[sys.executable,'-I','-S','-B',str(archive)])
"""
INSTALL = """import hashlib,os,stat,sys
from pathlib import Path
if sys.platform!='linux' or sys.version_info<(3,11) or not os.getuid():
    sys.exit(2)
digest=sys.argv[1]
data=sys.stdin.buffer.read(262145)
if len(data)>262144 or hashlib.sha256(data).hexdigest()!=digest:
    sys.exit(4)
os.umask(0o077)
home=Path.home()
if home.resolve(strict=True)!=home or home.stat().st_uid!=os.getuid() or home.stat().st_mode&0o022:
    sys.exit(3)
root=home/'.labmoor-runner-v1'
root.mkdir(mode=0o700,exist_ok=True)
st=root.lstat()
if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077:
    sys.exit(3)
with (root/(digest+'.pyz')).open('xb') as stream:
    stream.write(data)
    stream.flush()
    os.fsync(stream.fileno())
for folder in (root,home):
    fd=os.open(folder,os.O_RDONLY)
    os.fsync(fd)
    os.close(fd)
print(digest)
"""


def command(digest: str) -> str:
    sha(digest)
    return "exec /usr/bin/python3 -I -S -B -c " + shlex.quote(BOOTSTRAP) + " " + digest


def installation(*, snapshot: bool = False) -> tuple[str, bytes]:
    """Prepare only. No deployment transport or implicit installation on any RPC."""
    data = archive(snapshot=snapshot)
    digest = hashlib.sha256(data).hexdigest()
    return "exec /usr/bin/python3 -I -S -B -c " + shlex.quote(INSTALL) + " " + digest, data


def archive(*, snapshot: bool = False) -> bytes:
    folder = Path(__file__).parent
    files = {
        "__main__.py": "from labmoor.execution.runtime import main\nmain()\n",
        "labmoor/__init__.py": "",
        "labmoor/private.py": (folder.parent / "private.py").read_text(encoding="utf8"),
    }
    for name in MODULES:
        files["labmoor/execution/" + name + ".py"] = (folder / (name + ".py")).read_text(
            encoding="utf8"
        )
    if snapshot:
        files["__main__.py"] = "from labmoor.snapshot.worker import main\nmain()\n"
        for name in ("__init__", "policy", "wire", "worker"):
            path = folder.parent / "snapshot" / (name + ".py")
            files["labmoor/snapshot/" + name + ".py"] = path.read_text(encoding="utf8")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, body in files.items():
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o600 << 16
            z.writestr(info, body.encode())
    require(out.tell() <= 262144, "BUNDLE_LIMIT", 5)
    return out.getvalue()


def build(directory: Path | None = None, *, snapshot: bool = False) -> Record:
    data = archive(snapshot=snapshot)
    digest = hashlib.sha256(data).hexdigest()
    if directory is not None:
        with (local_file(directory) / (digest + ".pyz")).open("xb") as stream:
            stream.write(data)
    return dict(
        version=VERSION if snapshot else RUNNER,
        runner=digest,
        bytes=len(data),
        saved=directory is not None,
    )
