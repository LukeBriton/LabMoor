"""Only confirmed, bounded, sanitized numbers may reach the result and comparison views."""

import json

import pytest
from test_research_cli import call
from test_research_control import peer as peer
from test_research_reading import begin, finish

from labmoor.private import Problem, encode
from labmoor.research import control, measurement, telemetry, views
from labmoor.snapshot import policy
from labmoor.workbench.service import Service


def test_counts_preserve_missing_denominators_and_compare_report():
    matrix, issues = measurement.matrix(
        dict(samples=12, confusion_matrix=[[6, 2], [1, 3]], accuracy=0.75, uar=0.75)
    )
    assert matrix["hits"] == 9 and matrix["total"] == 12
    assert matrix["accuracy"] == matrix["uar"] == 0.75 and not issues
    assert matrix["classes"][0] == dict(
        support=8, predicted=7, recall=0.75, precision=6 / 7, f1=12 / 15
    )
    matrix, issues = measurement.matrix(dict(confusion=[[6, 0], [0, 0]], accuracy=0.92, uar=0.5))
    assert issues == ["ACCURACY_MISMATCH"] and matrix["uar"] is None
    assert matrix["classes"][1]["recall"] is None
    assert matrix["classes"][1]["precision"] is None
    assert matrix["classes"][1]["f1"] is None
    _, issues = measurement.matrix(dict(confusion=[[6, 1], [2, 1]], uar=0.9))
    assert issues == ["UAR_MISMATCH"]


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "private",
        [],
        [[1]],
        [[1, 0], [0]],
        [[0, 0], [0, 0]],
        [[True, 1], [1, 2]],
        [[1, 0], [1, "hidden"]],
        [[1, 0], [0, 1.5]],
        [[1, -1], [0, 2]],
        [[10**10, 0], [0, 1]],
        [[1] * 17] * 17,
    ],
)
def test_malformed_matrix_never_visible(bad):
    result = telemetry.metric(encode(dict(loss=0.2, confusion=bad)))
    assert result["warnings"] == ["INVALID_MATRIX"] and result["matrix"] is None
    assert result["values"] == {"loss": 0.2}
    assert "private" not in json.dumps(result)


def test_different_sample_count_and_duplicate_matrices():
    cm = [[1, 0], [0, 3]]
    assert measurement.matrix(dict(confusion=cm, samples=9)) == (None, ["MATRIX_SIZE_MISMATCH"])
    assert measurement.matrix(dict(confusion=cm, confusion_matrix=cm)) == (None, ["INVALID_MATRIX"])
    assert telemetry.metric(encode(dict(confusion=cm)))["matrix"]["total"] == 4


def test_csv_history_keeps_source_order_and_drops_untrusted_columns():
    raw = (
        b"\xef\xbb\xbfEpoch,Loss,accuracy,split,lr,detail\r\n"
        b'1,0.9,50%,valid,1e-6,"private, text"\r\n'
        b'2,0.4,0.72,unknown,2e-6,"<script>"\r\n'
        b"3,=cmd(),1e999,valid,,SECRET\r\n"
    )
    report = telemetry.metric(raw, csv=True)
    assert report["format"] == "csv" and report["origin"] == "last_row"
    assert report["history"] == [
        dict(epoch=1, loss=0.9, accuracy=0.5, split="valid", lr=1e-6),
        dict(epoch=2, loss=0.4, accuracy=0.72, lr=2e-6),
        dict(epoch=3, split="valid"),
    ]
    assert report["values"] == dict(epoch=3, split="valid")
    many = b"step,loss\n" + b"1,0.4\n" * 1100
    assert len(telemetry.metric(many, csv=True)["history"]) == 1024
    assert telemetry.metric(many, csv=True)["limited"]
    for raw in (
        b"unknown\ntext\n",
        b"loss,Loss\n0.3,0.2\n",
        b"step,loss\n5\n",
        b"loss\n\xef",
        b'loss\n"1\n',
        b"loss\nnan\n",
        b"lr\n1e999\n",
        b"loss\n=HYPERLINK(1)",
        b"accuracy\n101%\n",
        b"loss\n" + "0".encode() * measurement.LIMIT,
    ):
        assert telemetry.metric(raw, csv=True) is None


def test_conventional_training_lines_and_explicit_progress():
    raw = b"Epoch 2/4 - loss: 0.12 - accuracy: 75.5% lr=3e-5"
    rendered, row = telemetry.line(raw)
    assert rendered == raw.decode()
    assert row == dict(epoch=2, epochs=4, loss=0.12, accuracy=0.755, lr=3e-5)
    assert telemetry.line(b"step 3 loss 0.2")[1] == dict(step=3, loss=0.2)
    assert measurement.progress([row]) == dict(
        completed=2, total=4, unit="epoch", stage=None, part=None
    )
    for line in (
        b"epoch 1 loss 0.3 loss 0.7",
        b"batch 3/4",
        b"step 1 loss nan",
        b"training at 1/4",
        b"loss 4.5",
        b"step 7 test_accuracy 99% root secret",
    ):
        assert telemetry.line(line)[1] is None
    assert not measurement.progress([dict(step=3, epochs=5)])
    assert not measurement.progress([dict(epoch=5, epochs=0), dict(step=True, steps=3)])
    assert not measurement.progress([dict(epoch=5, epochs=3)])
    assert measurement.progress([dict(completed=5, total=7, stage="features")])["completed"] == 5


def test_verified_report_switching_does_not_mix_samples(peer, capsys):
    peer.input["outputs"] = ["curve.csv", "final.json", "other.json", "note.txt"]
    run = begin(peer)
    invalid = ("../../final.json", "stdout", "other.json", "epoch.pt", "note.txt")
    app = Service(peer.home)
    with pytest.raises(Problem, match="METRIC_UNAVAILABLE"):
        app.handle("detail", dict(run=run, metric="final.json"))
    peer.payloads = {
        "curve.csv": b"epoch,epochs,val_loss,accuracy\n1,2,5,60%\n2,2,2,80%\n",
        "final.json": encode(
            dict(loss=1, split="test", confusion=[[4, 0], [1, 3]], secret="PRIVATE_EXTRA_VALUE")
        ),
        "other.json": b'{"untrusted":"PRIVATE_EXTRA_VALUE"}',
        "note.txt": b"notes",
    }
    finish(peer, run, outputs=peer.input["outputs"])
    control.recover(peer.home, run, "read", peer.recovery(run), names=peer.input["outputs"][:3])
    count = len(peer.commands)
    first = views.detail(peer.home, run)
    assert first["metrics"]["source"] == "curve.csv"
    assert first["metrics"]["values"]["accuracy"] == 0.8
    assert first["progress"]["source"] == "curve.csv" and first["progress"]["completed"] == 2
    assert first["metric_sources"][2]["error"] == "METRIC_FORMAT"
    second = app.handle("detail", dict(run=run, metric="final.json"))
    assert second["metrics"]["values"] == dict(loss=1, split="test")
    assert second["metrics"]["matrix"]["total"] == 8
    assert second["progress"] is None and "PRIVATE_EXTRA_VALUE" not in json.dumps(second)
    assert second["metrics"]["sha256"] == policy.hash_bytes(peer.payloads["final.json"])
    assert (
        call(capsys, peer.home, "detail", "--run", run, "--metric", "final.json")["experiment"][
            "metrics"
        ]
        == second["metrics"]
    )
    for key in invalid:
        with pytest.raises(Problem, match="METRIC_UNAVAILABLE"):
            app.handle("detail", dict(run=run, metric=key))
    assert len(peer.commands) == count


def test_feature_counts_do_not_replace_reported_epoch_markers():
    rows = [
        dict(stage="features", part="train", completed=5, total=10),
        dict(stage="features", part="train", completed=10, total=10),
        dict(stage="validation", step=8, epochs=10),
        dict(stage="validation", step=10, epochs=10),
        dict(stage="features", part="test", completed=3, total=3),
        dict(stage="complete", step=10, accuracy=0.7),
    ]
    groups = measurement.stages(rows, "stdout")
    assert [(s["stage"], s["part"], s["completed"], s["total"]) for s in groups] == [
        ("features", "train", 10, 10),
        ("validation", None, 10, 10),
        ("features", "test", 3, 3),
    ]
    assert all(s["source"] == "stdout" for s in groups)
