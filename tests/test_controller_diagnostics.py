"""An explicit support artifact includes operational evidence without identifiers or paths."""

import pytest
from test_controller_decisions import approval, draft, project, queue, write
from test_controller_lifecycle import online as online

from labmoor.controller import SCHEMA, backup, client, identity, operations, store, worker
from labmoor.private import Problem, digest, encode


def test_signed_diagnostics_visible_to_operator_only_and_read_only(online):
    home = online.home
    client.call(home, "pause", {"request": identity.new_id()})
    project_row = client.call(home, "register", {"request": identity.new_id(), "name": "测试项目"})
    key = project_row["project"]["id"]
    grant = client.call(
        home,
        "grant",
        dict(
            request=identity.new_id(),
            project=key,
            role="execute",
            seconds=180,
        ),
    )["grant"]["id"]
    before = store.offline(online)
    snapshot = client.call(home, "diagnostics", {})
    data = snapshot["diagnostics"]
    assert set(snapshot) == {"diagnostics", "sha256"} and snapshot["sha256"] == digest(data)
    assert data["format"] == "local-diagnostics-1" and data["schema"] == SCHEMA
    assert data["build"] == identity.build()
    assert data["queue"]["capacity"] == 2
    assert data["mode"] == "PAUSED" and data["active_grants"]["execute"] == 1
    assert data["event_cursor"] == before["events"] and data["at"].endswith("+00:00")
    assert data["storage"]["ledger_bytes"] == online.db.stat().st_size
    assert not data["storage"]["reports_bytes"] and not data["queue"]["pending"]
    assert data["storage"]["backup_max_bytes"] == backup.LIMIT
    compiled = encode(snapshot)
    for value in (key, grant, online.id, online.owner, str(home), project_row["project"]["name"]):
        assert encode(value) not in compiled
    with pytest.raises(Problem, match="PERMISSION_DENIED"):
        client.call(home, "diagnostics", {}, grant=grant)
    with pytest.raises(Problem, match="INVALID_REQUEST"):
        client.call(home, "diagnostics", {"path": "trial"})
    assert store.offline(online) == before


def test_report_bytes_reasons_and_no_passthrough_from_db(tmp_path):
    root = store.initialize(tmp_path / "私有")
    with store.authority(root) as service:
        key = project(service)
        one, two, three = queue(service, key, seeds=[1, 2, 3])
        worker.execute(service, worker.claim(service))
        write(service, "cancel", task=two["id"])
        report = write(service, "report-save", tasks=[one["id"], two["id"]])["report"]
        hold = draft(service, key)
        write(service, "approve", **approval(hold))
        data = operations.handle(service, "diagnostics", {})["diagnostics"]
        assert data["queue"]["plans"]["APPROVED"] == 1
        assert data["queue"]["pending"] == 1 and data["queue"]["limit"] == operations.MAX_QUEUE
        assert data["queue"]["states"]["SUCCEEDED"] == 1
        assert data["queue"]["reasons"]["CANCELLED_BY_OPERATOR"] == 1
        assert data["storage"]["reports"] == 1
        assert (
            data["storage"]["reports_bytes"]
            == service.db.execute("SELECT length(body) FROM reports").fetchone()[0]
        )
        for item in (one, two, three, report):
            assert item["id"].encode() not in encode(data)
        # A damaged optional field is counted as unknown and is never reflected.
        service.db.execute("UPDATE tasks SET reason='private-test-record' WHERE id=?", (two["id"],))
        info = operations.handle(service, "diagnostics", {})
        assert b"private-test" not in encode(info)
        assert info["diagnostics"]["queue"]["reasons"]["UNKNOWN"] == 1
        with pytest.raises(Problem, match="TASK_CHANGED"):
            store.verify(service.db)
