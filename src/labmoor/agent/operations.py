"""Extra MCP tools advertised only for explicitly extended sharing grants."""

from __future__ import annotations

from ..private import Record
from ..research.protocol import CPU_MAX, MEMORY_MAX, SECONDS_MAX
from . import grants, receipts
from .contracts import FLAG, OFFSET, TIME, array, choices, fields, integer, maybe, tool

RUN = integer(1, grants.MAX_RUNS)
INDEX = integer(1, receipts.LIMIT)
BALANCE = integer(0, receipts.LIMIT)
LIMITS = dict(
    cpu=integer(1, CPU_MAX), memory_mib=integer(64, MEMORY_MAX), seconds=integer(0, SECONDS_MAX)
)
BUDGET = fields(**LIMITS)
CHANGE = fields(tuple(LIMITS), **LIMITS)
DRAFT = fields(
    draft=INDEX, run=RUN, budget=BUDGET, state=choices(["DRAFT", "CLOSED"]), created=TIME
)
CANDIDATE = fields(
    host=integer(1, grants.MAX_NODES),
    state=choices(["ELIGIBLE", "BLOCKED", "WAITING"]),
    observed_at=maybe(TIME),
)
OBJECT = integer(1, 18)
REQUEST = fields(
    number=INDEX,
    operation=choices(["status", "sync"]),
    run=RUN,
    object=maybe(OBJECT),
    issued=TIME,
    expires=TIME,
    state=choices(["PENDING", "EXPIRED", "DECLINED", "APPROVED", "RETURNED", "CHECK_REQUIRED"]),
)
SPEC = fields(("budget",), run=RUN, budget=CHANGE)


def definitions(scope: Record) -> list[Record]:
    result = []
    if scope.get("prepare"):
        result.extend(
            [
                tool(
                    "validate",
                    "Validate frozen inputs for a sealed Run. Optional budgets may only decrease. "
                    "No new plan or live observation.",
                    SPEC,
                    run=RUN,
                    budget=BUDGET,
                    snapshot=choices(["VERIFIED"]),
                    files=integer(),
                ),
                tool(
                    "create_draft",
                    "Create or find one local draft with the same frozen inputs. "
                    "No submission. Lower budgets only. Closed drafts stay closed.",
                    SPEC,
                    write=True,
                    items=array(DRAFT, 1, 1),
                    remaining=BALANCE,
                ),
                tool(
                    "create_variants",
                    "Prepare two to four distinct resource budgets together. "
                    "Frozen inputs only, no commands or submission.",
                    fields(run=RUN, budgets=array(CHANGE, 4, 2)),
                    write=True,
                    items=array(DRAFT, 4, 2),
                    remaining=BALANCE,
                ),
                tool(
                    "list_drafts",
                    "List up to eight drafts from this grant only.",
                    fields(),
                    items=array(DRAFT, receipts.LIMIT),
                    remaining=BALANCE,
                ),
            ]
        )
        if scope["hosts"]:
            result.append(
                tool(
                    "preview_placement",
                    "Rank local observations for frozen inputs. "
                    "Share all original candidate hosts. No reservation or approval.",
                    fields(
                        ("budget", "offset", "limit"),
                        run=RUN,
                        budget=CHANGE,
                        offset=integer(0, 128),
                        limit=integer(1, 8),
                    ),
                    ready=FLAG,
                    items=array(CANDIDATE, 8),
                    next_offset=OFFSET,
                )
            )
    if scope.get("request"):
        result.extend(
            [
                tool(
                    "request_status",
                    "Propose checking the original Attempt. The paired operator must review "
                    "and approve separately. No network access from this tool.",
                    fields(run=RUN),
                    write=True,
                    item=REQUEST,
                    remaining=BALANCE,
                ),
                tool(
                    "request_sync",
                    "Propose one local operator-reviewed read for one log or ordinary artifact. "
                    "Logs require separate scope. No network access or file contents here.",
                    fields(run=RUN, object=OBJECT),
                    write=True,
                    item=REQUEST,
                    remaining=BALANCE,
                ),
                tool(
                    "list_requests",
                    "List this grant's proposals. APPROVED is unresolved. "
                    "RETURNED records an operation response, not experiment or file completion.",
                    fields(),
                    items=array(REQUEST, receipts.LIMIT),
                    remaining=BALANCE,
                ),
            ]
        )
    return result
