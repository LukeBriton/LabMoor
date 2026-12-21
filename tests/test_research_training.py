"""Offline training history, contextual notes, and explicit finite log transfers."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from test_research_cli import call
from test_research_control import peer as peer
from test_research_organization import change
from test_research_reading import advance, begin, finish

from labmoor import state, transport
from labmoor.private import Problem, digest, encode
from labmoor.research import (
    actions,
    control,
    measurement,
    progress,
    reading,
    records,
    results,
    training,
    views,
)
from labmoor.research import protocol as wire
from labmoor.research.exposure import Catalog
from labmoor.workbench.service import Service


def pull(peer, run, *names):
    control.recover(peer.home, run, "read", peer.recovery(run), names=list(names or wire.LOGS))


def test_incremental_complete_lines_common_read_model_only(peer, capsys):
    home = peer.home
    peer.input.update(description="轻量分类器的消融实验", dataset_label="合成图像 · 折 2")
    run = begin(peer)
    first = dict(
        stage="train",
        step=4,
        steps=8,
        loss=0.42,
        elapsed_seconds=15.1,
        validation=dict(accuracy=0.75),
        timestamp="2026-12-10T13:01:02+08:00",
        unknown=dict(loss=42),
        message="never-display",
    )
    second = dict(step=6, steps=8, train=dict(loss=0.24, f1=0.5), test_accuracy=0.81)
    peer.payloads.update(
        stdout=encode(first) + b"\n" + encode(second)[:12], stderr=b"step 1/5 loss=1.4\n"
    )
    pull(peer, run)
    before = list(peer.commands)
    with patch.object(transport, "_run", side_effect=AssertionError):
        api = Service(home)
        detail = api.handle("detail", dict(run=run))
        api.handle("organize", change(detail, note="再比较原始特征"))
        brief = call(capsys, home, "progress", "--run", run)["progress"]
        history = call(capsys, home, "progress", "--run", run, "--history")["progress"]
        card = views.index(home)["runs"][0]
        assert brief["network"] is False and brief["observation"] == "FRESH"
        assert brief["observed_seconds"] >= 0 and brief["entry_seconds"] is None
        assert brief["started_at"] and brief["submitted_at"]
        assert history["context"] == detail["context"] == card["context"]
        assert history["context"]["description"] == peer.input["description"]
        assert history["context"]["dataset_label"] == peer.input["dataset_label"]
        assert history["note"] == "再比较原始特征"
        assert detail["can_follow"] and history["sources"] == detail["training"]
        one, two = history["sources"]
        assert one["pending"] and not one["verified"] and one["count"] == 1
        assert one["progress"] == dict(unit="step", value=4, total=8)
        assert one["latest"]["timestamp"] == "2026-12-10T05:01:02Z"
        assert one["latest"]["metrics"] == {"train.loss": 0.42, "validation.accuracy": 0.75}
        assert one["latest"] == card["heartbeat"]["latest"]
        assert two["source"] == "stderr" and two["latest"]["metrics"] == {"loss": 1.4}
        assert all("rows" not in s for s in brief["sources"])
        assert b"never-display" not in encode(history)
        assert "step 4/8" in progress.line(brief) and "script 15.1s" in progress.line(brief)
        with patch.object(state, "now", return_value=state.now() + timedelta(minutes=2)):
            stale = progress.inspect(home, run)
            assert stale["observation"] == "STALE" and stale["execution"] == "RUNNING"
            assert stale["observed_seconds"] == brief["observed_seconds"]
            assert not views.detail(home, run)["can_follow"]
    assert peer.commands == before
    peer.payloads["stdout"] = encode(first) + b"\n" + encode(second) + b"\n"
    pull(peer, run)
    updated = progress.inspect(home, run, history=True)["sources"][0]
    assert [r["step"] for r in updated["rows"]] == [4, 6] and not updated["pending"]
    assert updated["scalars"]["validation.accuracy"]["at"]["value"] == 4
    assert updated["scalars"]["test.accuracy"] == dict(value=0.81, at=updated["progress"])
    assert peer.commands.count("submit") == 1


def test_verified_report_and_csv_independent_truncated_line_not_a_sample(peer):
    peer.input["outputs"].append("history.csv")
    run = begin(peer)
    peer.payloads.update(
        stdout=b'{"stage":"start"}\n',
        stderr=b"step 7 loss=1\nstep 8 loss=0.1",
        **{
            "metrics.json": encode(
                dict(
                    history=[dict(step=6, loss=3), dict(step=9, loss=2)],
                    seconds=42,
                    test=dict(accuracy=0.95, uar=0.81),
                    extra="never-display",
                )
            ),
            "history.csv": b"step,loss,test_accuracy,other\n3,2,75%,never-display\n5,0.7,80%,no\n",
        },
    )
    pull(peer, run)
    assert views.index(peer.home)["runs"][0]["heartbeat"]["source"] == "stderr"
    finish(peer, run, outputs=peer.input["outputs"], truncated=True)
    assert len(progress.inspect(peer.home, run)["sources"]) == 2
    pull(peer, run)
    pull(peer, run, *peer.input["outputs"])
    view = progress.inspect(peer.home, run, history=True)
    detail = views.detail(peer.home, run)
    assert view["entry_seconds"] is not None and view["entry_seconds"] == detail["entry_seconds"]
    assert detail["training"] == view["sources"]
    _, err, report, csv = view["sources"]
    assert all(x["verified"] for x in view["sources"])
    assert err["truncated"] and not err["pending"] and err["count"] == 1
    assert err["latest"]["step"] == 7
    assert "step 8" not in detail["logs"]["stderr"]["text"]
    assert report["source"] == "metrics.json" and report["kind"] == "report"
    assert len(report["rows"]) == 2 and report["progress"] == dict(unit="step", value=9, total=None)
    assert report["scalars"]["test.accuracy"] == dict(value=0.95, at=None)
    assert report["scalars"]["loss"]["value"] == 2
    assert csv["source"] == "history.csv" and csv["count"] == 2
    assert csv["latest"]["metrics"] == {"loss": 0.7, "test.accuracy": 0.8}
    assert b"never-display" not in encode(view)
    assert views.index(peer.home)["runs"][0]["heartbeat"] is None


@pytest.mark.parametrize("mode", ["current", "frozen"])
def test_optional_local_author_fields_are_approved_and_survive_template(peer, mode):
    old, stamp, _ = peer.prepare()
    assert "description" not in old["settings"] and "dataset_label" not in old["settings"]
    peer.input.update(description="换掉分类头", dataset_label="对照组九")
    new, confirm, grant = peer.prepare()
    for k in ("description", "dataset_label"):
        assert k not in new["contract"]["inputs"] and k not in new["contract"]
        assert encode(peer.input[k]) not in encode(new["contract"])
        assert records.plan_digest(dict(new, settings=dict(peer.input, **{k: "改名"}))) != confirm
    assert new["input_identity"] == old["input_identity"]
    with records.browse(peer.home) as db:
        assert records.plan_digest(records.plan(db, old["id"])) == stamp
    with pytest.raises(Problem):
        actions.preview(peer.home, "launch", dict(plan=new["id"], confirm=stamp))
    assert "submit" not in peer.commands
    if mode == "frozen":
        control.apply(peer.home, new["id"], confirm, grant)
        finish(peer, new["run"])
    api = Service(peer.home)
    saved = api.handle(
        "save-template", dict(label="初始对照", plan=new["id"], confirm=confirm, mode=mode)
    )
    draft = api.handle("template", dict(id=saved["id"], stamp=saved["stamp"]))
    assert draft["settings"] == Catalog(peer.home).settings(new["settings"])
    assert draft["settings"]["dataset_label"] == "对照组九"
    assert peer.commands.count("submit") == int(mode == "frozen")


@pytest.mark.parametrize(
    "key,value",
    [
        ("description", "x" * 241),
        ("dataset_label", "x" * 97),
        ("description", "a\nb"),
        ("description", ["ok"]),
        ("dataset_label", "/private"),
        ("description", "<script>"),
        ("description", "secret"),
        ("description", "fixture"),
        ("dataset_label", "api_key"),
        ("description", "ｐａｓｓｗｏｒｄ"),
    ],
)
def test_untrusted_context_is_rejected_before_plan(peer, key, value):
    with pytest.raises(Problem, match="INVALID_DESCRIPTION|PRIVATE_INPUT"):
        control.prepare(peer.home, dict(peer.input, **{key: value}))


@pytest.mark.parametrize(
    "text,expected",
    [
        (
            "large 2 70 4.21 345",
            dict(epoch=2, step=70, elapsed_seconds=4.21, metrics=dict(peak_mib=345)),
        ),
        ("oof 3 9 64.3 860", dict(epoch=3, step=9, metrics=dict(peak_mib=860))),
        ("trained 35 600 18.2 1200", dict(step=35, samples=600)),
        ("processed 35 10.7", dict(completed=35, elapsed_seconds=10.7)),
        (
            "processed 10 sound 44 9 30 900 80.2",
            dict(stage="predict", elapsed_seconds=80.2, metrics=dict(peak_mib=900)),
        ),
        (
            "features 3/9 targets=22 video_ok=5 audio_ok=6 decode_errors=2 "
            "wall_s=8 video_wait_s=10 sentence_read_s=1.2 projected_feature_s=10.1",
            dict(
                completed=3,
                total=9,
                elapsed_seconds=8.0,
                metrics=dict(decode_errors=2, projected_feature_s=10.1),
            ),
        ),
        (
            "fit 1 epoch 4 / 5 batch_loss 2.3e-2 wall_s 18.45",
            dict(epoch=4, epochs=5, metrics={"train.batch_loss": 0.023}),
        ),
        (
            "[2026-10-20T13:00:00+08:00] epoch 4/20 val_accuracy=75% loss=0.4",
            dict(
                epoch=4,
                epochs=20,
                timestamp="2026-10-20T05:00:00Z",
                metrics={"validation.accuracy": 0.75, "loss": 0.4},
            ),
        ),
    ],
)
def test_known_complete_writer_patterns(text, expected):
    row = training.parse(text.encode(), set())
    assert row and {k: row[k] for k in expected} == expected


def test_malformed_unknowns_conflicts_and_ambiguous_totals_never_invent_a_split():
    for raw in (
        b'{"loss":2,"loss":4}',
        b'{"loss":NaN}',
        b'{"loss":true}',
        b'{"loss":1e999}',
        b'{"loss":"0.2"}',
        b'{"loss":3,"split":"sensitive"}',
        b'{"stage":"hidden","loss":3}',
        b'{"part":"dev","split":"test","acc":0.3}',
        b'{"loss":0.4}' + b" " * 4096,
        b"step 2 loss=1 other=8",
        b"step 2 loss=1 loss=2",
        b"processed 35 10.7 private",
        b"fit 2 epoch 3 / 2 batch_loss 0.3 wall_s 2",
        b"\xff",
    ):
        assert training.parse(raw, set()) is None
    assert training.parse(b'{"val_loss":0.3,"validation":{"loss":0.4}}', set()) is None
    assert training.parse(b'{"loss":4}', {"loss"}) is None
    assert training.report(b'{"test_loss":0.4}', {"loss"}) is None
    assert training.report(b"x" * (measurement.LIMIT + 1), set()) is None
    point = training.point(
        dict(
            step=7,
            epochs=50,
            stage="validation",
            loss=0.8,
            validation_loss=0.25,
            test=dict(accuracy=0.9),
            eta_seconds=-1,
            timestamp="tomorrow",
        )
    )
    assert point["metrics"] == {"loss": 0.8, "validation.loss": 0.25, "test.accuracy": 0.9}
    assert training.progress(point) == dict(unit="step", value=7, total=None)
    assert "eta_seconds" not in point and "timestamp" not in point
    assert training.progress(dict(step=99, steps=1))["total"] is None
    assert training.progress(dict(steps=100)) is None
    assert training.point(dict(global_step=10, stage="dev", f1=0.5))["metrics"] == {"dev.f1": 0.5}
    assert training.point(dict(stage="test", split="dev", f1=0.8))["metrics"] == {"dev.f1": 0.8}


def test_window_drops_partial_boundaries_and_unverified_or_disputed_tail():
    many = b"".join(encode(dict(step=i, loss=i + 0.1)) + b"\n" for i in range(1100))
    rows = training.logs(many, 0, False, set())
    assert rows["limited"] and rows["count"] == 1024
    assert rows["rows"][0]["step"] == 76 and rows["latest"]["step"] == 1099
    compact = training.logs(many, 1, False, set(), compact=True)
    assert compact["limited"] and not compact["rows"] and compact["count"] == 64
    assert not training.logs(b'{"step":1}\n', 1, True, set())["count"]
    assert not training.logs(b'{"step":1}' + b"\n" * 9000, 0, True, set())["count"]
    assert training.logs(b'{"step":1}', 0, True, set())["count"] == 1
    cursor = dict(identity="a", offset=11, available=11, sha256="a", verified=False)
    sealed = dict(name="stdout", identity="a", bytes=11, sha256="b", error=None)
    entry = dict(copies=dict(stdout=cursor), status=dict(files=[sealed]))
    trace = progress.stream(entry, "stdout", b'{"step":1}\n', 0, set())
    assert trace["conflict"] and not trace["count"]
    assert (
        progress.duration(
            dict(created_at="2026-01-01T00:01:00+00:00", observed_at="2026-01-01T00:00:00+00:00")
        )
        is None
    )


def follow(app, run, minutes):
    req = app.handle(
        "review",
        dict(operation="follow", params=dict(run=run, names=list(wire.LOGS), minutes=minutes)),
    )
    rounds, interval = results.FOLLOW_WINDOWS[minutes]
    assert req["window"] == dict(
        rounds=rounds, interval=interval, seconds=minutes * 60, chunk=wire.CHUNK
    )
    return app.handle("approve", dict(id=req["id"], digest=req["digest"]))["window"]


def test_long_follow_bound_to_review_replay_and_stop(peer):
    run = begin(peer)
    app = Service(peer.home)
    current = follow(app, run, 60)
    saved = current
    for i in range(18):
        item = app.reader.current
        peer.payloads["stdout"] = (
            peer.payloads.get("stdout", b"") + encode(dict(step=i, loss=1 / (i + 1))) + b"\n"
        )
        with patch.object(
            reading.time, "monotonic", return_value=max(item.after, item.deadline - 3600) + 0.1
        ):
            current = advance(app, current)
    assert current["completed"] == 18 and current["rounds"] == 120
    assert progress.inspect(peer.home, run)["sources"][0]["latest"]["step"] == 17
    with pytest.raises(Problem, match="SERIES_CLOSED"):
        advance(app, saved)
    assert app.handle("stop", dict(ticket=current["ticket"]))["outcome"] == "STOPPED"
    with pytest.raises(Problem, match="SERIES_CLOSED"):
        advance(app, current)
    assert peer.commands.count("read") == 18
    last = follow(app, run, 240)
    item = app.reader.current
    with patch.object(reading.time, "monotonic", return_value=item.deadline):
        with pytest.raises(Problem, match="SERIES_EXPIRED"):
            advance(app, last)
    assert peer.commands.count("read") == 18 and peer.commands.count("submit") == 1


def test_long_foreground_window_cannot_extend_private_authority(peer, capsys):
    run = begin(peer)
    home = peer.home
    args = dict(run=run, names=list(wire.LOGS))
    for minutes in (-1, 0, True, 3.0, 21, 300, "15", None):
        with pytest.raises(Problem, match="INVALID_WINDOW"):
            actions.preview(home, "follow", dict(args, minutes=minutes))
    for mode in ("collect", "sync", "status"):
        with pytest.raises(Problem):
            actions.preview(home, mode, dict(args, minutes=15))
    review = actions.preview(home, "follow", dict(args, minutes=15))
    until = (state.now() + timedelta(hours=1)).isoformat()
    approval = actions.Decision("private-policy", digest(review), digest("fixture"), until)
    with pytest.raises(Problem, match="OPERATOR_REQUIRED"):
        reading.Reader(home).start(review, approval)
    assert peer.commands.count("read") == 0
    finish(peer, run, notify=False)
    with patch("labmoor.operation.confirm"):
        result = call(capsys, home, "follow", "--run", run, "--minutes", "15")
    assert result["transfer"]["outcome"] == "VERIFIED"
    assert result["transfer"]["rounds"] == 45 and peer.commands.count("read") == 1


def test_reader_mutation_cannot_extend_approved_rounds(peer):
    run = begin(peer)
    app = Service(peer.home)
    ticket = follow(app, run, 3)
    item = app.reader.current
    item.rounds = 480
    for _ in range(12):
        with patch.object(
            reading.time, "monotonic", return_value=max(item.after, item.deadline - 180) + 0.1
        ):
            ticket = advance(app, ticket)
    with patch.object(reading.time, "monotonic", return_value=item.after + 0.1):
        with pytest.raises(Problem, match="SERIES_CLOSED"):
            advance(app, ticket)
    assert peer.commands.count("read") == 12 and not app.reader.current
