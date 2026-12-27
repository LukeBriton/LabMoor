"""Operator-only ceilings. No file, network, or policy changes at import or on read."""

from __future__ import annotations

import re
import time
from contextlib import closing
from pathlib import Path
from typing import NamedTuple

from .execution import codec, ledger
from .private import Record, decode, digest, encode, local_file, require, write
from .research import access, compatibility
from .research import protocol as wire
from .snapshot import policy

FILE = "operator-limits.json"
FORMAT = "operator-limits-1"
MIB = 1024**2


class Option(NamedTuple):
    group: str
    title: str
    minimum: int
    default: int
    maximum: int


JOB = "作业资源"
DIR = "目录与输入"
MCP = "受托 CPU 试验"
LOCAL = "本机并发"
SEARCH = "自动搜索"
GRANT = "本机 MCP"

RESEARCH = {
    "memory_mib": Option(JOB, "主机内存 · MiB", 64, 65536, wire.MEMORY_MAX),
    "cpu": Option(JOB, "CPU · 核", 1, wire.CPU_MAX, wire.CPU_MAX),
    "gpu_count": Option(JOB, "同机显卡 · 张，0 仅 CPU", 0, wire.GPU_MAX, wire.GPU_MAX),
    "gpu_utilization": Option(JOB, "无本机预留的利用率上限 · %", 0, 80, 100),
    "shared_utilization": Option(JOB, "已核实本机共享的利用率上限 · %", 0, 100, 100),
    "min_free_mib": Option(JOB, "每卡显存预算 · MiB", 1, 2**32, 2**32),
    "seconds": Option(JOB, "时限 · 秒，0 不限", 0, 0, wire.SECONDS_MAX),
    "log_mib": Option(JOB, "每路日志 · MiB", 1, 64, wire.STREAM // MIB),
    "artifact_mib": Option(JOB, "结果文件合计 · MiB", 1, 16, wire.ARTIFACT // MIB),
    "resources": Option(DIR, "每台模型与数据集目录合计", 1, 64, 256),
    "environments": Option(DIR, "每台解释器环境", 1, 4, 32),
    "references": Option(DIR, "每次引用目录数", 0, 8, wire.REFERENCE_MAX),
    "study_trials": Option(MCP, "每次授权试验数", 1, 4, 8),
    "study_cpu": Option(MCP, "每项 CPU · 核", 1, 4, 64),
    "study_memory_mib": Option(MCP, "每项主机内存 · MiB", 64, 8192, wire.MEMORY_MAX),
    "study_seconds": Option(MCP, "每项时限 · 秒", 1, 600, 1699),
    "study_minutes": Option(MCP, "授权有效期 · 分钟", 5, 30, 30),
}
CPU = {
    "workers": Option(LOCAL, "同时运行数 · 0 沿用建库值", 0, 0, 16),
    "project_workers": Option(LOCAL, "每个项目同时运行数", 1, 16, 16),
    "race_active": Option(SEARCH, "同时开放的搜索", 1, 4, 4),
    "race_trials": Option(SEARCH, "每次搜索累计训练数", 1, 28, 28),
    "race_work": Option(SEARCH, "每次搜索累计 epoch", 1, 5600, 5600),
    "grant_seconds": Option(GRANT, "新授权有效期 · 秒", 60, 86400, 86400),
    "grant_drafts": Option(GRANT, "每份授权可起草数", 0, 64, 64),
}


def defaults(cpu: bool = False) -> dict[str, int]:
    return {k: v.default for k, v in (CPU if cpu else RESEARCH).items()}


def _binding(home: Path, cpu: bool) -> str:
    if cpu:
        from .controller import identity

        return identity.load(home).id
    require(not _present(home / "controller.json"), "INCOMPATIBLE", 3)
    return compatibility.identity(home)


def _valid(values: Record, cpu: bool) -> dict[str, int]:
    options = CPU if cpu else RESEARCH
    require(type(values) is dict and values.keys() == options.keys(), "INVALID_LIMITS", 3)
    for key, opt in options.items():
        number = values[key]
        require(
            type(number) is int and opt.minimum <= number <= opt.maximum,
            "INVALID_LIMIT_" + key.upper(),
            3,
        )
    return dict(values)


def _present(path: Path) -> bool:
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def _snapshot(home: Path, cpu: bool) -> Record:
    expected = dict(
        format=FORMAT,
        controller=_binding(home, cpu),
        operator=ledger.actor(),
        target="local-cpu" if cpu else "research",
    )
    path = home / FILE
    if not _present(path):
        return dict(**expected, generation=0, values=defaults(cpu))
    policy.tree(home)
    raw = policy.stable(path, 16384)
    data = decode(raw, "INVALID_LIMITS")
    revision = data.get("generation")
    require(type(revision) is int and 0 < revision <= 2**53 - 1, "INVALID_LIMITS", 3)
    values = _valid(data.get("values", {}), cpu)
    record = dict(**expected, generation=revision, values=values)
    require(raw == encode(dict(**record, checksum=digest(record))), "LIMITS_CHANGED", 3)
    return record


def current(home: Path, *, cpu: bool = False) -> dict[str, int]:
    home = local_file(home).absolute()
    if not _present(home / FILE):
        return defaults(cpu)
    return dict(_snapshot(home, cpu)["values"])


def review(
    home: Path,
    changes: Record,
    *,
    reset: bool = False,
    confirm: str | None = None,
    expected: str | None = None,
) -> Record:
    home = local_file(home).absolute()
    require(type(changes) is dict and not (reset and changes), "INVALID_LIMITS")
    cpu = _present(home / "controller.json")
    if cpu:
        from .controller import identity

        root = identity.load(home)
        initial = root.capacity
    else:
        compatibility.identity(home)
        initial = None

    def prepare() -> Record:
        snapshot = _snapshot(home, cpu)
        base = digest(snapshot)
        require(expected is None or expected == base, "LIMITS_CHANGED", 3)
        old = snapshot["values"]
        values = _valid(defaults(cpu) if reset else {**old, **changes}, cpu)
        delta = {k: dict(before=old[k], after=v) for k, v in values.items() if v != old[k]}
        now = int(time.time())
        at = now
        if confirm is not None:
            require(re.fullmatch(r"[0-9]{10}\.[0-9a-f]{64}", confirm), "REVIEW_REQUIRED", 3)
            at = int(confirm[:10])
            require(at <= now < at + 300, "REVIEW_EXPIRED", 3)
        stamp = f"{at}." + digest([FORMAT, at, base, values])
        out = dict(
            target=snapshot["target"],
            controller_tag=snapshot["controller"][:16],
            generation=snapshot["generation"],
            base=base,
            initial_workers=initial,
            values=values,
            changes=delta,
            saved=False,
        )
        if confirm is not None:
            require(delta and confirm == stamp, "REVIEW_REQUIRED", 3)
            if cpu and values["grant_drafts"] > old["grant_drafts"]:
                from .controller import store

                with closing(store.connect(root.db, readonly=True)) as db:
                    live = db.execute(
                        "SELECT 1 FROM grants WHERE role IN ('prepare','execute') "
                        "AND revoked IS NULL AND expires>? LIMIT 1",
                        (codec.now(),),
                    ).fetchone()
                    require(live is None, "ACTIVE_DRAFT_GRANT", 3)
            next_record = dict(snapshot, generation=snapshot["generation"] + 1, values=values)
            require(next_record["generation"] <= 2**53 - 1, "INVALID_LIMITS")
            require(_snapshot(home, cpu) == snapshot, "LIMITS_CHANGED", 3)
            write(home / FILE, dict(**next_record, checksum=digest(next_record)))
            require(_snapshot(home, cpu) == next_record, "LIMITS_CHANGED", 3)
            out.update(saved=True, base=digest(next_record), generation=next_record["generation"])
        elif delta:
            out.update(confirm=stamp)
        return out

    if confirm is None:
        return prepare()
    # CPU authority holds writer for its entire lifetime. Research takes it per operation.
    with access.writer(home):
        return prepare()


def check_job(home: Path, settings: Record) -> None:
    caps = current(home)
    for key in ("cpu", "memory_mib", "gpu_count", "min_free_mib"):
        require(settings[key] <= caps[key], "LIMIT_" + key.upper(), 3)
    require(not caps["seconds"] or 0 < settings["seconds"] <= caps["seconds"], "LIMIT_SECONDS", 3)
    require(settings["log_bytes"] <= caps["log_mib"] * MIB, "LIMIT_LOG_MIB", 3)
    require(settings["artifact_bytes"] <= caps["artifact_mib"] * MIB, "LIMIT_ARTIFACT_MIB", 3)
    require(len(settings["references"]) <= caps["references"], "INVALID_RESOURCES", 3)


def check_directories(home: Path, target: Record) -> None:
    caps = current(home)
    require(len(target["resources"]) <= caps["resources"], "RESOURCE_DIRECTORY_LIMIT", 3)
    require(len(target["environments"]) <= caps["environments"], "ENVIRONMENT_DIRECTORY_LIMIT", 3)


def execute(home: Path, edits: list[str], reset: bool, confirm: str | None, edit: bool) -> Record:
    if edit:
        require(not (edits or reset or confirm), "INVALID_LIMITS")
        from .limits_window import open_editor

        return open_editor(home)
    changes: Record = {}
    for pair in edits:
        name, _, text = pair.partition("=")
        require(
            name not in changes and re.fullmatch(r"(0|[1-9][0-9]{0,15})", text), "INVALID_LIMITS"
        )
        changes[name] = int(text)
    result = review(home, changes, reset=reset, confirm=confirm)
    result["bounds"] = {
        key: dict(minimum=v.minimum, default=v.default, maximum=v.maximum)
        for key, v in (CPU if result["target"] == "local-cpu" else RESEARCH).items()
    }
    return result
