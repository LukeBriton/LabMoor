"""Explicit local registration and approval. No remote work on inspection or import."""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import timedelta
from pathlib import Path
from typing import TypeVar

from .. import operation, state
from ..execution import codec, controller
from ..inventory import token
from ..private import Problem, Record, digest, local_file, require, write
from ..snapshot import policy
from . import (
    access,
    actions,
    comparison,
    control,
    deployment,
    logbook,
    provenance,
    reading,
    records,
    results,
    survey,
    templates,
    variants,
    views,
    workspace,
)
from . import protocol as wire
from .exposure import Catalog, ref

Parser = TypeVar("Parser", bound=argparse.ArgumentParser)


def register(commands: argparse._SubParsersAction[Parser]) -> None:
    group = commands.add_parser("research", help="v3 Research Pilot, explicit operation approval")
    choices = group.add_subparsers(dest="operation", required=True)
    for name in (
        "dashboard",
        "configure",
        "register",
        "observe",
        "refresh",
        "measure",
        "install",
        "plan",
        "save-template",
        "variants",
        "archive-template",
        "restore-template",
        "launch",
        "status",
        "sync",
        "follow",
        "collect",
        "detail",
        "compare",
        "log-page",
        "cancel",
        "export",
        "locate",
        "release-unsent",
    ):
        sub = choices.add_parser(name)
        sub.add_argument("--json", action="store_true")
        if name in ("observe", "refresh", "measure", "configure", "install"):
            sub.add_argument("--host", required=True)
        if name in ("configure", "register", "plan"):
            sub.add_argument(
                "--file", type=Path, required=name != "plan", help="private local TOML"
            )
        if name in ("configure", "register", "launch"):
            sub.add_argument("--confirm", required=name == "launch", help="exact preview digest")
        if name == "launch":
            sub.add_argument("--plan", required=True)
        if name == "variants":
            sub.add_argument("--plan", required=True)
            sub.add_argument("--confirm", required=True)
            sub.add_argument("--position", required=True, type=int, help="one-based argv position")
            sub.add_argument(
                "--value", required=True, action="append", help="2 to 6 distinct literal values"
            )
        if name == "plan":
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
        if name in (
            "status",
            "sync",
            "follow",
            "collect",
            "detail",
            "log-page",
            "cancel",
            "export",
            "locate",
            "release-unsent",
        ):
            sub.add_argument("--run", required=True)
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
        if name in ("detail", "compare"):
            sub.add_argument("--metric", help="a verified, declared JSON or CSV artifact")
        if name == "log-page":
            sub.add_argument("--stream", choices=wire.LOGS, default="stdout")
            sub.add_argument("--before", type=int)
            sub.add_argument("--anchor", help="exact anchor from the preceding local page")
        if name == "export":
            sub.add_argument("--name", required=True)


def setup(home: Path, args: argparse.Namespace) -> Record:
    config = workspace.from_toml(home, args.file)
    configure = args.operation == "configure"
    kind = "hosts" if configure else "projects"
    key = token(args.host if configure else config.get("project", ""))
    with access.writer(home):
        path = workspace.directory(home, kind) / (key + ".json")
        existing = workspace.stored(home, kind, key) if path.exists() else {}
        if configure:
            host = controller.target(home, key)
            survey.validate(config)
            require(
                not existing or existing["target"]["root"] == config["root"],
                "ROOT_CHANGE_REQUIRES_REVIEW",
                3,
            )
            summary = dict(
                binding=access.endpoint(home, host),
                cooperative=sum(e["cooperative"] for e in config["environments"].values()),
                environments=len(config["environments"]),
                aliases=len(config["aliases"]),
                resources=len(config["resources"]),
                listings=len(config["catalog"]),
            )
        else:
            codec.fields(config, "project root files")
            project = dict(
                root=str(local_file(Path(config["root"])).absolute()), files=config["files"]
            )
            source, _ = workspace.select(home, project, config["files"])
            summary = dict(
                snapshot=source["snapshot"],
                files=len(config["files"]),
                bytes=source["manifest"]["bytes"],
            )
        stamp = wire.h(
            "registration",
            dict(
                kind=kind,
                name=key,
                home=str(home.absolute()),
                config=config,
                current=existing,
                summary=summary,
            ),
        )
        if not args.confirm:
            return dict(saved=False, confirm=stamp, replaces=bool(existing), **summary)
        require(args.confirm == stamp, "REVIEW_REQUIRED", 3)
        if configure:
            workspace.associate(home, key, config, install=existing.get("install"))
        else:
            workspace.save(home, kind, key, dict(project, files=sorted(config["files"])))
        return dict(saved=True, **summary)


def install(home: Path, name: str, cooperative: bool) -> Record:
    """Install once or complete an existing handshake. Never repair by overwriting."""
    with access.writer(home):
        host = controller.target(home, name)
        profile = workspace.host_profile(home, name)
        require(not profile["install"], "ALREADY_ASSOCIATED", 3)
        with records.transaction(home) as db:
            observed = access.latest(db, name, "survey")
            require(
                observed
                and not observed["error"]
                and views.fresh(observed["at"], 3600)
                and observed["body"]["scope"] == digest(profile["target"]),
                "SURVEY_REQUIRED",
                3,
            )
            saved = [
                deployment.load(db, key)
                for (key,) in db.execute(
                    "SELECT id FROM research_deployments WHERE host=?", (name,)
                )
            ]
        require(len(saved) <= 1, "DEPLOYMENT_REVIEW_REQUIRED", 3)
        if saved:
            item = saved[0]
            require(item["state"] in ("INSTALLED", "VERIFIED"), "INSTALL_UNCONFIRMED", 3)
            require(
                item["binding"] == profile["binding"]
                and item["target"]["cooperative"] == cooperative
                and item["target"]["root"] == profile["target"]["root"],
                "DEPLOYMENT_CHANGED",
                3,
            )
            scope = digest(item)
            ops = ["hello"]
        else:
            item = deployment.preview(home, host, cooperative=cooperative)
            require(item["target"]["root"] == profile["target"]["root"], "ROOT_CHANGED", 3)
            scope = wire.h("install", item)
            ops = ["install", "hello"]
        review = dict(
            node=ref("node", name),
            operations=ops,
            cooperative=cooperative,
            archive=item["target"]["runner"],
            bytes=item["bytes"],
            scope=scope,
            risk="Shared ancestors may be replaced. Only approved cooperative sites."
            if cooperative
            else "Strict existing storage checks.",
        )
        operation.confirm(json.dumps(review, indent=2), "install " + scope[:12])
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
            workspace.associate(home, name, profile["target"], install=result["target"]["folder"])
        finally:
            access.revoke(home, key)
        return dict(state=result["state"], runner=result["target"]["runner"])


def locate(home: Path, run: str) -> Record:
    """Record the exact managed provenance privately. No path or endpoint on stdout."""
    with access.writer(home), records.transaction(home) as db:
        plan, entry = records.load(db, run)
        installed = deployment.load(db, plan["deployment"])
        folder = policy.folder(home.absolute(), "research", "locations")
        root = installed["target"]["root"] + "/" + installed["target"]["folder"]
        target = folder / (run + ".json")
        data = dict(
            run=run,
            attempt=plan["attempt"],
            host=installed["host"],
            runner=root,
            output=root + "/" + plan["attempt"] + "/output",
            snapshot=plan["snapshot"],
            submission=entry["submission_digest"],
            files=(entry["status"] or {}).get("files", []),
        )
        write(target, data)
        return dict(
            recorded=True, record="research/locations/" + run + ".json", digest=digest(data)
        )


def execute(args: argparse.Namespace) -> tuple[Record, int]:
    try:
        return route(local_file(args.home).absolute(), args), 0
    except (KeyError, TypeError, AttributeError, IndexError, RecursionError, OverflowError) as exc:
        raise Problem("INVALID_REQUEST") from exc


def route(home: Path, args: argparse.Namespace) -> Record:
    op = args.operation
    if op == "dashboard":
        return dict(dashboard=views.index(home))
    if op in ("configure", "register"):
        return dict(registration=setup(home, args))
    if op == "install":
        return dict(deployment=install(home, args.host, args.cooperative))
    if op == "save-template":
        old, entry = control.existing(home, args.run)
        mode = "current" if args.current or not provenance.sealed(old, entry) else "frozen"
        return dict(
            template=templates.save(home, args.label, old["id"], records.plan_digest(old), mode)
        )
    if op == "variants":
        batch = variants.prepare(home, args.plan, args.confirm, args.position, args.value)
        catalog = Catalog(home)
        return dict(plans=[views.preview(catalog, p) for p in batch])
    if op in ("archive-template", "restore-template"):
        return dict(
            template=templates.change(home, args.template, args.confirm, op == "archive-template")
        )
    if op == "plan":
        require(args.file or args.template, "PROJECT_REQUIRED", 3)
        data = workspace.from_toml(home, args.file) if args.file else {}
        require(set(data) <= set(workspace.defaults("", [], "", [])), "INVALID_REQUEST")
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
        result = control.prepare(home, settings, baseline=baseline)
        return dict(plan=views.preview(Catalog(home), result))
    if op == "detail":
        return dict(experiment=views.detail(home, args.run, metric=args.metric))
    if op == "compare":
        result = comparison.select(home, [dict(run=key, metric=args.metric) for key in args.run])
        return dict(
            comparison=result["comparison"],
            runs=args.run,
            sources=[
                dict(
                    run=d["run"],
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
    if op == "locate":
        return locate(home, args.run)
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
    elif op in ("sync", "collect", "follow"):
        params = dict(run=args.run, names=getattr(args, "name", None) or list(wire.LOGS))
    else:
        params = dict(run=args.run)
    review = actions.preview(home, op, params)
    cat = Catalog(home)
    public = views.review(cat, review)
    if op == "launch":
        require(public["plan"]["settings"] is not None, "PRIVATE_INPUT", 3)
    operation.confirm(json.dumps(public, indent=2), op + " " + digest(review)[:12])
    if op in results.SERIES:
        reader = reading.Reader(home)
        try:
            step = reader.start(review, actions.approved(review, "terminal"))
            while step["ticket"]:
                if step["completed"] and step["interval"]:
                    time.sleep(step["interval"])
                step = reader.step(step["ticket"])
                if not args.json:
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
    if op in ("observe", "refresh", "measure"):
        return response
    return dict(experiment=views.detail(home, response["run"]))
