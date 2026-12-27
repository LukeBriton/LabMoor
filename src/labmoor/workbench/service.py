"""Typed local operations. The HTTP layer never receives a private path, grant or command."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

from ..agent import grants, inbox, proposals, study_inbox
from ..execution import codec
from ..private import Problem, Record, digest, require
from ..research import (
    access,
    actions,
    argument_review,
    comparison,
    composition,
    control,
    drafts,
    eventfiles,
    locations,
    logbook,
    matrix,
    object_transfer,
    organization,
    reading,
    records,
    recovery,
    registration,
    report_export,
    report_library,
    reporting,
    resource_book,
    results,
    route_recovery,
    source_review,
    sync_tasks,
    templates,
    variants,
    verification,
    views,
    working,
)
from ..research.exposure import Catalog
from . import observing

Authorizer = Callable[[Record], actions.Decision]


class Service:
    def __init__(self, home: Path, authorize: Authorizer | None = None) -> None:
        self.home = home.absolute()
        self.authorize = authorize
        self.reviews: dict[str, tuple[Record, str]] = {}
        self.lock = threading.Lock()
        self.reader = reading.Reader(self.home)

    def handle(self, action: str, args: Record) -> Record:
        require(type(action) is str and type(args) is dict, "INVALID_REQUEST")
        try:
            if action == "index":
                require(set(args) <= {"queue", "focus"}, "INVALID_REQUEST")
                if "queue" in args:
                    require(type(args["queue"]) is dict, "INVALID_REQUEST")
                if "focus" in args:
                    codec.uuid(args["focus"])
                return views.index(self.home, queue=args.get("queue"), focus=args.get("focus"))
            if action == "agent-inbox":
                codec.fields(args, "page")
                return inbox.listing(self.home, args["page"])
            if action == "agent-close-study":
                codec.fields(args, "handle")
                return study_inbox.revoke(self.home, args["handle"])
            if action == "agent-revoke":
                codec.fields(args, "share")
                return grants.revoke(self.home, inbox.resolve(self.home, args["share"]))
            if action == "agent-draft":
                codec.fields(args, "share number")
                return inbox.draft(self.home, args["share"], args["number"])
            if action == "agent-review":
                codec.fields(args, "share number")
                return self.remember(*inbox.review(self.home, args["share"], args["number"]))
            if action == "agent-decline":
                codec.fields(args, "share number")
                proposals.decide(
                    self.home, inbox.resolve(self.home, args["share"]), args["number"], "DECLINED"
                )
                return dict(declined=True)
            if action == "sync-list":
                codec.fields(
                    args, "mode page run" + (" project_scope" if "project_scope" in args else "")
                )
                return sync_tasks.listing(
                    self.home,
                    args["mode"],
                    args["page"],
                    args["run"],
                    project_scope=args.get("project_scope"),
                )
            if action == "sync-intent":
                codec.fields(args, "run key stamp saved")
                return sync_tasks.change(
                    self.home, args["run"], args["key"], args["stamp"], args["saved"]
                )
            if action == "describe-resource":
                return resource_book.update(self.home, args)
            if action == "organize":
                return organization.update(self.home, args)
            if action == "retry-draft":
                codec.fields(args, "run attempt confirm")
                return drafts.retry(self.home, args["run"], args["attempt"], args["confirm"])
            if action == "argument-review":
                require(self.authorize is None, "OPERATOR_REQUIRED", 3)
                return argument_review.inspect(self.home, args)
            if action == "matrix-preview":
                return matrix.preview(self.home, args)
            if action == "matrix-save":
                params = args.copy()
                review = params.pop("review")
                return matrix.save(self.home, params, review)
            if action == "matrix-view":
                codec.fields(args, "matrix")
                return matrix.view(self.home, args["matrix"])
            if action == "drafts":
                codec.fields(args, "before")
                return drafts.listing(self.home, args["before"])
            if action in ("replan", "withdraw"):
                codec.fields(args, "plan confirm")
                return drafts.change(self.home, action, args["plan"], args["confirm"])
            if action == "registration":
                codec.fields(args, "id stamp decision")
                return registration.decide(self.home, args["id"], args["stamp"], args["decision"])
            if action == "verify":
                codec.fields(args, "run" if "run" in args else "")
                if "run" in args:
                    codec.uuid(args["run"])
                return verification.verify(self.home, args.get("run"))
            if action == "recovery":
                return recovery.inspect(self.home, args)
            if action == "routes":
                codec.fields(args, "run")
                return route_recovery.inspect(self.home, args["run"])
            if action == "detail":
                codec.fields(args, "run metric" if "metric" in args else "run")
                return views.detail(self.home, args["run"], metric=args.get("metric"))
            if action == "working":
                return working.inspect(self.home, args)
            if action == "snapshot":
                return source_review.inspect(self.home, args)
            if action == "compare":
                codec.fields(args, "items")
                return comparison.select(self.home, args["items"])
            if action in report_export.ACTIONS:
                require(self.authorize is None, "OPERATOR_REQUIRED", 3)
                return report_export.inspect(self.home, action, args)
            if action in report_library.RESPONSES:
                return report_library.inspect(self.home, action, args)
            if action == "report":
                codec.fields(args, "items confirm")
                return reporting.prepare(self.home, args["items"], args["confirm"])
            if action == "tensorboard":
                codec.fields(args, "report confirm")
                return eventfiles.prepare(self.home, args["report"], args["confirm"])
            if action == "log-window":
                codec.fields(args, "run stream before anchor")
                return logbook.earlier(
                    self.home, args["run"], args["stream"], args["before"], args["anchor"]
                )
            if action == "log-page":
                codec.fields(args, "run stream before anchor")
                return logbook.browse(
                    self.home, args["run"], args["stream"], args["before"], args["anchor"]
                )
            if action == "save-template":
                codec.fields(args, "label plan confirm mode")
                return templates.save(
                    self.home, args["label"], args["plan"], args["confirm"], args["mode"]
                )
            if action == "variants":
                codec.fields(args, "plan confirm position values")
                batch = variants.prepare(
                    self.home, args["plan"], args["confirm"], args["position"], args["values"]
                )
                catalog = Catalog(self.home)
                return dict(plans=[views.preview(catalog, p) for p in batch])
            if action == "template":
                codec.fields(args, "id stamp")
                return templates.draft(self.home, args["id"], args["stamp"])
            if action == "template-state":
                codec.fields(args, "id stamp archived")
                return templates.change(self.home, args["id"], args["stamp"], args["archived"])
            if action in ("check-settings", "plan", "save-draft"):
                fields = "settings baseline" if "baseline" in args else "settings"
                if action == "check-settings":
                    codec.fields(args, fields)
                    return composition.inspect(self.home, args["settings"], args.get("baseline"))
                if "checked" in args:
                    codec.sha(args["checked"])
                    fields += " checked"
                codec.fields(args, fields)
                if action == "save-draft":
                    return drafts.save(
                        self.home,
                        args["settings"],
                        args.get("baseline"),
                        checked=args.get("checked"),
                    )
                cat = Catalog(self.home)
                with records.transaction(self.home) as db:
                    private = cat.private_settings(args["settings"], db)
                return views.preview(
                    cat,
                    control.prepare(
                        self.home,
                        private,
                        baseline=args.get("baseline"),
                        checked=args.get("checked"),
                    ),
                )
            if action == "review":
                return self.review(args)
            if action == "review-nodes":
                return self.remember(*observing.prepare(self.home, args))
            if action == "approve-nodes":
                return observing.perform(self.home, self.consume(args, group=True), self.decide)
            if action == "approve":
                return self.approve(args)
            if action in ("pull", "stop"):
                codec.fields(args, "ticket")
                return self.reader.step(args["ticket"], stop=action == "stop")
            if action == "object-health":
                from ..research import object_health

                codec.fields(args, "run key")
                codec.uuid(args["run"])
                codec.sha(args["key"])
                return object_health.inspect(self.home, args["run"], args["key"])
            if action in ("download-check", "download-finalize"):
                codec.fields(args, "run key")
                return object_transfer.local(
                    self.home, args["run"], args["key"], finish=action == "download-finalize"
                )
            if action == "export":
                codec.fields(args, "run name")
                codec.uuid(args["run"])
                require(Catalog(self.home).clean(args["name"]), "PRIVATE_INPUT", 3)
                with access.writer(self.home):
                    results.export(self.home, args["run"], args["name"])
                return dict(exported=True)
            if action == "locate":
                return locations.record(self.home, args["run"], selection=args)
            raise Problem("UNSUPPORTED_OPERATION", 3)
        except (
            KeyError,
            IndexError,
            TypeError,
            ValueError,
            AttributeError,
            RecursionError,
            OverflowError,
        ) as exc:
            raise Problem("INVALID_REQUEST") from exc

    def review(self, args: Record) -> Record:
        codec.fields(args, "operation params")
        op = args["operation"]
        params = args["params"]
        require(type(op) is str and type(params) is dict, "INVALID_REQUEST")
        cat = Catalog(self.home)
        if op in ("observe", "refresh", "measure"):
            codec.fields(params, "host")
            params = dict(host=cat.host(params["host"]))
        if op == "sync" or op in results.SERIES:
            require(
                type(params.get("names")) is list and all(cat.clean(x) for x in params["names"]),
                "INVALID_READ",
            )
        item = actions.preview(self.home, op, params)
        show = views.review(cat, item)
        if op == "launch":
            require(show["plan"]["settings"] is not None, "PRIVATE_INPUT", 3)
            show["manifest"] = source_review.inspect(
                self.home, dict(plan=show["plan"]["id"]), confirm=show["plan"]["confirm"]
            )
        return self.remember(item, show)

    def remember(self, item: Record, show: Record) -> Record:
        checksum = digest(dict(public=show, id=item["id"]))
        with self.lock:
            self.reviews = {k: v for k, v in self.reviews.items() if v[0]["expires"] > codec.now()}
            if len(self.reviews) >= 16:
                del self.reviews[next(iter(self.reviews))]
            self.reviews[item["id"]] = (item, checksum)
        return dict(**show, id=item["id"], digest=checksum)

    def consume(self, args: Record, *, group: bool) -> Record:
        codec.fields(args, "id digest")
        codec.uuid(args["id"])
        codec.sha(args["digest"])
        with self.lock:
            saved = self.reviews.pop(args["id"], None)
        require(saved and args["digest"] == saved[1], "APPROVAL_CLOSED", 3)
        assert saved
        item = saved[0]
        require(("members" in item) == group, "APPROVAL_MISMATCH", 3)
        require(codec.now() < item["expires"], "APPROVAL_EXPIRED", 3)
        return item

    def decide(self, item: Record) -> actions.Decision:
        if self.authorize is not None:
            decision = self.authorize(item)
            require(decision.channel == "private-policy", "OPERATOR_REQUIRED", 3)
            return decision
        return actions.approved(item, "workbench")

    def approve(self, args: Record) -> Record:
        item = self.consume(args, group=False)
        decision = self.decide(item)
        if item["request"]["operation"] in actions.SERIES:
            active = self.reader.start(item, decision)
            return dict(
                applied=True, run=active["run"], attempt=item["request"]["recovery"], window=active
            )
        if "agent" in item:
            key = inbox.resolve(self.home, item["agent"]["share"])
            result = proposals.execute(self.home, key, item, decision)
        else:
            result = actions.perform(self.home, item, decision)
        return dict(applied=True, run=result.get("run"), attempt=result.get("attempt"))
