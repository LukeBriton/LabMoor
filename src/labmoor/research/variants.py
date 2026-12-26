"""One exact argv position, a fixed source and all-or-nothing local previews."""

from __future__ import annotations

from pathlib import Path

from ..execution import codec
from ..private import Record, require
from . import access, planning, project_scope, provenance, records
from .exposure import Catalog


def prepare(
    home: Path, plan_id: str, confirm: str, position: int, values: list[str]
) -> list[Record]:
    """Position is one-based within the argument list, excluding the entry point."""
    codec.uuid(plan_id)
    codec.sha(confirm)
    cat = Catalog(home)
    require(
        type(values) is list
        and 2 <= len(values) <= 6
        and all(cat.clean(x) and x.strip() and len(x) <= 512 for x in values)
        and len(set(values)) == len(values),
        "INVALID_VARIANTS",
        3,
    )
    with access.writer(home):
        with records.transaction(home) as db:
            parent = records.plan(db, plan_id)
            records.open_plan(db, plan_id)
            require(confirm == records.plan_digest(parent), "REVIEW_REQUIRED", 3)
            require(project_scope.associated(db, home, parent), "REVIEW_REQUIRED", 3)
        settings = parent["settings"]
        require(cat.settings(settings) is not None, "PRIVATE_INPUT", 3)
        require(
            type(position) is int and 1 <= position <= len(settings["argv"]), "INVALID_POSITION", 3
        )
        local = provenance.local(parent)
        origin = provenance.reference(parent, True) if local else provenance.choice(parent)
        source, _ = provenance.select(home, settings, origin)
        require(
            parent["snapshot"] == source["snapshot"]
            and parent["origin"] == source["origin"]
            and (local or parent.get("prior") == source.get("prior")),
            "REVIEW_REQUIRED",
            3,
        )
        group = codec.identifier()
        batch = []
        with records.transaction(home) as db:
            for index, value in enumerate(values, 1):
                argv = settings["argv"].copy()
                argv[position - 1] = value
                ids = planning.identifiers()
                if local:
                    ids["draft_version"] = 1
                ids["variant"] = dict(
                    group=group, parent=confirm, position=position, index=index, count=len(values)
                )
                plan = planning.build(home, db, dict(settings, argv=argv), source, ids, codec.now())
                records.save_plan(db, plan)
                batch.append(plan)
        return batch
