"""Arithmetic requires explicit, aligned evidence. No scheduler or transport calls."""

import json
from copy import deepcopy

import pytest
from test_research_cli import call
from test_research_control import peer as peer
from test_research_reading import begin, finish

from labmoor.private import Problem
from labmoor.research import comparison, control
from labmoor.workbench.service import Service


def example(key="a"):
    return dict(
        run=key,
        project="suite",
        project_scope="a" * 64,
        settings={},
        execution="SUCCEEDED",
        snapshot="abc",
        environment_sha256="environment",
        references=[dict(kind="dataset", name="train", identity="ref")],
        metrics=dict(
            source="result.json",
            format="json",
            origin="summary",
            warnings=[],
            values=dict(
                task="classification", samples=32, split="test", accuracy=0.5, step=3, loss=1.25
            ),
        ),
        logs={"stdout": dict(samples=[dict(step=10, loss=7)])},
    )


def test_first_selected_is_reference_and_missing_values_have_no_difference():
    a, b, c = example(), example("b"), example("c")
    b["metrics"]["values"].update(accuracy=0.75, step=9, loss=1.0)
    c["metrics"]["values"].update(accuracy=0.375, step=5)
    del c["metrics"]["values"]["loss"]
    changed = deepcopy(b)
    changed.update(snapshot="new", environment_sha256="different")
    result = comparison.summary([changed, c, a])
    assert result["baseline"] == "b" and not result["warnings"]
    assert not result["snapshots_match"] and not result["environments_match"]
    values = {r["field"]: r for r in result["rows"]}
    assert values["accuracy"]["deltas"] == [0.0, -0.375, -0.25] and values["accuracy"]["rate"]
    assert values["step"]["deltas"] is None and values["samples"]["same"]
    assert values["loss"]["values"] == [1.0, None, 1.25] and values["loss"]["deltas"] is None
    a["metrics"]["values"]["accuracy"] = 75
    invalid = comparison.summary([a, b])
    row = next(r for r in invalid["rows"] if r["field"] == "accuracy")
    assert not row["units_known"] and row["deltas"] is None


@pytest.mark.parametrize(
    ("key", "word"),
    [
        ("project", "DIFFERENT_PROJECT"),
        ("task", "DIFFERENT_TASK"),
        ("execution", "UNFINISHED_EVALUATION"),
        ("log", "SUMMARY_REQUIRED"),
        ("csv", "SUMMARY_REQUIRED"),
        ("source", "DIFFERENT_REPORT"),
        ("warnings", "REPORT_CONFLICT"),
        ("split", "SPLIT_UNALIGNED"),
        ("samples", "SAMPLE_COUNT_UNALIGNED"),
        ("zero", "SAMPLE_COUNT_UNALIGNED"),
        ("float", "SAMPLE_COUNT_UNALIGNED"),
        ("identity", "DIFFERENT_DATASET"),
    ],
)
def test_mismatches_remain_side_by_side_without_implied_ranking(key, word):
    a, b = example(), example("b")
    data = b["metrics"]["values"]
    if key in ("project", "execution"):
        b[key] = "changed"
    elif key in ("split", "samples", "task"):
        del data[key]
    elif key == "zero":
        data["samples"] = 0
    elif key == "float":
        data["samples"] = 32.0
    elif key == "identity":
        b["references"][0]["identity"] = "other"
    elif key == "warnings":
        b["metrics"][key] = ["UAR_MISMATCH"]
    elif key == "source":
        b["metrics"][key] = "another.json"
    elif key == "csv":
        b["metrics"]["origin"] = "last_row"
    else:
        b["metrics"] = None
    result = comparison.summary([a, b])
    assert word in result["warnings"]
    assert result["rows"] and all(r["deltas"] is None for r in result["rows"])


def test_distinct_completed_runs_shared_by_cli_and_api(peer, capsys):
    app = Service(peer.home)
    runs = []
    for k in range(2):
        peer.input["argv"] = ["--seed", str(k)]
        peer.events = []
        peer.live = True
        run = begin(peer)
        peer.payloads["metrics.json"] = json.dumps(
            dict(
                step=10,
                split="valid",
                samples=25,
                accuracy=(20 + k) / 25,
                loss=1.0 - k / 4,
                path="/not/a/visible/value",
            )
        ).encode()
        finish(peer, run)
        control.recover(peer.home, run, "read", peer.recovery(run), names=["metrics.json"])
        runs.append(run)
    count = len(peer.commands)
    items = [dict(run=run, metric=None) for run in runs]
    api = app.handle("compare", dict(items=items))
    assert [d["run"] for d in api["experiments"]] == runs
    out = call(capsys, peer.home, "compare", "--run", runs[0], "--run", runs[1])
    assert out["comparison"] == api["comparison"] and not out["comparison"]["warnings"]
    assert "not/a/visible" not in json.dumps([api, out])
    for bad in (
        [],
        items[:1],
        items * 3,
        items[:1] * 2,
        [dict(items[0], path="other"), items[1]],
        [items[0], dict(items[1], metric="epoch.pt")],
    ):
        with pytest.raises(Problem):
            app.handle("compare", dict(items=bad))
    assert len(peer.commands) == count


@pytest.mark.parametrize("scope", [None, "", "a" * 63, "A" * 64, "z" * 64, 1, ["a" * 64]])
def test_missing_or_invalid_scopes_do_not_match_even_each_other(scope):
    a, b = example(), example("b")
    a["project_scope"] = b["project_scope"] = scope
    result = comparison.summary([a, b])
    assert result["warnings"] == ["REGISTRATION_UNKNOWN"]
    assert all(row["deltas"] is None for row in result["rows"])


def test_every_column_needs_registration_evidence_even_when_two_align():
    a, b, c = example(), example("b"), example("c")
    del c["project_scope"]
    assert comparison.summary([a, b, c])["warnings"] == ["REGISTRATION_UNKNOWN"]
    c["project_scope"] = "b" * 64
    for items in ([a, b, c], [c, a, b]):
        result = comparison.summary(items)
        assert result["warnings"] == ["DIFFERENT_REGISTRATION"]
        assert all(row["deltas"] is None for row in result["rows"])
        assert result["snapshots_match"] and result["environments_match"]
