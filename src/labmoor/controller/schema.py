"""Exact on-disk layout, deliberately incompatible with the legacy version-one writer."""

from __future__ import annotations

import sqlite3

from ..private import require
from . import SCHEMA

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


def check(db: sqlite3.Connection) -> None:
    require(db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA, "INCOMPATIBLE", 3)
    definitions = dict(db.execute("SELECT name,sql FROM sqlite_schema WHERE sql IS NOT NULL"))
    require(definitions == DDL, "INCOMPATIBLE", 3)
