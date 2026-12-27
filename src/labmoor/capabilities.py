"""Public local capabilities. No inventory, credentials or experiment values."""

from __future__ import annotations

from functools import lru_cache
from importlib import metadata
from pathlib import Path

from . import __version__
from .execution import codec, layout, ledger
from .private import Problem, Record, digest, require
from .research import (
    access,
    argument_review,
    compatibility,
    deployment,
    object_reader,
    object_transfer,
    offline,
    protocol,
    records,
    recovery,
    refusals,
    report_library,
    report_series,
    storage_budget,
)
from .snapshot import policy


@lru_cache(maxsize=1)
def edition() -> str:
    """Source trees (including editable installs) are never labeled as a qualified build."""
    base = Path(__file__).absolute().parents[1]
    for dist in metadata.distributions(name="labmoor", path=[str(base)]):
        if dist.version == __version__ and dist.read_text("WHEEL"):
            return "candidate"
    return "development"


def catalog() -> Record:
    """Describe available tool contracts, independent of the current client's grants."""
    from .agent import menus, stdio, study, study_tools, tools

    full = dict(hosts=True, projects=True, runs=True, logs=True, metrics=True, prepare=True)
    definitions = {
        "brief": tools.definitions(True),
        "live": menus.definitions(dict(full, request=True)),
        "study": study_tools.menu(study.MAX_TRIALS),
    }
    return dict(
        protocols=[stdio.MODERN, *stdio.LEGACY],
        tools={mode: [item["name"] for item in items] for mode, items in definitions.items()},
        typed_contract=digest(
            {
                item["name"]: [item["inputSchema"], item["outputSchema"]]
                for items in definitions.values()
                for item in items
            }
        ),
        grant_required=True,
    )


def local(home: Path | None = None) -> Record:
    """The controller and the served browser bundle ship in the same package."""
    from . import operator_limits

    caps = operator_limits.current(home) if home is not None else operator_limits.defaults()
    return dict(
        package=__version__,
        edition=edition(),
        controller=__version__,
        workbench=__version__,
        cli_schema=1,
        ledger_schema=layout.VERSION,
        automatic_migration=False,
        runners=[codec.RUNNER, policy.VERSION, *deployment.CPU_LIMITS],
        research=dict(
            protocol=3,
            offline_recovery=recovery.FORMAT,
            report_library=report_library.FORMAT,
            report_series=report_series.FORMAT,
            desktop="research-maintenance-1",
            background="research-workbench-1",
            argument_review=argument_review.FORMAT,
            resource_directories_per_host=caps["resources"],
            references_per_experiment=caps["references"],
            limits=caps,
            memory_by_runner=dict(deployment.MEMORY_LIMITS),
            max_memory_mib=protocol.MEMORY_MAX,
            capabilities=list(protocol.CAPABILITIES),
            cpu_by_runner=dict(deployment.CPU_LIMITS),
            max_cpu=protocol.CPU_MAX,
            gpu_per_run=protocol.GPU_MAX,
            gpu_by_runner=dict(deployment.GPU_LIMITS),
            gpu_jobs_per_host=None,
            gpu_jobs_total=None,
            storage_policy=storage_budget.KIND,
            default_storage_bytes=access.MAX_STORAGE,
            reconciliation=dict(
                read=[refusals.LEGACY, refusals.FORMAT, refusals.ABSENCE],
                write=[refusals.FORMAT, refusals.ABSENCE],
            ),
            max_seconds=protocol.RUN_LIMIT,
            seconds_by_runner=dict(deployment.TIME_LIMITS),
            unlimited_seconds=0,
            max_gpu_utilization=protocol.GPU_UTIL_MAX,
            max_shared_gpu_utilization=protocol.SHARED_GPU_UTIL_MAX,
            source_bytes=protocol.SOURCE,
            log_stream_bytes=protocol.STREAM,
            artifact_bytes=protocol.ARTIFACT,
            read_bytes=protocol.CHUNK,
            object_protocol=object_reader.VERSION,
            object_bytes=object_reader.LIMIT,
            range_bytes=object_reader.RANGE,
            ranges_per_review=object_transfer.ROUNDS,
        ),
    )


def snapshot(home: Path) -> Record:
    """Take one read snapshot without claiming a workbench or writer lock."""
    try:
        identity = compatibility.identity(home)
        compatibility.standalone(home)
        with offline.view(home) as db:
            layout.writable(db, ledger.actor(), preflight=True)
            held = uncertain = 0
            keys = records.keys(db)
            for run in keys:
                _, entry = records.load(db, run)
                held += entry["phase"] in records.HELD
                uncertain += entry["phase"] in ("IN_FLIGHT", "AMBIGUOUS")
            require(compatibility.identity(home) == identity, "CONTROLLER_CHANGED", 3)
            return dict(
                at=codec.now(),
                controller_tag=identity[:16],
                schema=layout.VERSION,
                runs=len(keys),
                held=held,
                uncertain_submissions=uncertain,
                migration=False,
            )
    except FileNotFoundError as exc:
        raise Problem("LEDGER_MISSING", 3) from exc


def describe(home: Path | None = None) -> Record:
    return dict(
        **local(home),
        mcp=catalog(),
        network=False,
        ledger=snapshot(home) if home is not None else None,
    )
