"""Command and delegated boundaries for comparing two operator-selected numeric series."""

import csv
import hashlib
import json

import pytest
from test_agent_controller_service import invoke
from test_controller_lifecycle import command, queue, wait_for, write
from test_controller_lifecycle import online as online
from test_controller_series_cli import accept, local

from labmoor import cli
from labmoor.agent import controller, stdio
from labmoor.controller import client, identity
from labmoor.private import Problem, digest, encode

MAX = 2**53 - 1
LEFT = (
    b"segment,step,split,samples,f1\r\n"
    b"0,0,val,0,\n0,4,val,3,0.125\r\n0,9007199254740991,val,9007199254740991,0.5\n"
    b"63,1,val,1,0.125\n63,8,val,8,0.25"
)
RIGHT = (
    b'{"step":0,"split":"val","samples":0,"f1":0}\r\n'
    b'{"step":9007199254740991,"split":"val","samples":0,"f1":0.75}'
)


def load(home, raw, label, fmt="csv"):
    file = home.parent / ("private-input 计数 & " + label + "." + fmt)
    file.write_bytes(raw)
    result = local(
        home, "series-import", "--file", str(file), "--label", label, "--format", fmt, *accept(raw)
    )
    key = result["series"]["id"]
    wait_for(
        lambda: client.call(home, "series-info", dict(series=key))["series"]["state"] == "READY"
    )
    return key


@pytest.fixture
def selection(online):
    return dict(
        baseline=load(online.home, LEFT, "基线"),
        candidate=load(online.home, RIGHT, "候选", "jsonl"),
        baseline_segment=0,
        candidate_segment=0,
        split="val",
        metric="samples",
    )


def flags(query):
    options = ["series-compare"]
    for key, value in query.items():
        options.extend(["--" + key.replace("_", "-"), str(value)])
    return options


def checked(home, query):
    preview = command(home, *flags(query))["preview"]
    assert preview["digest"] == digest({k: v for k, v in preview.items() if k != "digest"})
    return dict(query, reviewed=preview["digest"])


def test_missing_approval_and_changed_choice_reject_without_files(online, selection, capsys):
    home = online.home
    expected = checked(home, selection)
    payload = client.call(home, "series-compare", expected)
    proof = payload["comparison"]["evidence"]
    assert set(client.call(home, "series-compare", selection)) == {"preview"}
    for choices, status, code in (
        (dict(selection, limit=1), 2, "INVALID_REQUEST"),
        (dict(selection, after=0), 2, "INVALID_REQUEST"),
        (dict(selection, from_step=0), 2, "INVALID_REQUEST"),
        (dict(selection, export=proof), 2, "INVALID_REQUEST"),
        (dict(expected, limit=0), 2, "INVALID_REQUEST"),
        (dict(expected, limit=101), 2, "INVALID_REQUEST"),
        (dict(expected, after=-1), 2, "INVALID_REQUEST"),
        (dict(expected, after=1), 2, "INVALID_REQUEST"),
        (dict(expected, after=MAX + 1), 2, "INVALID_REQUEST"),
        (dict(expected, from_step=-1), 2, "INVALID_REQUEST"),
        (dict(expected, from_step=MAX + 1), 2, "INVALID_REQUEST"),
        (dict(expected, from_step=0, after=0), 2, "INVALID_REQUEST"),
        (dict(expected, from_step=0, export=proof), 2, "INVALID_REQUEST"),
        (dict(expected, export=proof, after=0), 2, "INVALID_REQUEST"),
        (dict(expected, export=proof, limit=100), 2, "INVALID_REQUEST"),
        (dict(selection, baseline_segment=64), 2, "INVALID_REQUEST"),
        (dict(selection, candidate_segment=-1), 2, "INVALID_REQUEST"),
        (dict(selection, candidate=selection["baseline"]), 3, "COMPARISON_SAME_SOURCE"),
        (dict(selection, candidate=identity.new_id()), 3, "UNKNOWN_SERIES"),
        (dict(selection, metric="loss"), 3, "SERIES_NO_DATA"),
        (dict(expected, metric="f1"), 3, "COMPARISON_REVIEW_REQUIRED"),
        (
            dict(expected, baseline=selection["candidate"], candidate=selection["baseline"]),
            3,
            "COMPARISON_REVIEW_REQUIRED",
        ),
        (dict(expected, export=expected["reviewed"]), 3, "COMPARISON_CHANGED"),
        (dict(expected, out="private-input"), 2, "INVALID_ARGUMENTS"),
        (dict(expected, grant=identity.new_id()), 2, "INVALID_ARGUMENTS"),
        (dict(expected, project=identity.new_id()), 2, "INVALID_ARGUMENTS"),
        (dict(expected, request=identity.new_id()), 2, "INVALID_ARGUMENTS"),
    ):
        assert cli.main(["controller", "--home", str(home), *flags(choices), "--json"]) == status
        captured = capsys.readouterr()
        assert (
            not captured.err and "private-input" not in captured.out and proof not in captured.out
        )
        assert json.loads(captured.out)["error"]["code"] == code
    assert not any((home / "comparisons").glob("*"))


def test_step_zero_cursor_max_integer_and_conflicting_json(online, selection):
    home = online.home
    query = checked(home, selection)
    args = flags(query)
    first = command(home, *args, "--limit", "1")
    assert type(first["next"]) is int and first["next"] == 0 and first["items"][0]["delta"] == 0
    second = command(home, *args, "--after", "0", "--limit", "100")
    assert second["comparison"] == first["comparison"] and second["next"] is None
    gap, actual = second["items"]
    assert gap["step"] == 4 and gap["candidate"] is None and gap["delta"] is None
    assert actual["step"] == MAX and actual["baseline"]["value"] == MAX
    assert type(actual["delta"]) is int and actual["delta"] == -MAX
    end = command(home, *args, "--after", str(MAX))
    assert end["next"] is None and not end["items"]
    assert end["comparison"] == first["comparison"]
    assert command(home, *args, "--from-step", "0", "--limit", "1") == first
    for step in ("1", "4"):
        page = local(home, *args, "--from-step", step, "--limit", "1")
        assert page["items"] == [gap] and page["next"] == 4
        assert page["comparison"] == first["comparison"]
    assert local(home, *args, "--from-step", str(MAX))["items"] == [actual]
    proof = first["comparison"]["evidence"]
    export = [*args, "--export", proof]
    output = command(home, *export)
    folder = home / "comparisons" / proof
    assert output["directory"] == folder.relative_to(home).as_posix()
    raw = (folder / "comparison.json").read_bytes()
    table = (folder / "aligned.csv").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == output["json"]["sha256"] == proof
    assert json.loads(raw)["rows"] == first["items"] + second["items"]
    assert table.endswith(f",{-MAX}\r\n".encode())
    changed = raw.replace(b'"n":2', b'"n":1', 1)
    assert changed != raw
    (folder / "comparison.json").write_bytes(changed)
    assert command(home, *export, status=5)["error"]["code"] == "REPORT_FILE_CHANGED"
    assert (folder / "comparison.json").read_bytes() == changed
    assert (folder / "aligned.csv").read_bytes() == table


def test_one_file_two_segments_with_no_common_steps(online, selection):
    home = online.home
    choices = dict(selection, candidate=selection["baseline"], candidate_segment=63, metric="f1")
    query = checked(home, choices)
    result = command(home, *flags(query))
    preview = result["preview"]["baseline"]
    assert preview["rows"] == 3 and preview["n"] == 2 and preview["first_step"] == 0
    summary = result["comparison"]
    assert [r["step"] for r in result["items"]] == [0, 1, 4, 8, MAX]
    assert all(r["delta"] is None for r in result["items"])
    assert summary["total"] == 5 and summary["n"] == 0 and summary["neither"] == 1
    assert summary["baseline_only"] == summary["candidate_only"] == 2
    assert summary["low"] is summary["high"] is summary["last"] is None


def test_display_sampling_never_reduces_export_or_paginated_data(online):
    home = online.home
    text = "step,split,loss\n"
    a = load(home, (text + "".join(f"{k},val,3\n" for k in range(129))).encode(), "A")
    b = load(
        home,
        (text + "".join(f"{k},val,{9 if k == 103 else 4}\r\n" for k in range(129))).encode(),
        "B",
    )
    query = checked(
        home,
        dict(
            baseline=a,
            candidate=b,
            baseline_segment=0,
            candidate_segment=0,
            split="val",
            metric="loss",
        ),
    )
    args = flags(query)
    first = command(home, *args)
    assert len(first["items"]) == 20 and first["next"] == 19
    second = command(home, *args, "--after", "19", "--limit", "100")
    assert len(second["items"]) == 100 and second["next"] == 119
    last = command(home, *args, "--after", "119")
    comparison = first["comparison"]
    assert last["next"] is None and last["comparison"] == second["comparison"] == comparison
    assert comparison["sampling"] == "bucket_extrema" and len(comparison["samples"]) <= 128
    assert comparison["high"]["step"] == 103 and comparison["high"] in comparison["samples"]
    hit = command(home, *args, "--from-step", str(comparison["high"]["step"]), "--limit", "1")
    assert hit["items"] == [second["items"][83]] and hit["next"] == 103
    assert hit["comparison"] == comparison
    past_end = local(home, *args, "--from-step", str(MAX))
    assert not past_end["items"] and past_end["next"] is None
    pages = first["items"] + second["items"] + last["items"]
    assert len(pages) == comparison["n"] == comparison["total"] == 129
    report = command(home, *args, "--export", comparison["evidence"])
    folder = home / "comparisons" / comparison["evidence"]
    raw = (folder / "comparison.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == report["evidence"]
    doc = json.loads(raw)
    assert doc["rows"] == pages and raw == encode(doc)
    with (folder / "aligned.csv").open(encoding="ascii", newline="") as file:
        table = list(csv.DictReader(file))
    assert [int(row["step"]) for row in table] == list(range(129))
    assert [float(row["delta"]) for row in table] == [row["delta"] for row in pages]


def test_every_live_grant_rejects_even_the_reviewed_selectors(online, selection):
    home = online.home
    assert "local-alignment-1" in client.call(home, "health", {})["features"]
    review = checked(home, selection)
    proof = client.call(home, "series-compare", review)["comparison"]["evidence"]
    write(home, "pause")
    project = write(home, "register", name="独立合成项目")["project"]["id"]
    cancelled = queue(home, project, [1], 1)[0]["id"]
    write(home, "cancel", task=cancelled)
    saved = write(home, "report-save", tasks=[cancelled])["report"]
    draft = write(home, "draft", project=project, seeds=[2], rates=[40], epochs=1)["plan"]
    plan = dict(plan=draft["id"], digest=draft["digest"])
    write(home, "approve", **plan)
    for role, extra in (
        ("read", {}),
        ("prepare", {}),
        ("execute", {}),
        ("submit", plan),
        ("report", dict(report=saved["id"], digest=saved["sha256"])),
    ):
        key = write(home, "grant", project=project, role=role, seconds=120, **extra)["grant"]["id"]
        session = stdio.Session(home, key, controller_mode=True)
        signed = client.call(home, "health", {}, grant=key)
        assert signed["role"] == role and "features" not in signed
        menu = controller.definitions(home, key, True)
        assert menu and not any("series_compare" in t["name"] for t in menu)
        for action, params in (
            ("series-compare", selection),
            ("series-compare", review),
            ("series-compare-export", dict(review, evidence=proof)),
        ):
            with pytest.raises(Problem, match="PERMISSION_DENIED"):
                client.call(home, action, params, grant=key)
            result = invoke(session, action.replace("-", "_"), **params)
            assert result["isError"] and result["content"] == [dict(type="text", text="NOT_SHARED")]
            assert "structuredContent" not in result
    assert not any((home / "comparisons").glob("*"))
