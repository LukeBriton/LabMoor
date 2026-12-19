"""Canonical definitions for the shared, version-one SQLite ledger."""

from __future__ import annotations

import re
import sqlite3

from ..private import require

VERSION = 1
TABLES = {
    "plans": "(id TEXT PRIMARY KEY, digest TEXT UNIQUE, source TEXT, body BLOB)",
    "runs": (
        "(id TEXT PRIMARY KEY, attempt TEXT UNIQUE, plan TEXT UNIQUE, approval BLOB, "
        "submission BLOB, state BLOB)"
    ),
    "audit": "(at TEXT, actor TEXT, subject TEXT, operation TEXT, outcome TEXT)",
    "queue_plans": "(id TEXT PRIMARY KEY, digest TEXT NOT NULL UNIQUE, body BLOB NOT NULL)",
    "queue_runs": (
        "(id TEXT PRIMARY KEY, plan TEXT NOT NULL UNIQUE, digest TEXT NOT NULL, body BLOB NOT NULL)"
    ),
    "queue_order": "(plan TEXT PRIMARY KEY, at TEXT NOT NULL, sample TEXT)",
    "queue_history": (
        "(id TEXT, attempt TEXT PRIMARY KEY, plan TEXT UNIQUE, approval BLOB, submission "
        "BLOB, state BLOB)"
    ),
    "research_grants": "(id TEXT PRIMARY KEY, digest TEXT UNIQUE, body BLOB, revoked TEXT)",
    "research_calls": (
        "(id TEXT PRIMARY KEY, host TEXT, grant_id TEXT, intent BLOB, outcome TEXT, "
        "received INTEGER, finished TEXT)"
    ),
    "research_observations": (
        "(host TEXT, kind TEXT, id TEXT PRIMARY KEY, at TEXT, binding TEXT, digest TEXT, "
        "body BLOB, error TEXT)"
    ),
    "research_deployments": "(id TEXT PRIMARY KEY, host TEXT, state TEXT, digest TEXT, body BLOB)",
    "research_plans": "(id TEXT PRIMARY KEY, run TEXT UNIQUE, digest TEXT UNIQUE, body BLOB)",
    "research_plan_closures": (
        "(plan TEXT PRIMARY KEY, successor TEXT UNIQUE, digest TEXT UNIQUE, body BLOB)"
    ),
    "research_runs": (
        "(id TEXT PRIMARY KEY, attempt TEXT UNIQUE, plan TEXT UNIQUE, digest TEXT, body BLOB)"
    ),
    "research_segments": (
        "(run TEXT, name TEXT, start INTEGER, identity TEXT, digest TEXT, body BLOB, "
        "PRIMARY KEY(run,name,start))"
    ),
    "research_decisions": "(id TEXT PRIMARY KEY, digest TEXT UNIQUE, body BLOB)",
    "research_imports": "(slot TEXT PRIMARY KEY, id TEXT UNIQUE, digest TEXT, body BLOB)",
    "research_templates": (
        "(id TEXT PRIMARY KEY, label TEXT UNIQUE, digest TEXT UNIQUE, body BLOB)"
    ),
    "research_objects_v1": "(id TEXT, stamp TEXT PRIMARY KEY, body BLOB NOT NULL)",
    "research_organization_v1": (
        "(kind TEXT, item TEXT, stamp TEXT PRIMARY KEY, body BLOB NOT NULL)"
    ),
    "research_resource_notes_v1": "(id TEXT,stamp TEXT PRIMARY KEY,body BLOB NOT NULL)",
    "research_sync_intents_v1": "(id TEXT, stamp TEXT PRIMARY KEY, body BLOB NOT NULL)",
}

BASE = ("plans", "runs", "audit")
QUEUE = ("queue_plans", "queue_runs", "queue_order", "queue_history")
ACCESS = ("research_grants", "research_calls", "research_observations")
RESEARCH = ("research_plans", "research_runs", "research_segments")
CORE = frozenset((*BASE, *QUEUE, *ACCESS, "research_deployments", *RESEARCH))
INDEX = "research_audit_subject"
AUDITED = {
    "research-authority": "research_grants",
    "research-install": "research_deployments",
    "research-plan": "research_plans",
    "research-reserve": "research_runs",
    "research-replan": "research_plan_closures",
    "research-withdraw": "research_plan_closures",
    "research-decision": "research_decisions",
    "research-stage": "research_imports",
    "research-save-template": "research_templates",
    "research-object-v1": "research_objects_v1",
    "research-organize-v1": "research_organization_v1",
    "resource-description-v1": "research_resource_notes_v1",
    "research-sync-intent-v1": "research_sync_intents_v1",
}


def tokens(sql: str) -> list[str]:
    # SQLite removes IF NOT EXISTS and normalizes the initial keywords. Keep word
    # boundaries so an unrelated type or constraint cannot match by joining words.
    return re.findall(r"[a-zA-Z0-9_]+|\S", sql, flags=re.ASCII)


EXPECTED = {key: tokens(f"CREATE TABLE {key} {body}") for key, body in TABLES.items()}
EXPECTED[INDEX] = tokens(f"CREATE INDEX {INDEX} ON audit(subject,operation)")


def definitions(db: sqlite3.Connection) -> set[str]:
    """Check the actual constraints too. Column names alone miss lost unique keys."""
    require(db.execute("PRAGMA application_id").fetchone() == (0,), "LEDGER_SCHEMA", 3)
    require(db.execute("PRAGMA journal_mode").fetchone() == ("delete",), "LEDGER_FORMAT", 3)
    found: set[str] = set()
    for kind, name, sql in db.execute("SELECT type,name,sql FROM sqlite_master"):
        if kind == "index" and sql is None and name.startswith("sqlite_autoindex_"):
            continue
        if kind == "table" and name in ("sqlite_stat1", "sqlite_stat4"):
            continue
        require(
            name in EXPECTED
            and kind == ("index" if name == INDEX else "table")
            and isinstance(sql, str)
            and len(sql) <= 1024
            and tokens(sql) == EXPECTED[name],
            "LEDGER_SCHEMA",
            3,
        )
        if kind == "table":
            found.add(name)
    require(found.issuperset(BASE), "LEDGER_SCHEMA", 3)
    return found


def writable(db: sqlite3.Connection, actor: str, *, preflight: bool = False) -> None:
    found = definitions(db)
    if preflight:
        require(CORE | {"research_plan_closures"} <= found, "LEDGER_SCHEMA", 3)
    # The early queue predated order/history, and early v3 predated closures.
    # Preserve the upgrade path for those genuine first uses only.
    if found.intersection(QUEUE):
        require(found.issuperset(QUEUE[:2]), "LEDGER_SCHEMA", 3)
    if found.intersection(ACCESS) or "research_deployments" in found:
        require(found.issuperset((*QUEUE, *ACCESS)), "LEDGER_SCHEMA", 3)
    if found.difference((*BASE, *QUEUE, *ACCESS, "research_deployments")):
        require(CORE <= found, "RESEARCH_LEDGER_MISSING", 3)
    require(
        not db.execute("SELECT 1 FROM audit WHERE actor IS NOT ? LIMIT 1", (actor,)).fetchone(),
        "CONTROLLER_OWNER_CHANGED" if preflight else "OPERATOR_MISMATCH",
        3,
    )
    missing = [op for op, table in AUDITED.items() if table not in found]
    if missing:
        slots = ",".join("?" for _ in missing)
        require(
            not db.execute(
                f"SELECT 1 FROM audit WHERE operation IN ({slots}) LIMIT 1", missing
            ).fetchone(),
            "RESEARCH_LEDGER_MISSING",
            3,
        )
