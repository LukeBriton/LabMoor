"""Verify an isolated, bound workbench installation. Never initialize a controller."""

from __future__ import annotations

import io
import os
import re
import sys
import zipfile
from importlib import metadata
from pathlib import Path

from . import __version__, capabilities
from .execution import bundle, codec
from .private import Record, decode, local_file, require
from .research import compatibility, deployment, onboarding
from .research import protocol as wire
from .snapshot import policy

RESEARCH_MANAGER = "research-maintenance-1"
LIMIT = 16 * 1024**2
RUNNERS = (
    (34612, "8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad"),
    (57461, "aa97ea674d6d898e044fb789c057af5ea2e72a1e680a3b431fdf416abfc82604"),
    (122037, "98aa2571ad5a9acc7db073c0e70048e92b193968f031f05d5cedbd4d8f346547"),
    (122095, "528bf4659fd535300448768fc42a57aae10ec27924888f54fe6ba5cc351ded7e"),
    (123737, "1e5b2924cc9cbe518a9c86bc1b2295fbd481d762bae535aa6499593da8a146cf"),
    (125403, "405fe7cd8fe79c846361fc0926c6fd5393b44a0c73846ed5dfdebf0defa986fc"),
    (126246, "a5f0e38501b208e043401ff5330692183b25a9291f16ddb524d31c70e20e6255"),
    (9030, "1f4eeb58bdb26811675efb91c22948cea2e259d8c680a15905fce434ac201f1b"),
)


def frozen() -> None:
    outputs = (
        bundle.archive(),
        bundle.archive(snapshot=True),
        deployment.archive(deployment.LEGACY),
        deployment.archive(deployment.MULTICORE),
        deployment.archive(wire.SHARING),
        deployment.archive(wire.DUAL),
        deployment.archive(),
        deployment.command().encode(),
    )
    actual = tuple((len(data), policy.hash_bytes(data)) for data in outputs)
    require(actual == RUNNERS, "RECOVERY_FILES_CHANGED", 5)


def package(app: Path, wheel: str, checksum: str) -> None:
    codec.sha(checksum)
    require(
        sys.flags.isolated
        and sys.flags.dont_write_bytecode
        and sys.prefix != sys.base_prefix
        and app == Path(sys.prefix).absolute(),
        "WRONG_INTERPRETER",
        3,
    )
    base = Path(__file__).absolute().parents[1]
    require(
        base.is_relative_to(app)
        and wheel == f"labmoor-{__version__}-py3-none-any.whl"
        and metadata.version("labmoor") == __version__
        and [d.metadata["Name"].lower() for d in metadata.distributions()] == ["labmoor"],
        "PACKAGE_CONFLICT",
        3,
    )
    raw = policy.stable(app / "wheels" / wheel, LIMIT)
    require(policy.hash_bytes(raw) == checksum, "WHEEL_CHANGED", 5)
    examples = onboarding.read()
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        names = archive.namelist()
        require(
            "labmoor/workbench/static/index.html" in names and len(names) == len(set(names)),
            "INSTALLED_FILES_INVALID",
            5,
        )
        for name in names:
            if name.startswith("labmoor/") and not name.endswith("/"):
                require(".." not in Path(name).parts, "UNSAFE_PATH", 3)
                require(
                    policy.stable(base / name, LIMIT) == archive.read(name),
                    "INSTALLED_FILES_INVALID",
                    5,
                )
        for key in onboarding.EXAMPLES:
            path = f"labmoor-{__version__}.data/data/share/labmoor/research/{key}"
            require(examples[key] == archive.read(path), "EXAMPLE_CHANGED", 5)
    frozen()


def binding(app: Path, pin: str) -> Record:
    codec.sha(pin)
    raw = policy.stable(app / "controller.local.json", 65536)
    require(policy.hash_bytes(raw) == pin, "BINDING_CHANGED", 3)
    link = decode(raw)
    fields = "format version home controller wheel sha256 launcher entry"
    managed = link.get("format") in ("local-3", "local-cpu-2")
    codec.fields(link, fields + (" manager" if managed else ""))
    require(
        link["format"] in ("local-2", "local-3", "local-cpu-1", "local-cpu-2")
        and link["version"] == __version__,
        "APP_VERSION",
        3,
    )
    path = link["home"]
    require(isinstance(path, str) and path.isprintable(), "INVALID_ROOT", 3)
    root = local_file(Path(path))
    require(root.is_absolute() and ".." not in root.parts, "INVALID_ROOT", 3)
    if os.name == "nt":
        require(
            not any(re.search(r'[:*?"<>|]|[. ]$', p) for p in root.parts[1:]), "INVALID_ROOT", 3
        )
    launcher = app / ("Open-LabMoor.cmd" if os.name == "nt" else "Open-LabMoor")
    entry = policy.stable(app / "workbench.py", 65536).replace(pin.encode(), b"PIN_SHA", 1)
    require(
        policy.hash_bytes(policy.stable(launcher, 65536)) == link["launcher"]
        and policy.hash_bytes(entry) == link["entry"],
        "LAUNCHER_CHANGED",
        3,
    )
    if managed:
        path = app / ("Manage-LabMoor.cmd" if os.name == "nt" else "Manage-LabMoor")
        require(
            policy.hash_bytes(policy.stable(path, 65536)) == link["manager"], "LAUNCHER_CHANGED", 3
        )
    return link


def audit(app: Path, pin: str) -> tuple[Path, Record, Record, Record | None]:
    """Return internal binding and verified launch state separately from the public summary."""
    app = local_file(app).absolute()
    link = binding(app, pin)
    package(app, link["wheel"], link["sha256"])
    home = Path(link["home"])
    if link["format"] in ("local-cpu-1", "local-cpu-2"):
        from .controller import API, TARGET, identity, store

        root = identity.load(home)
        require(root.id == link["controller"], "CONTROLLER_CHANGED", 3)
        local = store.offline(root, reviewed=True)
        report = dict(
            ok=True,
            version=__version__,
            edition=capabilities.edition(),
            api=API,
            build=identity.build(),
            target=TARGET,
            wheel_sha256=link["sha256"],
            controller_tag=root.id[:16],
            runs=sum(local["counts"].values()),
            schema=local["schema"],
            migration=False,
            network=False,
        )
        return home, report, link, local
    facts = compatibility.review(home)
    require(facts["controller"] == link["controller"], "CONTROLLER_CHANGED", 3)
    report = dict(
        ok=True,
        version=__version__,
        edition=capabilities.edition(),
        runners=capabilities.local()["runners"],
        wheel_sha256=link["sha256"],
        controller_tag=facts["controller"][:16],
        runs=facts["runs"],
        deployments=facts["deployments"],
        schema=facts["schema"],
        migration=False,
        network=False,
    )
    return home, report, link, None


def _research(app: Path, pin: str) -> tuple[Path, str]:
    """Verify the installation and ledger identity without taking a live server's lock."""
    app = local_file(app).absolute()
    link = binding(app, pin)
    require(link["format"] in ("local-2", "local-3"), "CONTROLLER_BUSY", 3)
    package(app, link["wheel"], link["sha256"])
    home = Path(link["home"])
    require(compatibility.identity(home) == link["controller"], "CONTROLLER_CHANGED", 3)
    return home, link["controller"]


def revisit(app: Path, pin: str) -> None:
    """Return to a busy research installation without authorizing any new startup."""
    home, controller = _research(app, pin)
    from .workbench import managed

    managed.return_to_running(home, expected=controller)


def background(app: Path, pin: str, action: str, *, browser: bool) -> Record:
    """Run one explicit action against the original bound research controller."""
    home, controller = _research(app, pin)
    from .workbench import managed

    return managed.run(home, action, browser=browser, expected=controller)


def manage(app: Path, pin: str) -> None:
    """Only a bound research manager may enter the live maintenance view."""
    app = local_file(app).absolute()
    link = binding(app, pin)
    require(link["format"] == "local-3", "INCOMPATIBLE", 3)
    from .workbench import desktop, maintenance

    desktop.run(maintenance.Center(app, pin))


def check(app: Path, pin: str) -> tuple[Path, Record]:
    home, report, _, _ = audit(app, pin)
    return home, report
