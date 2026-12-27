"""Exact on-disk layout, deliberately incompatible with the legacy version-one writer."""

from __future__ import annotations

import sqlite3

from ..private import require
from . import (
    GRANT_SCHEMA,
    PREVIOUS,
    RACE_SCHEMA,
    READABLE,
    REPORT_SCHEMA,
    REVIEW_SCHEMA,
    SCHEDULE_SCHEMA,
    SCHEMA,
    SERIES_SCHEMA,
    SHARE_SCHEMA,
    TEMPLATE_SCHEMA,
    WATCH_SCHEMA,
)

TABLES = {
    "controller": """(
        singleton INTEGER PRIMARY KEY CHECK(singleton=1),
        identity TEXT NOT NULL, owner_key TEXT NOT NULL,
        mode TEXT NOT NULL CHECK(mode IN ('RUNNING','PAUSED','DRAINING')),
        instance TEXT, started TEXT, stopped TEXT
    )""",
    "sources": "(id TEXT PRIMARY KEY, content BLOB NOT NULL)",
    "projects": """(
        id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, source TEXT NOT NULL REFERENCES sources,
        created TEXT NOT NULL
    )""",
    "plans": """(
        id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects,
        body BLOB NOT NULL, digest TEXT NOT NULL UNIQUE,
        state TEXT NOT NULL CHECK(state IN ('DRAFT','APPROVED','CONSUMED')),
        expires TEXT
    )""",
    "tasks": """(
        id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects,
        plan TEXT NOT NULL REFERENCES plans, run TEXT NOT NULL UNIQUE, attempt TEXT NOT NULL UNIQUE,
        seed INTEGER NOT NULL, rate INTEGER NOT NULL, epochs INTEGER NOT NULL,
        priority INTEGER NOT NULL, dependency TEXT REFERENCES tasks,
        created TEXT NOT NULL, updated TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('QUEUED','RUNNING','CANCEL_REQUESTED','CANCELLED',
        'SUCCEEDED','FAILED','INTERRUPTED','BLOCKED')),
        reason TEXT, epoch INTEGER NOT NULL DEFAULT 0, checkpoint BLOB, stamp TEXT,
        UNIQUE(plan, seed, rate)
    )""",
    "points": """(
        task TEXT NOT NULL REFERENCES tasks, epoch INTEGER NOT NULL,
        body BLOB NOT NULL, stamp TEXT NOT NULL, PRIMARY KEY(task,epoch)
    )""",
    "grants": """(
        id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects,
        role TEXT NOT NULL CHECK(role IN ('read','prepare','execute')),
        expires TEXT NOT NULL, revoked TEXT, fingerprint TEXT NOT NULL
    )""",
    "requests": """(
        actor TEXT NOT NULL, request TEXT NOT NULL, action TEXT NOT NULL, args_digest TEXT NOT NULL,
        response BLOB NOT NULL, stamp TEXT NOT NULL, PRIMARY KEY(actor,request)
    )""",
    "events": """(
        seq INTEGER PRIMARY KEY, at TEXT NOT NULL, actor TEXT NOT NULL,
        kind TEXT NOT NULL, project TEXT REFERENCES projects, task TEXT REFERENCES tasks,
        state TEXT, subject TEXT, evidence TEXT, stamp TEXT NOT NULL
    )""",
}
INDEXES = {
    "by_state": "ON tasks(state,priority DESC)",
    "project_tasks": "ON tasks(project)",
    "project_plans": "ON plans(project)",
    "project_events": "ON events(project,seq)",
    "task_events": "ON events(task,seq)",
    "by_kind": "ON events(kind,subject)",
}
DDL = {
    **{k: f"CREATE TABLE {k} {v}" for k, v in TABLES.items()},
    **{k: f"CREATE INDEX {k} {v}" for k, v in INDEXES.items()},
}


OLD_DDL = DDL.copy()
TABLES["reports"] = """(
        id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects, created TEXT NOT NULL,
        body BLOB NOT NULL, stamp TEXT NOT NULL UNIQUE
    )"""
DDL["reports"] = f"CREATE TABLE reports {TABLES['reports']}"


REPORT_DDL = DDL.copy()
TABLES["schedules"] = """(
        task TEXT NOT NULL REFERENCES tasks,
        revision INTEGER NOT NULL CHECK(revision BETWEEN 1 AND 128),
        priority INTEGER NOT NULL CHECK(priority BETWEEN 0 AND 9),
        held INTEGER NOT NULL CHECK(held IN (0,1)), changed TEXT NOT NULL,
        stamp TEXT NOT NULL, PRIMARY KEY(task,revision)
    )"""
DDL["schedules"] = f"CREATE TABLE schedules {TABLES['schedules']}"
DDL["claim_count"] = "CREATE INDEX claim_count ON events(kind,state)"


SCHEDULE_DDL = DDL.copy()
TABLES["grant_plans"] = """(
        grant_id TEXT PRIMARY KEY REFERENCES grants,
        plan TEXT NOT NULL REFERENCES plans,
        digest TEXT NOT NULL, approved_until TEXT NOT NULL,
        approval INTEGER NOT NULL REFERENCES events(seq)
    )"""
DDL["grant_plans"] = f"CREATE TABLE grant_plans {TABLES['grant_plans']}"


GRANT_DDL = DDL.copy()
TABLES["measurements"] = """(
        id TEXT PRIMARY KEY, label TEXT NOT NULL, format TEXT NOT NULL,
        size INTEGER NOT NULL CHECK(size BETWEEN 1 AND 1048576), sha256 TEXT NOT NULL,
        received INTEGER NOT NULL CHECK(received BETWEEN 0 AND size),
        revision INTEGER NOT NULL, state TEXT NOT NULL CHECK(state IN
        ('RECEIVING','PAUSED','QUEUED','READY','CANCELLED')),
        created TEXT NOT NULL, updated TEXT NOT NULL, rows INTEGER NOT NULL,
        receipt TEXT, overview BLOB
    )"""
TABLES["measurement_steps"] = """(
        series TEXT NOT NULL REFERENCES measurements, revision INTEGER NOT NULL,
        operation TEXT NOT NULL, item BLOB NOT NULL, content BLOB NOT NULL, stamp TEXT NOT NULL,
        PRIMARY KEY(series,revision)
    )"""
for name in ("measurements", "measurement_steps"):
    DDL[name] = f"CREATE TABLE {name} {TABLES[name]}"


SERIES_DDL = DDL.copy()
TABLES["grant_reports"] = """(
        grant_id TEXT PRIMARY KEY NOT NULL REFERENCES grants,
        report TEXT NOT NULL REFERENCES reports, sha256 TEXT NOT NULL
    )"""
DDL["grant_reports"] = f"CREATE TABLE grant_reports {TABLES['grant_reports']}"


SHARE_DDL = DDL.copy()
TABLES["review_actions"] = """(
        seq INTEGER PRIMARY KEY REFERENCES events(seq),
        plan TEXT NOT NULL REFERENCES plans(id), prior INTEGER NOT NULL REFERENCES events(seq),
        selection TEXT NOT NULL, UNIQUE(plan, prior)
    )"""
DDL["review_actions"] = f"CREATE TABLE review_actions {TABLES['review_actions']}"
DDL["plan_events"] = "CREATE INDEX plan_events ON events(subject,seq)"


REVIEW_DDL = DDL.copy()
TABLES["grid_templates"] = """(
        id TEXT NOT NULL, version INTEGER NOT NULL, project TEXT NOT NULL REFERENCES projects,
        name TEXT NOT NULL, plan TEXT NOT NULL REFERENCES plans,
        seq INTEGER NOT NULL UNIQUE REFERENCES events, body BLOB NOT NULL,
        stamp TEXT NOT NULL UNIQUE,
        PRIMARY KEY(id,version), UNIQUE(project,name,version)
    )"""
DDL["grid_templates"] = f"CREATE TABLE grid_templates {TABLES['grid_templates']}"


TEMPLATE_DDL = DDL.copy()
TABLES["grant_watches"] = """(
        grant_id TEXT PRIMARY KEY NOT NULL REFERENCES grants,
        plan TEXT NOT NULL REFERENCES plans, digest TEXT NOT NULL,
        metric TEXT NOT NULL, threshold INTEGER NOT NULL
    )"""
DDL["grant_watches"] = f"CREATE TABLE grant_watches {TABLES['grant_watches']}"


WATCH_DDL = DDL.copy()
TABLES["races"] = """(
        id TEXT PRIMARY KEY NOT NULL, project TEXT NOT NULL REFERENCES projects,
        seq INTEGER NOT NULL UNIQUE REFERENCES events, preview BLOB NOT NULL,
        expires TEXT NOT NULL
    )"""
TABLES["race_rounds"] = """(
        race TEXT NOT NULL REFERENCES races, stage INTEGER NOT NULL,
        plan TEXT NOT NULL UNIQUE REFERENCES plans, seq INTEGER NOT NULL UNIQUE REFERENCES events,
        prior TEXT NOT NULL, PRIMARY KEY(race,stage)
    )"""
TABLES["race_ends"] = """(
        race TEXT PRIMARY KEY NOT NULL REFERENCES races,
        seq INTEGER NOT NULL UNIQUE REFERENCES events, reason TEXT NOT NULL
    )"""
for name in ("races", "race_rounds", "race_ends"):
    DDL[name] = f"CREATE TABLE {name} {TABLES[name]}"


RACE_DDL = DDL.copy()
TABLES["grant_races"] = """(
        grant_id TEXT PRIMARY KEY NOT NULL REFERENCES grants,
        race TEXT NOT NULL REFERENCES races, digest TEXT NOT NULL
    )"""
DDL["grant_races"] = f"CREATE TABLE grant_races {TABLES['grant_races']}"


def layout(version: int) -> dict[str, str]:
    require(version in READABLE, "INCOMPATIBLE", 3)
    return {
        PREVIOUS: OLD_DDL,
        REPORT_SCHEMA: REPORT_DDL,
        SCHEDULE_SCHEMA: SCHEDULE_DDL,
        GRANT_SCHEMA: GRANT_DDL,
        SERIES_SCHEMA: SERIES_DDL,
        SHARE_SCHEMA: SHARE_DDL,
        REVIEW_SCHEMA: REVIEW_DDL,
        TEMPLATE_SCHEMA: TEMPLATE_DDL,
        WATCH_SCHEMA: WATCH_DDL,
        RACE_SCHEMA: RACE_DDL,
        SCHEMA: DDL,
    }[version]


def tables(version: int) -> tuple[str, ...]:
    definitions = layout(version)
    return tuple(name for name in TABLES if name in definitions)


def matches(db: sqlite3.Connection, version: int = SCHEMA) -> bool:
    if version not in READABLE or db.execute("PRAGMA user_version").fetchone()[0] != version:
        return False
    definitions = dict(db.execute("SELECT name,sql FROM sqlite_schema WHERE sql IS NOT NULL"))
    return definitions == layout(version)


def check(db: sqlite3.Connection, version: int = SCHEMA) -> None:
    require(matches(db, version), "INCOMPATIBLE", 3)


def upgrade(db: sqlite3.Connection, version: int) -> None:
    """Apply only inside the transaction building an unpublished restore target."""
    require(db.in_transaction, "TRANSACTION_REQUIRED", 5)
    check(db, version)
    if version != SCHEMA:
        for name, sql in DDL.items():
            if name not in layout(version):
                db.execute(sql)
        db.execute(f"PRAGMA user_version={SCHEMA}")
    check(db)
