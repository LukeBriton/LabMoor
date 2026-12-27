"""An archived read must be fully settled and can never grant live authority."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from test_research_backup import home as home
from test_research_backup import saved

from labmoor import state, transport
from labmoor.execution import codec, ledger
from labmoor.private import Problem, digest, encode
from labmoor.research import access, backup, protocol, records

FIRST = "fc7fc7179ebcd31aa4c47d1d24420559c936943c95221d757cf148cb0165b95a"
SECOND = "e31c28f8077d8142f8918767ea3de70cd6b6e22cff2352fd70377945cddf61a4"


def history(home, *, changes=None, fields=None, count=1, revoke=True):
    key = codec.identifier().replace("-", "")
    now = state.now()
    scope = digest("history")
    record = dict(
        policy="research-v1",
        home=str(home),
        host="example",
        operator=ledger.actor(),
        scope=scope,
        authority=protocol.h("postboot-terminal-v1", scope),
        binding=digest("example"),
        actions=["postboot"],
        recovery=codec.identifier(),
        issued=now.isoformat(),
        expires=(now + timedelta(seconds=240)).isoformat(),
        max_storage=access.MAX_STORAGE,
    )
    record.update(changes or {})
    with records.transaction(home) as db:
        db.execute(
            "INSERT INTO research_grants VALUES(?,?,?,NULL)", (key, digest(record), encode(record))
        )
        ledger.audit(db, key, "research-authority", digest(record))
        for _ in range(count):
            ident = codec.identifier().replace("-", "")
            call = dict(
                id=ident,
                host="example",
                operation="read",
                grant=key,
                at=codec.now(),
                binding=record["binding"],
                scope=scope,
                attempt=record["recovery"],
                timeout=110,
                argv=digest(["tool"]),
                stdin=digest("request"),
                sent_bytes=83,
                response_limit=transport.RESEARCH_OUT,
                stderr_limit=8192,
                authorization="postboot",
                protocol="postboot-1",
                program=FIRST,
            )
            call.update(fields or {})
            ledger.audit(db, ident, "research-" + call["operation"], digest(call))
            db.execute(
                "INSERT INTO research_calls VALUES(?,?,?,?,?,?,?)",
                (ident, "example", key, encode(call), "TRANSPORT_OK", 83, codec.now()),
            )
            ledger.audit(db, ident, "research-transport", "TRANSPORT_OK")
    if revoke:
        access.revoke(home, key)


@pytest.mark.parametrize(
    "program,limit",
    [(FIRST, 65536), (FIRST, transport.RESEARCH_OUT), (SECOND, transport.RESEARCH_OUT)],
)
def test_stopped_export_keeps_historical_read_without_enabling_it(home, program, limit):
    assert "postboot" not in access.OPERATIONS
    with patch.object(transport, "_run", side_effect=AssertionError):
        history(home, fields=dict(program=program, response_limit=limit))
        assert backup.verify(home, saved(home))["verified"]


@pytest.mark.parametrize(
    "change",
    [
        dict(count=2),
        dict(revoke=False),
        dict(changes={"via": {}}),
        dict(changes={"actions": ["postboot", "read"]}),
        dict(changes={"actions": ["unknown"]}),
        dict(changes={"recovery": None}),
        dict(changes={"authority": digest("different")}),
        dict(changes={"expires": "2099-01-01T00:00:00+00:00"}),
        *[
            dict(fields={name: value})
            for name, value in [
                ("program", digest("other")),
                ("timeout", 111),
                ("authorization", "download"),
                ("protocol", "object-1"),
                ("operation", "status"),
                ("sent_bytes", 65537),
                ("binding", digest(0)),
                ("scope", digest(0)),
                ("attempt", codec.identifier()),
                ("response_limit", 200000),
                ("stderr_limit", 9000),
                ("unexpected", True),
                ("argv", "bad"),
                ("stdin", "bad"),
            ]
        ],
    ],
)
def test_legacy_authority_cannot_be_substituted_or_reused(home, change):
    history(home, **change)
    with pytest.raises(Problem, match="AUTHORITY_UNSETTLED"):
        backup.prepare(home, None)
