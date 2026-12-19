"""Display only the host's observed timestamps and individually checked resource samples."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from test_research_control import peer as peer
from test_research_gpu_choices import gpu, hardware
from test_research_protocol import CARD, UUID
from test_research_reading import begin

from labmoor import transport
from labmoor.private import Problem, digest, encode
from labmoor.research import evidence, launch_view, views
from labmoor.research import protocol as wire


def at(second):
    return (datetime(2020, 12, 31, 23, 59, 58, tzinfo=UTC) + timedelta(seconds=second)).isoformat()


def test_ready_timestamp_is_neither_controller_approval_nor_entry_release(peer):
    settings = hardware(peer, [gpu()])
    peer.input = dict(settings, gpu_count=0, min_free_mib=0)
    env = peer.report["environments"]["Tensor"]["result"]
    peer.environment = env["fingerprint"]
    with patch.object(evidence, "now", side_effect=[at(n) for n in [0, 1, 2, 8, 9, 11]]):
        run = begin(peer)
    with patch.object(transport, "_run", side_effect=AssertionError):
        d = views.detail(peer.home, run)
        row = views.index(peer.home)["nodes"][0]["environments"][0]
        assert row["runtime"]["at"] == d["ready_at"] == at(8) != d["created_at"]
        assert row["runtime"]["run"] == run and row["runtime"]["released"]
        assert d["spawned_at"] == at(2) and d["started_at"] == at(9)
        assert d["process_seconds"] is None and d["entry_seconds"] is None
        assert [check["stage"] for check in d["checks"]] == ["preflight", "spawn"]
        assert all(check["gpu"] is None for check in d["checks"])
        env["fingerprint"] = digest("changed")
        peer.update()
        row = views.index(peer.home)["nodes"][0]["environments"][0]
        assert row["drift"] and row["runtime"] is None


@pytest.mark.parametrize(
    "events,process,entry,reversed_clock",
    [
        ([], None, None, False),
        ([("accepted", 1), ("rejected", 2)], None, None, False),
        ([("spawn", 1), ("exited", 9)], 8, None, False),
        ([("spawn", 1), ("ready", 4), ("started", 5)], None, None, False),
        ([("spawn", 1), ("ready", 4), ("started", 5), ("exited", 25)], 24, 20, False),
        ([("spawn", 1), ("ready", 1), ("started", 1), ("exited", 1)], 0, 0, False),
        ([("spawn", 1), ("ready", 4), ("started", 3), ("exited", 8)], None, None, True),
        ([("spawn", 1), ("ready", 4), ("started", 5), ("exited", 0)], None, None, True),
    ],
)
def test_only_complete_ordered_intervals(events, process, entry, reversed_clock):
    value = launch_view.milestones([dict(kind=k, at=at(s)) for k, s in events])
    assert value["clock_reversed"] is reversed_clock
    assert (value["process_seconds"], value["entry_seconds"]) == (process, entry)


def checks():
    contract = dict(gpu=CARD, inputs=dict(cpu=2, memory_mib=1024), env=None, references=[])
    sample = dict(
        cpu=8,
        memory_mib=16400,
        environment=None,
        references=[],
        gpu=dict(
            uuid=UUID,
            driver=CARD["driver"],
            total_mib=4096,
            free_mib=3900,
            used_mib=80,
            utilization=1,
        ),
    )
    later = deepcopy(sample)
    later["gpu"].update(free_mib=3610, utilization=4)
    resp = dict(contract=wire.h("contract", contract), observed=sample)
    return contract, dict(
        preflight=resp, status=dict(events=[dict(kind="spawn", data=dict(capacity=later))])
    )


def test_checked_device_projection_without_raw_identity():
    c, e = checks()
    rows = launch_view.checks(c, e)
    assert [r["gpu"]["free_mib"] for r in rows] == [3900, 3610]
    assert rows[0]["gpu"]["key"] == rows[1]["gpu"]["key"]
    assert UUID.encode() not in encode(rows)
    assert launch_view.checks(c, dict(preflight=None, status=None)) == []
    assert launch_view.checks(c, dict(preflight=e["preflight"])) == rows[:1]
    shown = views.runtime(
        dict(
            python=[3, 11, 4],
            packages=[],
            gpu=dict(
                uuid=UUID,
                torch="2.4.1+cu121",
                cuda="12.1",
                driver_api=12060,
                total_mib=3890,
                integer_result=[4, 6],
            ),
        )
    )
    assert shown["driver_api"] == 12060 and shown["torch"] == "2.4.1+cu121"
    assert shown["device_mib"] == 3890 and shown["checked"]["key"] == rows[0]["gpu"]["key"]
    assert UUID.encode() not in encode(shown)


@pytest.mark.parametrize(
    "change",
    [
        lambda e: e["preflight"].update(contract=digest("other")),
        lambda e: e["preflight"]["observed"].update(memory_mib=True),
        lambda e: e["preflight"]["observed"]["gpu"].update(uuid="private"),
        lambda e: e["status"]["events"][0]["data"]["capacity"]["gpu"].update(utilization=68),
    ],
)
def test_recheck_even_if_only_capacity_numbers_are_displayed(change):
    c, e = checks()
    change(e)
    with pytest.raises(Problem):
        launch_view.checks(c, e)
