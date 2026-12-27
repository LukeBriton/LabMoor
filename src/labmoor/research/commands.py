"""Explicit local registration and approval. No remote work on inspection or import."""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import timedelta
from pathlib import Path
from typing import TypeVar

from .. import capabilities, operation, state
from ..execution import codec, controller
from ..private import Problem, Record, digest, local_file, require
from ..scheduling import planner, spec, store
from . import (
    access,
    actions,
    backup,
    comparison,
    compatibility,
    composition,
    configuration,
    connections,
    control,
    deployment,
    drafts,
    eventfiles,
    head_check,
    locations,
    logbook,
    object_transfer,
    offline,
    onboarding,
    progress,
    provenance,
    reading,
    readmission,
    records,
    recovery,
    refusals,
    registration,
    report_export,
    report_library,
    reporting,
    results,
    route_recovery,
    route_registry,
    selection,
    source_review,
    storage_budget,
    survey,
    sync_tasks,
    templates,
    variants,
    verification,
    views,
    working,
    workspace,
)
from . import protocol as wire
from .exposure import Catalog, ref

Parser = TypeVar("Parser", bound=argparse.ArgumentParser)


class _Once(argparse.Action):
    """Do not let a later argument replace an explicit selection or approval."""

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: object,
        option_string: str | None = None,
    ) -> None:
        if getattr(namespace, self.dest) is not None:
            raise argparse.ArgumentError(self, "specify only once")
        setattr(namespace, self.dest, self.const if self.nargs == 0 else values)


def register(commands: argparse._SubParsersAction[Parser]) -> None:
    group = commands.add_parser("research", help="v3 Research Pilot, explicit operation approval")
    choices = group.add_subparsers(dest="operation", required=True)
    for name in (
        "init",
        "capabilities",
        "check-controller",
        "check-settings",
        "backup",
        "backup-check",
        "examples",
        "config-copy",
        "select",
        "prepare-head",
        "verify",
        "recovery",
        "brief",
        "revoke-brief",
        "share",
        "revoke-share",
        "study",
        "revoke-study",
        "dashboard",
        "files",
        "connections",
        "register-route",
        "retire-route",
        "routes",
        "route-status",
        "configure",
        "register",
        "observe",
        "refresh",
        "measure",
        "storage-budget",
        "install",
        "readmission",
        "plan",
        "drafts",
        "replan",
        "withdraw",
        "save-template",
        "variants",
        "matrix",
        "matrix-view",
        "argument-review",
        "archive-template",
        "restore-template",
        "launch",
        "status",
        "sync",
        "follow",
        "collect",
        "download",
        "download-check",
        "object-health",
        "download-finalize",
        "detail",
        "progress",
        "snapshot",
        "working",
        "compare",
        "report",
        *report_library.RESPONSES,
        report_export.CATALOG,
        "tensorboard",
        "log-page",
        "cancel",
        "export",
        "locate",
        "release-unsent",
        "reconcile-refusal",
        "inspect-absence",
        "reconcile-absence",
    ):
        sub = choices.add_parser(name)
        sub.add_argument("--json", action="store_true")
        if name == "capabilities":
            sub.add_argument(
                "--controller",
                action="store_true",
                help="also inspect the existing local ledger in a read-only transaction",
            )
        if name == "backup":
            sub.add_argument(
                "--confirm", help="reviewed private export stamp, expires in five minutes"
            )
        if name == "backup-check":
            sub.add_argument(
                "--key", required=True, help="complete SHA-256 from a reviewed local backup"
            )
        if name in ("register-route", "routes", "route-status"):
            sub.add_argument("--run", required=True, help="Run on the original verified deployment")
        if name in ("register-route", "retire-route"):
            sub.add_argument("--confirm", help="confirm a reviewed local change")
        if name in ("retire-route", "route-status"):
            sub.add_argument(
                "--route", required=True, help="exact route digest from research routes"
            )
        if name == "register-route":
            sub.add_argument(
                "--config", type=Path, required=True, help="private, static OpenSSH file"
            )
            sub.add_argument("--alias", required=True, help="one explicitly approved Host alias")
            sub.add_argument("--network", choices=route_registry.NETWORKS, required=True)
            sub.add_argument("--priority", type=int, default=50, help="display order only, 1 to 99")
        if name == "examples":
            sub.add_argument("--directory", required=True, type=Path, help="new local directory")
        if name == "working":
            sub.add_argument("--project", required=True, help="registered project alias")
            sub.add_argument("--file", action="append", help="registered filename, repeatable")
            sub.add_argument("--against", help="compare with one recorded Run of this project")
        if name == "snapshot":
            target = sub.add_mutually_exclusive_group(required=True)
            target.add_argument("--plan", help="saved plan with its original manifest")
            target.add_argument("--run", help="existing Run with its original manifest")
            sub.add_argument("--against", help="override baseline with a Run from the same project")
        if name == "config-copy":
            source = sub.add_mutually_exclusive_group(required=True)
            source.add_argument("--host", help="registered host, excludes SSH settings")
            source.add_argument("--project", help="registered project, file list only")
            source.add_argument("--run", help="original Run, settings only")
        if name == "prepare-head":
            sub.add_argument("--project", required=True, help="new non-sensitive project alias")
            sub.add_argument("--directory", required=True, type=Path, help="trusted project root")
            sub.add_argument("--file", required=True, help="one trusted relative Python module")
            sub.add_argument(
                "--copy-to", required=True, type=Path, help="new private source directory"
            )
            sub.add_argument("--host", required=True, help="registered candidate alias")
            sub.add_argument("--environment", required=True, help="declared environment alias")
            sub.add_argument("--gpu", action="store_true", help="prepare a single-GPU declaration")
            sub.add_argument("--confirm", help="copy only the exact reviewed inputs")
        if name == "select":
            sub.add_argument("--project", required=True, help="non-sensitive project alias")
            sub.add_argument("--directory", required=True, type=Path, help="trusted local project")
            sub.add_argument(
                "--file", action="append", default=[], help="literal relative file, repeatable"
            )
            sub.add_argument(
                "--tracked-python",
                action="append",
                default=[],
                help="include tracked .py under this relative directory, or . for the Git root",
            )
            sub.add_argument(
                "--scan-python",
                action="append",
                default=[],
                help="discover .py in a non-Git subtree, or . for the project root",
            )
        if name == "verify":
            sub.add_argument("--run", help="check only this Run and its original deployment")
        if name == "recovery":
            target = sub.add_mutually_exclusive_group()
            target.add_argument("--run", help="review one original Run, including terminal history")
            target.add_argument("--before", help="exclusive Run cursor from a preceding page")
            sub.add_argument("--limit", type=int, help="page of held research Runs, 1 to 25")
        if name == "study":
            sub.add_argument("--file", type=Path, required=True, help="local run declaration")
            sub.add_argument(
                "--axis", type=int, required=True, help="zero-based numeric argv index"
            )
            sub.add_argument(
                "--value", action="append", required=True, help="one reviewed numeric setting"
            )
            sub.add_argument("--metric", required=True, help="primary scalar in metrics.json")
            sub.add_argument("--minutes", type=int, default=15, help="5 to 30 minutes, no renewal")
            sub.add_argument(
                "--confirm", help="exact review authorizing real CPU launches and metric disclosure"
            )
        if name == "revoke-study":
            sub.add_argument(
                "--study", required=True, help="disable this study without cancelling runs"
            )
        if name == "share":
            sub.add_argument(
                "--run", action="append", default=[], help="explicit Run, repeatable, up to 24"
            )
            sub.add_argument(
                "--host", action="append", default=[], help="registered node, repeatable, up to 12"
            )
            sub.add_argument(
                "--project",
                action="append",
                default=[],
                help="registered project, repeatable, up to 12",
            )
            sub.add_argument(
                "--metrics", action="store_true", help="share selected verified summary scores"
            )
            sub.add_argument(
                "--prepare",
                action="store_true",
                help="allow up to eight frozen local drafts from selected Runs",
            )
            sub.add_argument(
                "--request",
                action="store_true",
                help="allow up to eight proposals for operator review, no remote permission",
            )
            sub.add_argument(
                "--log",
                action="append",
                default=[],
                help="also share bounded visible telemetry for this selected Run",
            )
            sub.add_argument(
                "--minutes", type=int, default=15, help="live disclosure window, 1 to 60 minutes"
            )
            sub.add_argument("--confirm", help="exact short-lived sharing review")
        if name == "revoke-share":
            sub.add_argument("--share", required=True, help="stop future access to one live share")
        if name == "brief":
            sub.add_argument("--run", action="append", required=True, help="select 1 to 8 records")
            sub.add_argument(
                "--scores", action="store_true", help="include reviewed numeric summaries"
            )
            sub.add_argument("--confirm", help="exact short-lived preview from this controller")
        if name == "revoke-brief":
            sub.add_argument("--brief", required=True, help="stop future local reads of this brief")
        if name in ("observe", "refresh", "measure", "configure", "install", "readmission"):
            sub.add_argument("--host", required=True)
        if name == "reconcile-absence":
            sub.add_argument("--confirm", help="apply the exact local handshake and site proof")
        if name == "reconcile-refusal":
            sub.add_argument("--confirm", help="apply the exact local negative submit proof")
        if name == "storage-budget":
            sub.add_argument("--host", required=True, help="registered research node")
            change = sub.add_mutually_exclusive_group()
            change.add_argument("--limit-gib", type=int, help="local budget in whole GiB")
            change.add_argument("--reset", action="store_true", help="restore the default budget")
            sub.add_argument("--confirm", help="exact local budget change digest")
        if name in ("configure", "register", "plan", "check-settings"):
            sub.add_argument(
                "--file",
                type=Path,
                required=name in ("configure", "register"),
                help="private local TOML",
            )
        if name == "configure":
            sub.description = (
                f"Register up to {survey.RESOURCE_LIMIT} dataset and model directories per host. "
                f"Each experiment can reference {workspace.REFERENCE_LIMIT} in total."
            )
        if name in ("configure", "register"):
            mode = sub.add_mutually_exclusive_group()
            mode.add_argument(
                "--stage",
                action="store_true",
                help="review once in the local workbench within one hour",
            )
            mode.add_argument("--confirm", help="exact preview digest")
        if name == "dashboard":
            sub.add_argument("--queue", choices=views.QUEUE_SCOPES, default="active")
            sub.add_argument("--page", type=int, default=1, help="1-based queue page")
            sub.add_argument("--priority", type=int, choices=(-1, 0, 1))
            sub.add_argument("--project", help="filter plans by visible project")
        if name == "files":
            target = sub.add_mutually_exclusive_group()
            target.add_argument("--project", help="current audited project registration")
            target.add_argument("--project-scope", help="full registration key from dashboard")
            sub.add_argument("--run", help="restrict to one recorded Run")
            sub.add_argument("--filter", choices=sync_tasks.FILTERS, default="all")
            sub.add_argument("--page", type=int, default=1, help="1-based file page")
        if name == "drafts":
            sub.add_argument("--before", help="cursor from the preceding page of local plans")
        if name in ("launch", "replan", "withdraw"):
            sub.add_argument("--confirm", required=True, help="exact preview digest")
            sub.add_argument("--plan", required=True)
        if name == "argument-review":
            sub.description = "Review a visible draft against its frozen Python arguments offline."
            sub.add_argument("--plan", required=True, action=_Once)
            sub.add_argument("--confirm", required=True, action=_Once)
        if name == "matrix-view":
            sub.description = "Read the current history of a saved draft matrix."
            sub.add_argument("--matrix", required=True, action=_Once, help="exact matrix digest")
        if name == "matrix":
            sub.description = (
                "Preview offline drafts from one frozen draft. Review both argv positions "
                "and per-run outputs before saving. Count from 1 after the entry point. "
                "No runs are submitted."
            )
            sub.add_argument("--plan", required=True, action=_Once, help="open local draft ID")
            sub.add_argument("--confirm", required=True, action=_Once, help="exact draft digest")
            sub.add_argument(
                "--position", type=int, required=True, action=_Once, help="one-based argv position"
            )
            sub.add_argument(
                "--value", action="append", required=True, help="repeat for 2 to 4 distinct values"
            )
            sub.add_argument("--axis", choices=("seed", "fold"), action=_Once, required=True)
            sub.add_argument(
                "--unit-position",
                type=int,
                required=True,
                action=_Once,
                help="seed or fold argv position",
            )
            sub.add_argument(
                "--unit",
                action="append",
                required=True,
                help="repeat for 2 to 4 distinct integers from 0 to 999999",
            )
            sub.add_argument("--save", action=_Once, help="save only this reviewed matrix digest")
        if name == "variants":
            sub.add_argument("--plan", required=True)
            sub.add_argument("--confirm", required=True)
            sub.add_argument("--position", required=True, type=int, help="one-based argv position")
            sub.add_argument(
                "--value", required=True, action="append", help="2 to 6 distinct literal values"
            )
        if name == "plan":
            sub.add_argument(
                "--checked", help="only if the local inputs match this check-settings digest"
            )
        if name in ("plan", "check-settings"):
            sub.add_argument(
                "--template", help="local template id, further overrides can use --file"
            )
            sub.add_argument("--source-run", help="use the exact archived files of a terminal Run")
            sub.add_argument("--baseline-run", help="compare current files against an earlier Run")
        if name in ("archive-template", "restore-template"):
            sub.add_argument("--template", required=True)
            sub.add_argument("--confirm", required=True, help="current template stamp")
        if name == "save-template":
            sub.add_argument("--label", required=True, help="a non-sensitive local name")
            sub.add_argument("--run", required=True)
            sub.add_argument(
                "--current",
                action="store_true",
                help="select current registered files instead of frozen source",
            )
        if name == "install":
            sub.add_argument("--cooperative", action="store_true", help="review shared root risk")
            upgrade = sub.add_mutually_exclusive_group()
            upgrade.add_argument(
                "--site-review",
                metavar="SHA256",
                help="attest independent site verification of the exact readmission review",
            )
            upgrade.add_argument(
                "--upgrade-cpu",
                action="store_true",
                help="review a separate research-3.2 deployment for an idle research-3.1 node",
            )
            upgrade.add_argument(
                "--upgrade-runner",
                action="store_true",
                help="review a separate research-3.5 deployment for an idle 3.1–3.4 node",
            )
        if name in (
            "status",
            "sync",
            "follow",
            "collect",
            "download",
            "download-check",
            "object-health",
            "download-finalize",
            "detail",
            "progress",
            "log-page",
            "cancel",
            "export",
            "locate",
            "release-unsent",
            "reconcile-refusal",
            "inspect-absence",
            "reconcile-absence",
        ):
            sub.add_argument("--run", required=True)
        if name in ("download", "download-check", "download-finalize", "object-health"):
            sub.add_argument("--key", required=True, help="object key from research detail")
        if name == "follow":
            sub.add_argument(
                "--minutes",
                type=int,
                choices=tuple(results.FOLLOW_WINDOWS),
                help="approve a bounded foreground log reader (default 3)",
            )
        if name == "progress":
            sub.add_argument(
                "--history", action="store_true", help="include bounded local scalar histories"
            )
        if name in ("sync", "collect"):
            sub.add_argument(
                "--name",
                action="append",
                required=name == "collect",
                help="up to three approved streams or outputs",
            )
        if name == "compare":
            sub.add_argument(
                "--run", action="append", required=True, help="select 2 to 4 different Runs"
            )
        if name == "report":
            sub.add_argument("--run", action="append", required=True, help="1 to 4 terminal Runs")
            sub.add_argument("--confirm", help="save the exact reviewed private report")
        if name == "report-list":
            sub.add_argument(
                "--after", action=_Once, help="last report SHA-256 on the previous page"
            )
            sub.add_argument("--limit", action=_Once, type=int, help="1-12 local entries")
        if name in ("report-show", "report-rows", "report-curve", report_export.CATALOG):
            sub.add_argument(
                "--report", action=_Once, required=True, help="exact SHA-256 of a saved report"
            )
        if name in ("report-rows", "report-curve", report_export.CATALOG):
            sub.add_argument(
                "--experiment", action=_Once, type=int, required=True, help="1-based index"
            )
        if name == report_export.CATALOG:
            sub.add_argument(
                "--axis", action=_Once, help="one physical history column used as step"
            )
            sub.add_argument(
                "--column", action="append", metavar="FIELD=SPLIT", help="repeat for 1 to 8 fields"
            )
            sub.add_argument(
                "--allow-limited",
                action=_Once,
                nargs=0,
                const=True,
                help="acknowledge a limited history",
            )
            sub.add_argument(
                "--expect", action=_Once, help="reviewed preview digest for output or check"
            )
            target = sub.add_mutually_exclusive_group()
            target.add_argument("--output", action=_Once, type=Path, help="new private directory")
            target.add_argument(
                "--check", action=_Once, type=Path, help="verify files without writing"
            )
        if name == "report-rows":
            sub.add_argument("--after", action=_Once, type=int, help="number of rows already read")
            sub.add_argument(
                "--limit", action=_Once, type=int, help="1-32 rows from the verified original CSV"
            )
        if name == "report-curve":
            sub.add_argument(
                "--field", action=_Once, required=True, help="one numeric history column"
            )
        if name == "tensorboard":
            sub.add_argument("--report", required=True, help="SHA-256 of a verified local report")
            sub.add_argument("--confirm", help="save the exact reviewed scalar export")
        if name in ("detail", "compare", "report"):
            sub.add_argument("--metric", help="a verified, declared JSON or CSV artifact")
        if name == "log-page":
            sub.add_argument("--stream", choices=wire.LOGS, default="stdout")
            sub.add_argument("--before", type=int)
            sub.add_argument("--anchor", help="exact anchor from the preceding local page")
        if name == "export":
            sub.add_argument("--name", required=True)


def setup(home: Path, args: argparse.Namespace) -> Record:
    return registration.register(
        home, args.file, getattr(args, "host", None), confirm=args.confirm, stage=args.stage
    )


def upgrade_source(
    home: Path, name: str, profile: Record, cooperative: bool, version: str
) -> Record:
    """Keep the original installation intact and available for historical recovery."""
    key = profile["install"]
    require(key, "RUNNER_MISSING", 3)
    require(workspace.host_profile(home, name) == profile, "REVIEW_REQUIRED", 3)
    with records.transaction(home) as db:
        old = deployment.load(db, key)
        require(
            old["version"] in deployment.FROZEN
            and (version == wire.VERSION or old["version"] == deployment.LEGACY),
            "ALREADY_ASSOCIATED",
            3,
        )
        require(
            old["host"] == name
            and old["binding"] == profile["binding"]
            and old["target"]["root"] == profile["target"]["root"]
            and old["target"]["cooperative"] == cooperative,
            "DEPLOYMENT_CHANGED",
            3,
        )
        host = deployment.recovery_target(home, db, old)
        verification.archive(home, old)
        holds = store.reservations(db, "p01-cache")
        require(
            not planner.local_holds(
                holds, name, spec.capacity_group(host.address), old["node"]["boot"]
            ),
            "DEPLOYMENT_BUSY",
            3,
        )
        return old


def readmit(home: Path, name: str, profile: Record, cooperative: bool, site_review: str) -> Record:
    """Caller holds the controller writer lock. This path never updates the old proof."""
    host = controller.target(home, name)
    review = readmission.prepare(home, name, profile, cooperative, site_review)
    item = review.item
    shown = dict(
        node=ref("node", name),
        site_review=review.summary,
        operations=review.operations,
        runner=item["version"],
        archive=item["target"]["runner"],
        bytes=item["bytes"],
        scope=review.scope,
        declaration=(
            "I independently confirmed the maintenance, server and storage continuity, "
            "original account, permissions, shared-account risk and absence of pending work. "
            "Use a separate deployment for future plans only. Preserve the original history."
        ),
        risk=(
            "Shared ancestors may be replaced. Only approved cooperative sites."
            if cooperative
            else "Strict existing storage checks."
        ),
    )
    operation.confirm(json.dumps(shown, indent=2), "readmit " + review.scope[:12])
    readmission.recheck(home, review)
    now = state.now()
    until = min(now + timedelta(minutes=5), spec.timestamp(review.summary["expires"]))
    key = access.record(
        home,
        access.declaration(
            home,
            host,
            review.operations,
            now.isoformat(),
            until.isoformat(),
            review.authority,
            review.scope,
        ),
    )
    try:
        readmission.consume(home, review, key)
        result = (
            deployment.qualify(home, host, item["target"]["folder"], key, review.scope)
            if review.saved
            else deployment.deploy(home, host, item, key)
        )
        readmission.recheck(home, review, result=result)
        workspace.associate(home, name, profile["target"], install=result["target"]["folder"])
        return dict(
            state=result["state"],
            runner=result["target"]["runner"],
            version=result["version"],
            readmitted=True,
            inputs_registered=False,
        )
    finally:
        access.revoke(home, key)


def install(
    home: Path,
    name: str,
    cooperative: bool,
    *,
    upgrade_cpu: bool = False,
    upgrade_runner: bool = False,
    site_review: str | None = None,
) -> Record:
    """Install once or complete an existing handshake. Never repair by overwriting."""
    with access.writer(home):
        host = controller.target(home, name)
        profile = workspace.host_profile(home, name)
        require(
            sum([upgrade_cpu, upgrade_runner, site_review is not None]) <= 1, "INVALID_REQUEST", 3
        )
        if site_review is not None:
            return readmit(home, name, profile, cooperative, site_review)
        version = deployment.MULTICORE if upgrade_cpu else wire.VERSION
        previous = (
            upgrade_source(home, name, profile, cooperative, version)
            if upgrade_cpu or upgrade_runner
            else None
        )
        require(previous or not profile["install"], "ALREADY_ASSOCIATED", 3)
        with records.transaction(home) as db:
            observed = access.latest(db, name, "survey")
            require(
                observed
                and not observed["error"]
                and observed["binding"] == profile["binding"]
                and views.fresh(observed["at"], 3600)
                and observed["body"]["scope"] == digest(profile["target"]),
                "SURVEY_REQUIRED",
                3,
            )
            assert observed
            saved = []
            for (key,) in db.execute("SELECT id FROM research_deployments WHERE host=?", (name,)):
                if key == profile["install"]:
                    continue
                other = deployment.load(db, key)
                # Keep verified, older versions of this exact deployment lineage.
                # Never skip an unconfirmed install or treat it as a fresh deployment.
                if (
                    previous
                    and other["version"] in deployment.FROZEN
                    and list(deployment.CPU_LIMITS).index(other["version"])
                    < list(deployment.CPU_LIMITS).index(previous["version"])
                    and other["state"] == "VERIFIED"
                    and other["binding"] == previous["binding"]
                    and other["host"] == name
                    and other["node"] == previous["node"]
                    and other["target"]["storage"] == previous["target"]["storage"]
                    and deployment.supported(other)
                ):
                    verification.archive(home, other)
                    continue
                saved.append(other)
        require(len(saved) <= 1, "DEPLOYMENT_REVIEW_REQUIRED", 3)
        if saved:
            item = saved[0]
            require(item["state"] in ("INSTALLED", "VERIFIED"), "INSTALL_UNCONFIRMED", 3)
            require(
                item["binding"] == profile["binding"]
                and item["host"] == name
                and item["bootstrap"] == digest(deployment.command())
                and deployment.supported(item)
                and item["node"] == observed["body"]["report"]["node"]
                and observed["body"]["report"]["storage"]["ok"]
                and item["target"]["storage"]
                == digest(observed["body"]["report"]["storage"]["result"]["path"])
                and item["target"]["cooperative"] == cooperative
                and item["target"]["root"] == profile["target"]["root"],
                "DEPLOYMENT_CHANGED",
                3,
            )
            scope = digest(item)
            ops = ["hello"]
        else:
            item = deployment.preview(home, host, cooperative=cooperative, version=version)
            require(item["target"]["root"] == profile["target"]["root"], "ROOT_CHANGED", 3)
            scope = wire.h("install", item)
            ops = ["install", "hello"]
        if previous:
            require(
                item["version"] == version
                and previous["node"] == item["node"]
                and previous["target"]["storage"] == item["target"]["storage"],
                "DEPLOYMENT_CHANGED",
                3,
            )
            if saved:
                verification.archive(home, item)
        review = dict(
            node=ref("node", name),
            operations=ops,
            version=item["version"],
            previous=previous["target"]["runner"] if previous else None,
            upgrade_cpu=upgrade_cpu,
            upgrade_runner=upgrade_runner,
            cooperative=cooperative,
            archive=item["target"]["runner"],
            bytes=item["bytes"],
            scope=scope,
            risk="Shared ancestors may be replaced. Only approved cooperative sites."
            if cooperative
            else "Strict existing storage checks.",
        )
        if previous:
            review["change"] = (
                f"Keep the original deployment for recovery. Use {version} for future jobs."
            )
            if upgrade_runner:
                review["change"] += (
                    f" GPU admission defaults to {wire.GPU_UTIL_MAX}% utilization, or"
                    f" {wire.SHARED_GPU_UTIL_MAX}% with verified local VRAM reservations."
                    " Local policy may allow up to 100%. Budget peak VRAM."
                    " Sharing can cause OOM."
                    " Zero seconds means no runtime deadline. GPUs require a single-process"
                    " multi-GPU entry point. Use a compatible controller."
                )
        operation.confirm(json.dumps(review, indent=2), "install " + scope[:12])
        if previous:
            require(
                upgrade_source(home, name, profile, cooperative, version) == previous,
                "REVIEW_REQUIRED",
                3,
            )
        with records.transaction(home) as db:
            require(
                access.latest(db, name, "survey") == observed and views.fresh(observed["at"], 3600),
                "SURVEY_REQUIRED",
                3,
            )
        now = state.now()
        key = access.record(
            home,
            access.declaration(
                home,
                host,
                ops,
                now.isoformat(),
                (now + timedelta(minutes=5)).isoformat(),
                digest(dict(channel="terminal", review=review)),
                scope,
            ),
        )
        try:
            result = (
                deployment.qualify(home, host, item["target"]["folder"], key, scope)
                if saved
                else deployment.deploy(home, host, item, key)
            )
            if previous:
                require(
                    upgrade_source(home, name, profile, cooperative, version) == previous,
                    "REVIEW_REQUIRED",
                    3,
                )
            workspace.associate(home, name, profile["target"], install=result["target"]["folder"])
        finally:
            access.revoke(home, key)
        return dict(
            state=result["state"], runner=result["target"]["runner"], version=result["version"]
        )


def execute(args: argparse.Namespace) -> tuple[Record, int]:
    try:
        result = route(local_file(args.home).absolute(), args)
        if args.operation == "check-settings" and not result["check"]["valid"]:
            return dict(result, error=dict(code="SETTINGS_CHECK_FAILED", retryable=False)), 3
        if args.operation == "verify" and not result["verification"]["ok"]:
            return dict(result, error=dict(code="LOCAL_CHECK_FAILED", retryable=False)), 5
        return result, 0
    except (KeyError, TypeError, AttributeError, IndexError, RecursionError, OverflowError) as exc:
        raise Problem("INVALID_REQUEST") from exc


def route(home: Path, args: argparse.Namespace) -> Record:
    op = args.operation
    if op == "capabilities":
        return dict(capabilities=capabilities.describe(home if args.controller else None))
    if op == "reconcile-absence":
        from . import absence

        return dict(absence=absence.reconcile(home, args.run, args.confirm))
    if op == "reconcile-refusal":
        return dict(refusal=refusals.reconcile(home, args.run, args.confirm))
    if op == "storage-budget":
        return dict(
            budget=storage_budget.configure(
                home, args.host, args.limit_gib, args.reset, args.confirm
            )
        )
    if op == "backup":
        return dict(backup=backup.prepare(home, args.confirm))
    if op == "backup-check":
        return dict(backup=backup.verify(home, args.key))
    if op == "check-controller":
        return dict(compatibility=compatibility.summary(home))
    if op == "init":
        return dict(controller=onboarding.create(home))
    if op == "examples":
        return dict(examples=onboarding.examples(home, args.directory))
    if op == "config-copy":
        return dict(
            configuration=configuration.copy(
                home, host=args.host, project=args.project, run=args.run
            )
        )
    if op == "prepare-head":
        return dict(
            preparation=head_check.prepare(
                home,
                args.project,
                args.directory,
                args.file,
                args.copy_to,
                args.host,
                args.environment,
                gpu=args.gpu,
                confirm=args.confirm,
            )
        )
    if op == "select":
        return dict(
            selection=selection.prepare(
                home,
                args.project,
                args.directory,
                args.file,
                args.tracked_python,
                scan=args.scan_python,
            )
        )
    if op == "verify":
        return dict(verification=verification.verify(home, args.run))
    if op == "recovery":
        filters = {
            k: vars(args)[k] for k in ("run", "before", "limit") if vars(args)[k] is not None
        }
        return dict(recovery=recovery.inspect(home, filters))
    if op == "connections":
        return dict(connections=connections.inspect(home))
    if op == "register-route":
        return dict(
            registration=route_registry.register(
                home, args.run, args.config, args.alias, args.network, args.priority, args.confirm
            )
        )
    if op == "retire-route":
        return dict(registration=route_registry.retire(home, args.route, args.confirm))
    if op == "routes":
        return dict(routes=route_recovery.inspect(home, args.run))
    if op == report_export.CATALOG:
        return report_export.run(home, args)
    if op in report_library.RESPONSES:
        query = {
            name: value
            for name in ("after", "limit", "report", "experiment", "field")
            if (value := getattr(args, name, None)) is not None
        }
        return {report_library.RESPONSES[op]: report_library.inspect(home, op, query)}
    if op == "report":
        items = [dict(run=key, metric=args.metric) for key in args.run]
        return dict(report=reporting.prepare(home, items, args.confirm))
    if op == "tensorboard":
        return dict(tensorboard=eventfiles.prepare(home, args.report, args.confirm))
    if op in ("study", "revoke-study"):
        from ..agent import study

        if op == "study":
            return dict(
                study=study.review(
                    home, args.file, args.axis, args.value, args.metric, args.minutes, args.confirm
                )
            )
        return dict(study=study.close(home, args.study))
    if op in ("share", "revoke-share"):
        from ..agent import grants

        if op == "share":
            return dict(
                sharing=grants.review(
                    home,
                    runs=args.run,
                    hosts=args.host,
                    projects=args.project,
                    metrics=args.metrics,
                    prepare=args.prepare,
                    request=args.request,
                    logs=args.log,
                    minutes=args.minutes,
                    confirm=args.confirm,
                )
            )
        return dict(sharing=grants.revoke(home, args.share))
    if op in ("brief", "revoke-brief"):
        from ..agent import sharing

        if op == "brief":
            return dict(sharing=sharing.review(home, args.run, args.scores, args.confirm))
        return dict(sharing=sharing.revoke(home, args.brief))
    if op == "files":
        return dict(
            files=sync_tasks.listing(
                home,
                args.filter,
                args.page - 1,
                args.run,
                project=args.project,
                project_scope=args.project_scope,
            )
        )
    if op == "dashboard":
        return dict(
            dashboard=views.index(
                home,
                queue=dict(
                    scope=args.queue,
                    page=args.page - 1,
                    project=args.project,
                    priority=args.priority,
                ),
            )
        )
    if op == "drafts":
        return dict(drafts=drafts.listing(home, args.before))
    if op in ("replan", "withdraw"):
        return drafts.change(home, op, args.plan, args.confirm)
    if op in ("configure", "register"):
        return dict(registration=setup(home, args))
    if op == "readmission":
        profile = workspace.host_profile(home, args.host)
        with offline.calls(home) as db:
            return dict(
                readmission=readmission.diagnose(db, home, args.host, profile), network=False
            )
    if op == "install":
        return dict(
            deployment=install(
                home,
                args.host,
                args.cooperative,
                upgrade_cpu=args.upgrade_cpu,
                upgrade_runner=args.upgrade_runner,
                site_review=args.site_review,
            )
        )
    if op == "save-template":
        old, entry = control.existing(home, args.run)
        mode = "current" if args.current or not provenance.sealed(old, entry) else "frozen"
        return dict(
            template=templates.save(home, args.label, old["id"], records.plan_digest(old), mode)
        )
    if op == "argument-review":
        from . import argument_review

        return dict(
            arguments=argument_review.inspect(home, dict(plan=args.plan, confirm=args.confirm))
        )
    if op in ("matrix", "matrix-view"):
        from . import matrix

        if op == "matrix-view":
            return dict(matrix=matrix.view(home, args.matrix))
        spec = dict(
            plan=args.plan,
            confirm=args.confirm,
            position=args.position,
            values=args.value,
            axis=args.axis,
            unit_position=args.unit_position,
            units=args.unit,
        )
        if args.save is None:
            return dict(matrix=matrix.preview(home, spec))
        return dict(matrix=matrix.save(home, spec, args.save))
    if op == "variants":
        batch = variants.prepare(home, args.plan, args.confirm, args.position, args.value)
        catalog = Catalog(home)
        return dict(plans=[views.preview(catalog, p) for p in batch])
    if op in ("archive-template", "restore-template"):
        return dict(
            template=templates.change(home, args.template, args.confirm, op == "archive-template")
        )
    if op in ("plan", "check-settings"):
        require(args.file or args.template, "PROJECT_REQUIRED", 3)
        data = workspace.from_toml(home, args.file) if args.file else {}
        require(
            set(data) <= set(workspace.defaults("", [], "", [])) | workspace.CONTEXT.keys(),
            "INVALID_REQUEST",
        )
        baseline = None
        if args.template:
            settings, baseline = templates.settings(home, args.template)
            require(
                "project" not in data or data["project"] == settings["project"],
                "PROJECT_CHANGED",
                3,
            )
        else:
            settings = workspace.defaults(
                data["project"], data["files"], data["entry"], data["hosts"]
            )
        settings.update(data)
        previous = args.source_run or args.baseline_run
        require(not (args.source_run and args.baseline_run), "INVALID_SOURCE", 3)
        if previous is not None:
            baseline = provenance.reference(
                control.existing(home, previous)[0], args.source_run is not None
            )
        if op == "check-settings":
            exposed = Catalog(home).settings(settings)
            if exposed is None:
                raise Problem("PRIVATE_INPUT", 3)
            return dict(check=composition.inspect(home, exposed, baseline))
        result = control.prepare(home, settings, baseline=baseline, checked=args.checked)
        return dict(plan=views.preview(Catalog(home), result))
    if op == "progress":
        return dict(progress=progress.inspect(home, args.run, history=args.history))
    if op == "detail":
        return dict(experiment=views.detail(home, args.run, metric=args.metric))
    if op == "working":
        return dict(working=working.review(home, args.project, args.file, args.against))
    if op == "snapshot":
        request = dict(plan=args.plan) if args.plan is not None else dict(run=args.run)
        if args.against is not None:
            request["against"] = args.against
        return dict(snapshot=source_review.inspect(home, request))
    if op == "compare":
        result = comparison.select(home, [dict(run=key, metric=args.metric) for key in args.run])
        return dict(
            comparison=result["comparison"],
            runs=args.run,
            sources=[
                dict(
                    run=d["run"],
                    project_scope=d["project_scope"],
                    snapshot=d["snapshot"],
                    environment=d["environment_sha256"],
                    file=d["metrics"]["source"] if d["metrics"] else None,
                    sha256=d["metrics"]["sha256"] if d["metrics"] else None,
                )
                for d in result["experiments"]
            ],
        )
    if op == "log-page":
        return dict(page=logbook.browse(home, args.run, args.stream, args.before, args.anchor))
    if op == "object-health":
        from . import object_health

        return dict(health=object_health.inspect(home, args.run, args.key))
    if op in ("download-check", "download-finalize"):
        return object_transfer.local(home, args.run, args.key, finish=op == "download-finalize")
    if op == "locate":
        return locations.record(home, args.run)
    if op == "export":
        with access.writer(home):
            results.export(home, args.run, args.name)
        return dict(exported=True, run=args.run)
    if op == "release-unsent":
        codec.uuid(args.run)
        operation.confirm(
            "Only release a local preparation before its send fence.", "release " + args.run
        )
        control.abandon_unsent(home, args.run)
        return dict(released=True, run=args.run)
    if op in ("observe", "refresh", "measure"):
        params = dict(host=args.host)
    elif op == "launch":
        params = dict(plan=args.plan, confirm=args.confirm)
    elif op == "route-status":
        params = dict(run=args.run, route=args.route)
    elif op == "download":
        params = dict(run=args.run, key=args.key)
    elif op in ("sync", "collect", "follow"):
        params = dict(run=args.run, names=getattr(args, "name", None) or list(wire.LOGS))
        if op == "follow" and args.minutes is not None:
            params["minutes"] = args.minutes
    else:
        params = dict(run=args.run)
    review = actions.preview(home, op, params)
    cat = Catalog(home)
    public = views.review(cat, review)
    if op == "launch":
        require(public["plan"]["settings"] is not None, "PRIVATE_INPUT", 3)
    operation.confirm(json.dumps(public, indent=2), op + " " + digest(review)[:12])
    if op in actions.SERIES:
        reader = reading.Reader(home)
        try:
            step = reader.start(review, actions.approved(review, "terminal"))
            while step["ticket"]:
                if step["completed"] and step["interval"]:
                    time.sleep(step["interval"])
                step = reader.step(step["ticket"])
                if not args.json:
                    if op == "follow":
                        print(
                            progress.line(progress.inspect(home, args.run)),
                            file=sys.stderr,
                            flush=True,
                        )
                    print(
                        f"{op} {step['completed']}/{step['rounds']} · "
                        f"{step['bytes']} B · {step['outcome']}",
                        file=sys.stderr,
                        flush=True,
                    )
            return dict(transfer=step, experiment=views.detail(home, args.run))
        finally:
            reader.close()
    response = actions.perform(home, review, actions.approved(review, "terminal"))
    if op in ("observe", "refresh", "measure", "inspect-absence"):
        return response
    return dict(experiment=views.detail(home, response["run"]))
