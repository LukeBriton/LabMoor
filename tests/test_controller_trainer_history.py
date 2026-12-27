"""Numeric fidelity and provenance for a deliberately small Trainer field map."""

import json

import pytest

from labmoor.controller import series_codec
from labmoor.controller import trainer_history as trainer
from labmoor.private import Problem, digest, encode
from labmoor.snapshot.policy import hash_bytes

SINGLE = b'{"step":0,"loss":0.1}'


def history(*entries):
    return b'{"log_history":[' + b",".join(entries) + b"]}"


def test_mixed_records_keep_numeric_text_and_link_every_output_line_to_its_record():
    raw = (
        rb'{"callback":{"memo":["ignore \"[}","never-copy"]},"log_history":['
        rb'{"step":1,"train_loss":0.5},'
        rb'{"step":3137,"epoch":0.50,"loss":0.348100,"learning_rate":2.400E-06,'
        rb'"eval_loss":0.61,"eval_accuracy":0.798,"eval_f1":null,"note":"do not join"},'
        rb'{"step":3138,"epoch":1e0,"loss":-0.0,"eval_uar":0,"eval_f1":1},'
        rb'{"step":3139,"epoch":1.00000000000000001,"loss":0.34}]}'
    )
    review, files = trainer.convert(raw, [])
    assert trainer.convert(raw, []) == (review, files)
    output, proof = files[trainer.OUTPUT], files[trainer.INDEX]
    assert review["source"] == dict(size=len(raw), sha256=hash_bytes(raw), records=4)
    assert review["ignored"] == dict(
        records=1, fields=2, fractional_epochs=2, null_values=1, top_level_fields=1
    )
    assert review["groups"] == [
        dict(segment=0, split="train", rows=3, counts=dict(epoch=1, loss=3, lr=1)),
        dict(segment=0, split="val", rows=2, counts=dict(epoch=1, loss=1, accuracy=1, f1=1, uar=1)),
    ]
    assert review["mapping"]["train"]["learning_rate"] == "lr"
    assert review["mapping"]["val"]["eval_accuracy"] == "accuracy"
    assert review["output"] == dict(
        file="measurements.jsonl", size=len(output), sha256=hash_bytes(output), rows=5
    )
    assert review["provenance"] == dict(
        file="provenance.json", size=len(proof), sha256=hash_bytes(proof)
    )
    assert review["digest"] == digest({k: v for k, v in review.items() if k != "digest"})
    parsed = series_codec.parse(output, "jsonl")
    assert [p["values"] for p in parsed] == [
        {"loss": 0.3481, "lr": 2.4e-6},
        {"loss": 0.61, "accuracy": 0.798},
        {"loss": 0.0, "epoch": 1},
        {"epoch": 1, "uar": 0, "f1": 1},
        {"loss": 0.34},
    ]
    assert b'"loss":0.348100,"lr":2.400E-06' in output
    assert output.endswith(b"\n") and b"\r" not in output
    evidence = json.loads(proof)
    assert evidence.pop("lines") == [
        dict(line=i, record=n, sha256=parsed[i - 1]["sha256"])
        for i, n in enumerate((2, 2, 3, 3, 4), 1)
    ]
    assert evidence == {k: v for k, v in review.items() if k not in {"digest", "provenance"}}
    for token in (b"callback", b"never-copy", b"do not join", b"train_loss", b"note"):
        assert token not in encode(review) + proof + output
    for token in (b"0.3481", b"2.400E-06", b"0.798", b'"step":3137'):
        assert token not in encode(review) + proof


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"\xef\xbb\xbf" + history(SINGLE), "TRAINER_FORMAT"),
        (history(SINGLE) + b"\xff", "TRAINER_FORMAT"),
        (b"[]", "TRAINER_FORMAT"),
        (b'{"logs":[]}', "TRAINER_FORMAT"),
        (b'{"log_history":{}}', "TRAINER_FORMAT"),
        (history(b"null"), "TRAINER_FORMAT"),
        (history(b"[]"), "TRAINER_FORMAT"),
        (history(SINGLE) + history(SINGLE), "TRAINER_FORMAT"),
        (b'{"log_history":[],"log_history":[]}', "TRAINER_DUPLICATE"),
        (history(rb'{"step":1,"loss":0,"\u006coss":1}'), "TRAINER_DUPLICATE"),
        (history(b'{"ignored":{"x":1,"x":2}}'), "TRAINER_DUPLICATE"),
        (history(b'{"step":1,"split":"test","loss":0.5}'), "TRAINER_FIELDS"),
        (history(b'{"step":1,"segment":2,"loss":0.5}'), "TRAINER_FIELDS"),
        (history(), "SERIES_EMPTY"),
        (history(b'{"step":1,"epoch":1,"loss":null,"train_loss":0.1}'), "SERIES_EMPTY"),
        (history(b'{"step":2,"extra":NaN}', SINGLE), "TRAINER_NUMBER"),
        (history(b'{"step":2,"extra":Infinity}', SINGLE), "TRAINER_NUMBER"),
        (history(b'{"step":2,"extra":-Infinity}', SINGLE), "TRAINER_NUMBER"),
        (history(b'{"loss":1}'), "TRAINER_STEP"),
        (history(b'{"step":null,"loss":1}'), "TRAINER_STEP"),
        (history(b'{"step":"1","loss":1}'), "TRAINER_STEP"),
        (history(b'{"step":true,"loss":1}'), "TRAINER_STEP"),
        (history(b'{"step":-0,"loss":1}'), "TRAINER_STEP"),
        (history(b'{"step":1.0,"loss":1}'), "TRAINER_STEP"),
        (history(b'{"step":1e0,"loss":1}'), "TRAINER_STEP"),
        (history(b'{"step":9007199254740992,"loss":1}'), "TRAINER_STEP"),
    ],
)
def test_reject_ambiguous_or_unsupported_documents(data, code):
    with pytest.raises(Problem, match=f"^{code}$") as caught:
        trainer.convert(data, [])
    assert caught.value.__context__ is None and caught.value.__cause__ is None


@pytest.mark.parametrize(
    ("field", "code"),
    [
        ('"loss":"private text"', "TRAINER_NUMBER"),
        ('"loss":false', "TRAINER_NUMBER"),
        ('"loss":[1]', "TRAINER_NUMBER"),
        ('"eval_f1":{"metric":1}', "TRAINER_NUMBER"),
        ('"loss":-1e-400', "TRAINER_NUMBER"),
        ('"eval_uar":1e400', "TRAINER_NUMBER"),
        ('"loss":' + "1" * 65, "TRAINER_NUMBER"),
        ('"loss":-0.1', "SERIES_NUMBER"),
        ('"eval_loss":-1', "SERIES_NUMBER"),
        ('"learning_rate":0', "SERIES_NUMBER"),
        ('"learning_rate":-1e-6', "SERIES_NUMBER"),
        ('"eval_accuracy":74', "SERIES_NUMBER"),
        ('"eval_f1":1.00000000000000000000000000000001', "SERIES_NUMBER"),
        ('"eval_uar":-0.1', "SERIES_NUMBER"),
        ('"loss":1,"epoch":false', "TRAINER_NUMBER"),
        ('"loss":1,"epoch":-0.0', "TRAINER_NUMBER"),
        ('"loss":1,"epoch":-0.2', "TRAINER_NUMBER"),
        ('"loss":1,"epoch":9007199254740991.1', "TRAINER_NUMBER"),
        ('"loss":1,"epoch":0e' + "9" * 56, "TRAINER_NUMBER"),
    ],
)
def test_no_coercion_rounding_or_percent_guessing(field, code):
    raw = history(b'{"step":0,' + field.encode() + b"}")
    with pytest.raises(Problem, match=f"^{code}$") as caught:
        trainer.convert(raw, [])
    assert caught.value.__context__ is None and caught.value.__cause__ is None


def test_exact_integer_limits_and_escaped_brackets_in_discarded_text():
    text = '[{",\\"}]' * 100
    entry = dict(step=2**53 - 1, loss=0, epoch=2**53 - 1, memo=text)
    raw = history(encode(entry))
    _, files = trainer.convert(raw, [])
    (point,) = series_codec.parse(files[trainer.OUTPUT], "jsonl")
    assert point["step"] == point["values"]["epoch"] == 2**53 - 1


@pytest.mark.parametrize(
    ("first", "second", "code"),
    [
        (b'{"step":5,"loss":1}', b'{"step":5,"learning_rate":0.1}', "SERIES_ORDER"),
        (b'{"step":5,"loss":1}', b'{"step":4,"eval_loss":1}', "TRAINER_ORDER"),
        (
            b'{"step":5,"epoch":0.8,"eval_loss":1}',
            b'{"step":6,"epoch":0.6,"loss":1}',
            "TRAINER_ORDER",
        ),
    ],
)
def test_only_an_explicit_segment_can_restart_counters(first, second, code):
    raw = history(first, b'{"train_runtime":1}', second)
    with pytest.raises(Problem, match=code):
        trainer.convert(raw, [])
    review, files = trainer.convert(raw, [3])
    points = series_codec.parse(files[trainer.OUTPUT], "jsonl")
    assert [p["segment"] for p in points] == [0, 1]
    assert review["restart_at"] == [3]
    assert [row["record"] for row in json.loads(files[trainer.INDEX])["lines"]] == [1, 3]


@pytest.mark.parametrize("starts", [[0], [1], [2], [3], [4, 4], [5, 4], [6], [True]])
def test_restarts_must_partition_emitted_history_records_in_order(starts):
    raw = history(b"{}", SINGLE, b"{}", b'{"step":1,"loss":1}', b'{"step":2,"loss":1}')
    with pytest.raises(Problem, match="TRAINER_RESTART"):
        trainer.convert(raw, starts)


def test_source_limits_apply_even_to_discarded_metadata():
    for raw in (
        b" " * trainer.MAX_SOURCE + history(SINGLE),
        history(*([b"{}"] * (trainer.MAX_RECORDS + 1))),
        history(b'{"extra":' + b"[" * 30 + b"0" + b"]" * 30 + b"}", SINGLE),
        history(b'{"extra":[' + b"0," * 262144 + b"0]}", SINGLE),
    ):
        with pytest.raises(Problem, match="TRAINER_LIMIT"):
            trainer.convert(raw, [])
    valid = history(SINGLE)
    review, _ = trainer.convert(valid.ljust(trainer.MAX_SOURCE), [])
    assert review["source"]["size"] == trainer.MAX_SOURCE


def test_importer_limits_for_emitted_rows_bytes_and_groups():
    entries = [encode(dict(step=i, loss=0)) for i in range(8193)]
    review, _ = trainer.convert(history(*entries[:-1]), [])
    assert review["output"]["rows"] == 8192
    with pytest.raises(Problem, match="SERIES_LIMIT"):
        trainer.convert(history(*entries), [])
    value = b"0." + b"1" * 62
    metrics = b',"eval_loss":' + value + b',"eval_accuracy":' + value + b',"eval_uar":' + value
    large = history(*(b'{"step":%d' % i + metrics + b"}" for i in range(4400)))
    with pytest.raises(Problem, match="SERIES_LIMIT"):
        trainer.convert(large, [])
    both = history(*(encode(dict(step=i, loss=0, eval_loss=1)) for i in range(17)))
    with pytest.raises(Problem, match="SERIES_LIMIT"):
        trainer.convert(both, list(range(2, 18)))


@pytest.mark.parametrize("zero", ["0", "0.0", "0e-8", "-0", "-0.000E+9", "0e-" + "9" * 61])
def test_only_explicit_option_may_omit_exact_zero_rates(zero):
    raw = history(
        b'{"step":1,"loss":0,"learning_rate":' + zero.encode() + b"}",
        b'{"step":1,"eval_loss":0,"eval_f1":0}',
    )
    with pytest.raises(Problem, match="SERIES_NUMBER"):
        trainer.convert(raw, [])
    preview, files = trainer.convert(raw, [], omit_zero_lr=True)
    proof = json.loads(files[trainer.INDEX])
    assert preview["mapping"]["omit_zero_lr"] is proof["mapping"]["omit_zero_lr"] is True
    assert preview["ignored"]["zero_lr"] == proof["ignored"]["zero_lr"] == 1
    assert preview["ignored"]["null_values"] == 0
    assert [point["values"] for point in series_codec.parse(files[trainer.OUTPUT], "jsonl")] == [
        {"loss": 0.0},
        {"loss": 0.0, "f1": 0.0},
    ]


@pytest.mark.parametrize(
    ("bad", "code"),
    [
        ("-1", "SERIES_NUMBER"),
        ("-5e-324", "SERIES_NUMBER"),
        ("1e-400", "TRAINER_NUMBER"),
        ("-1e-400", "TRAINER_NUMBER"),
        ("0." + "0" * 63, "TRAINER_NUMBER"),
        ('"0.0"', "TRAINER_NUMBER"),
        ("false", "TRAINER_NUMBER"),
        ("NaN", "TRAINER_NUMBER"),
        ("1e999", "TRAINER_NUMBER"),
        ('0,"learning_rate":0', "TRAINER_DUPLICATE"),
    ],
)
def test_omission_never_masks_invalid_rates(bad, code):
    raw = history(b'{"step":1,"loss":1,"learning_rate":' + bad.encode() + b"}")
    with pytest.raises(Problem, match=f"^{code}$"):
        trainer.convert(raw, [], omit_zero_lr=True)


def test_zero_only_steps_preserve_other_splits_and_record_indices_across_restart():
    raw = history(
        b'{"step":7,"loss":0.1,"learning_rate":5e-324}',
        b'{"step":8,"learning_rate":0,"eval_uar":0.9}',
        b'{"step":9,"epoch":0.5,"learning_rate":0}',
        b'{"step":0,"loss":0.4,"learning_rate":0,"eval_loss":0.7}',
        b'{"step":1,"loss":0.3,"learning_rate":null}',
    )
    with pytest.raises(Problem, match="TRAINER_ORDER"):
        trainer.convert(raw, [], omit_zero_lr=True)
    with pytest.raises(Problem, match="TRAINER_RESTART"):
        trainer.convert(raw, [3], omit_zero_lr=True)
    review, files = trainer.convert(raw, [4], omit_zero_lr=True)
    assert review["ignored"] == dict(
        records=1, zero_lr=3, null_values=1, fractional_epochs=1, fields=0, top_level_fields=0
    )
    points = series_codec.parse(files[trainer.OUTPUT], "jsonl")
    assert [(p["segment"], p["split"]) for p in points] == [
        (0, "train"),
        (0, "val"),
        (1, "train"),
        (1, "val"),
        (1, "train"),
    ]
    assert points[0]["values"]["lr"] == 5e-324
    assert all("lr" not in p["values"] for p in points[1:])
    assert [row["record"] for row in json.loads(files[trainer.INDEX])["lines"]] == [1, 2, 4, 4, 5]


def test_omission_cannot_produce_empty_jsonl_or_mask_invalid_other_metrics():
    duplicate = b'{"step":1,"loss":0,"learning_rate":0}'
    for raw, error in (
        (history(b'{"step":1,"epoch":1.0,"learning_rate":0}'), "SERIES_EMPTY"),
        (history(b'{"step":1,"eval_f1":13,"learning_rate":0}'), "SERIES_NUMBER"),
        (history(b'{"step":1,"loss":-1,"learning_rate":0}'), "SERIES_NUMBER"),
        (history(duplicate, duplicate), "SERIES_ORDER"),
    ):
        with pytest.raises(Problem, match=error):
            trainer.convert(raw, [], omit_zero_lr=True)
    with pytest.raises(Problem, match="INVALID_REQUEST"):
        trainer.convert(history(SINGLE), [], omit_zero_lr=1)
