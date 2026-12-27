"""Synthetic offline Lightning logs, original decimal evidence and importer compatibility."""

import csv
import hashlib
import json
from io import StringIO
from typing import Any

import pytest

from labmoor.controller import lightning_csv as lightning
from labmoor.controller import series_codec
from labmoor.private import Problem, digest, encode


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _rejected(data: Any, code: str, starts: Any = ..., **options: Any) -> None:
    with pytest.raises(Problem) as caught:
        lightning.convert(data, [] if starts is ... else starts, **options)
    assert caught.value.code == code
    assert str(caught.value) == code
    assert caught.value.__context__ is caught.value.__cause__ is None


def test_sparse_split_interleaving_preserves_raw_utf8_offsets_and_all_contributions() -> None:
    source = StringIO(newline="")
    csv.writer(source, quoting=csv.QUOTE_ALL).writerows(
        [
            [
                "step",
                "epoch",
                "val/acc",
                "train_loss",
                "lr",
                "val_f1",
                "test/uar",
                '备注,"private_note"',
                "train_loss_epoch",
            ],
            ["4137", "9", "0.812", "0.123400", "", "", "0.81", "保密", "discard"],
            ["8", "4", "", "", "", "", "", 'a, ""', ""],
            ["4137", "9", "8.12E-1", "", "2.300E-6", "0.56", "", "", ""],
            ["4138", "", "", "0.321", "", "", "", "NaN", ""],
            ["4137", "", "", "", "", "0.560", "81e-2", "", "unselected"],
        ]
    )
    data = source.getvalue().removesuffix("\r\n").encode()
    review, files = lightning.convert(data, [])
    assert lightning.convert(data, []) == (review, files)
    assert list(files) == ["provenance.json", "measurements.jsonl"]
    output, proof = files[lightning.OUTPUT], files[lightning.INDEX]
    assert review["format"] == lightning.FORMAT == "lightning-csv-1"
    assert review["source"] == dict(size=len(data), sha256=_sha(data), columns=9, records=5)
    assert review["mapping"] == dict(
        step=1,
        epoch=2,
        omit_zero_lr=False,
        columns=[
            dict(column=3, split="val", metric="accuracy"),
            dict(column=4, split="train", metric="loss"),
            dict(column=5, split="train", metric="lr"),
            dict(column=6, split="val", metric="f1"),
            dict(column=7, split="test", metric="uar"),
        ],
    )
    assert review["ignored"] == dict(records=1, columns=2, cells=5, zero_lr=0)
    assert review["merged"] == 4 and review["duplicates"] == 3
    assert review["groups"] == [
        dict(segment=0, split="test", rows=1, counts=dict(epoch=1, uar=1)),
        dict(segment=0, split="train", rows=2, counts=dict(epoch=1, loss=2, lr=1)),
        dict(segment=0, split="val", rows=1, counts=dict(epoch=1, accuracy=1, f1=1)),
    ]
    assert review["output"] == dict(
        file="measurements.jsonl", size=len(output), sha256=_sha(output), rows=4
    )
    assert review["provenance"] == dict(file="provenance.json", size=len(proof), sha256=_sha(proof))
    assert review["digest"] == digest({k: v for k, v in review.items() if k != "digest"})
    assert b'"loss":0.123400,"lr":2.300E-6' in output
    assert b'"accuracy":0.812,"f1":0.56' in output
    assert output.endswith(b"\n") and b"\r" not in output
    parsed = series_codec.parse(output, "jsonl")
    assert [(p["step"], p["split"], p["values"]) for p in parsed] == [
        (4137, "train", dict(loss=0.1234, lr=2.3e-6, epoch=9)),
        (4137, "val", dict(accuracy=0.812, f1=0.56, epoch=9)),
        (4137, "test", dict(uar=0.81, epoch=9)),
        (4138, "train", dict(loss=0.321)),
    ]
    evidence = json.loads(proof)
    assert encode(evidence) == proof
    fields = [
        dict(epoch=[2, 4], loss=[2], lr=[4]),
        dict(epoch=[2, 4], accuracy=[2, 4], f1=[4, 6]),
        dict(epoch=[2], uar=[2, 6]),
        dict(loss=[5]),
    ]
    assert evidence.pop("lines") == [
        dict(line=i, sha256=_sha(raw), fields=fields[i - 1])
        for i, raw in enumerate(output.splitlines(keepends=True), 1)
    ]
    raw_lines = data.splitlines(keepends=True)
    assert evidence.pop("source_lines") == [
        dict(line=i, offset=sum(map(len, raw_lines[: i - 1])), length=len(raw), sha256=_sha(raw))
        for i, raw in enumerate(raw_lines, 1)
        if i != 3
    ]
    assert evidence == {k: v for k, v in review.items() if k not in {"digest", "provenance"}}
    for value in ("private_note", "train_loss_epoch", "保密", "discard", "NaN", "unselected"):
        assert value.encode() not in encode(review) + output + proof
    for number in (b"0.1234", b"2.300E-6", b"0.812", b'"step":4137'):
        assert number not in encode(review) + proof


def test_review_binds_ignored_rows_alias_choice_zero_option_and_restart() -> None:
    data = b"step,train_loss,tag\n1,1,\n2,,first\n3,2,\n"
    review, files = lightning.convert(data, [])
    for variant, omit in (
        (data.replace(b"first", b"other"), False),
        (data.replace(b"train_loss", b"train/loss"), False),
        (data, True),
    ):
        other, generated = lightning.convert(variant, [], omit_zero_lr=omit)
        assert generated[lightning.OUTPUT] == files[lightning.OUTPUT]
        assert generated[lightning.INDEX] != files[lightning.INDEX]
        assert review["digest"] != other["digest"]
    assert lightning.convert(data, [4])[0]["digest"] != review["digest"]


@pytest.mark.parametrize("separator", ["_", "/"])
def test_complete_default_vocabulary_and_split_order(separator: str) -> None:
    metrics = ["loss", "accuracy", "f1", "uar", "lr", "samples", "elapsed_s"]
    names = [s + separator + m for s in ("test", "val", "train") for m in metrics]
    data = ("step," + ",".join(names) + "\n0" + ",1" * len(names)).encode()
    review, files = lightning.convert(data, [])
    assert review["mapping"]["epoch"] is None
    points = series_codec.parse(files[lightning.OUTPUT], "jsonl")
    assert [p["split"] for p in points] == ["train", "val", "test"]
    assert all(p["values"] == dict.fromkeys(metrics, 1) for p in points)


def test_manual_columns_replace_aliases_and_canonicalize_to_physical_order() -> None:
    data = (
        "val_acc,epoch,step,val_accuracy,指标/a,train_loss_step\nprivate,1,5,0.7,0.3,91%".encode()
    )
    _rejected(data, "LIGHTNING_MAPPING")
    maps = ["5:train:loss", "4:test:accuracy"]
    review, files = lightning.convert(data, [], mappings=maps)
    assert lightning.convert(data, [], mappings=maps[::-1]) == (review, files)
    assert maps == ["5:train:loss", "4:test:accuracy"]
    assert review["mapping"] == dict(
        epoch=2,
        step=3,
        columns=[
            dict(column=4, split="test", metric="accuracy"),
            dict(column=5, split="train", metric="loss"),
        ],
        omit_zero_lr=False,
    )
    assert review["ignored"] == dict(columns=2, records=0, cells=2, zero_lr=0)
    assert b"private" not in encode(review) + b"".join(files.values())
    assert [r["values"] for r in series_codec.parse(files[lightning.OUTPUT], "jsonl")] == [
        dict(epoch=1, loss=0.3),
        dict(epoch=1, accuracy=0.7),
    ]


@pytest.mark.parametrize(
    "specs",
    [
        [],
        ["1:train:loss"],
        ["2:test:f1"],
        ["0:val:loss"],
        ["5:val:accuracy"],
        ["3:VAL:loss"],
        ["3:val:acc"],
        ["3:val:epoch"],
        ["3:val:step"],
        ["3:other:loss"],
        ["3:val:loss:extra"],
        ["3:val:loss", "3:test:loss"],
        ["3:val:uar", "4:val:uar"],
        ["03:train:loss"],
        ["３:train:loss"],
        ["+3:train:loss"],
        ["3:train:loss "],
        ["3:train:loss\n"],
        ["3: train:loss"],
        [None],
        [True],
        [3],
        "3:train:loss",
        ["9" * 5000 + ":train:loss"],
        ["3:train:loss"] * 129,
    ],
)
def test_mapping_is_a_closed_one_based_selection(specs: Any) -> None:
    _rejected(b"step,epoch,train_loss,lr\n2,1,0,0.1", "LIGHTNING_MAPPING", mappings=specs)


@pytest.mark.parametrize(
    "header",
    [
        b"step,loss,acc,train_loss_step,train_loss_epoch,TRAIN_uar,val/acc/dataloader_idx_0",
        b"step,train_lr,lr",
        b"step,val/accuracy,val_acc",
        b"step,test_f1,test/f1",
    ],
)
def test_never_guess_or_choose_between_aliases(header: bytes) -> None:
    _rejected(header, "LIGHTNING_MAPPING")


@pytest.mark.parametrize(
    "bad",
    [
        b"",
        b"\xef\xbb\xbfstep,lr\n1,1",
        b"step,lr\r1,1",
        b"step,lr\n1,1\r",
        b"step,lr\n\n1,1",
        b"step,lr\n  \n1,1",
        b"step,lr\n1,1\n\n",
        b'step,lr,"bad"tail\n1,1,private',
        b'step,lr,un"quoted\n1,1,private',
        b'step,lr,notes\n1,1,private"text',
        b'step,lr,notes\n1,1,"private" ',
        b'step,lr,notes\n1,1,"private',
        b'step,lr,notes\n1,1,"private""',
        b'step,lr,notes\n1,1,"private\nmore"',
        b'step,lr,notes\n1,1,"private\rmore"',
        b"step,lr,notes\n1,1,private\x00",
        b"step,lr,notes\n1,1,private\t",
        b"step,lr,notes\n1,1,private\x7f",
        b"step,lr,notes\n1,1,private\xc2\x85",
        b"step,lr,notes\n1,1,private\xff",
    ],
)
def test_strict_csv_including_discarded_fields_never_chains_input_errors(bad: bytes) -> None:
    _rejected(bad, "LIGHTNING_FORMAT")


@pytest.mark.parametrize(
    "bad",
    [
        b"lr,private\n0.1,x",
        b'step,"step",lr\n1,1,1',
        b"step,epoch,epoch,lr\n1,1,1,1",
        b'step,lr,"a,b","a,b"\n1,1,x,y',
        b"step,lr\n1,1,",
        b"step,lr\n1",
    ],
)
def test_require_correct_width_step_and_unique_decoded_headers(bad: bytes) -> None:
    _rejected(bad, "LIGHTNING_FIELDS")


@pytest.mark.parametrize(
    "raw",
    [
        b"step,lr",
        b"step,lr\n1,",
        b'step,epoch,lr\n1,8,""',
        b"step,lr\n1,-0.0",
    ],
)
def test_empty_or_omitted_fields_never_emit_an_epoch_only_row(raw: bytes) -> None:
    _rejected(raw, "SERIES_EMPTY", omit_zero_lr=True)


@pytest.mark.parametrize(
    "token",
    [b"01", b"-0", b"2.0", b"0.5", b"1E0", b" 2", b"2 ", b"9007199254740992", b"null"],
)
def test_unsigned_safe_counters_are_checked_even_without_other_metrics(token: bytes) -> None:
    _rejected(b"step,lr\n1,1\n" + token + b",", "SERIES_NUMBER")
    _rejected(b"step,epoch,lr\n0,0,1\n1," + token + b",", "SERIES_NUMBER")
    _rejected(b"step,val_samples\n0,1\n0," + token, "SERIES_NUMBER")


def test_every_record_needs_a_step_and_safe_integer_limits_are_inclusive() -> None:
    _rejected(b"step,lr\n,1", "SERIES_NUMBER")
    _rejected(b'step,lr\n0,1\n"",', "SERIES_NUMBER")
    limit = 2**53 - 1
    data = f"epoch,step,train_samples\n{limit},{limit},{limit}".encode()
    _, files = lightning.convert(data, [])
    (point,) = series_codec.parse(files[lightning.OUTPUT], "jsonl")
    assert point["step"] == limit and point["values"] == dict(epoch=limit, samples=limit)


def test_decimal_duplicates_must_agree_before_rounding_and_each_must_be_valid() -> None:
    raw = b"step,train_loss\n0,0.1234567890123456789012345678901234567890\n0,"
    _rejected(raw + b"0.1234567890123456789012345678901234567889", "LIGHTNING_CONFLICT")
    _rejected(b"step,val_f1\n1,1\n1,1.00000000000000000001", "SERIES_NUMBER")
    _rejected(b"step,val_uar\n1,0\n1,1e-900", "SERIES_NUMBER")
    _rejected(b"step,val_acc\n1,1\n1,100", "SERIES_NUMBER")
    _rejected(b"step,epoch,train_loss,lr\n1,1,1,\n1,2,,0.1", "LIGHTNING_CONFLICT")
    data = raw + b"123456789012345678901234567890123456789E-39"
    review, files = lightning.convert(data, [])
    assert review["duplicates"] == review["merged"] == 1
    assert b"0.1234567890123456789012345678901234567890" in files[lightning.OUTPUT]


@pytest.mark.parametrize(
    "token",
    [
        b"-0.001",
        b"-1e-900",
        b"1e-900",
        b"1e900",
        b"0.1 ",
        b".1",
        b"+1",
        b"true",
        b"null",
        b"Infinity",
        b"NaN",
        b"01",
        b"1.",
        b"1_0",
        b"0." + b"0" * 63,
        b'"0.1,2"',
        b'"1""2"',
        b"=private()",
        "１".encode(),
    ],
)
def test_invalid_selected_tokens_do_not_survive_merging_or_zero_omission(token: bytes) -> None:
    _rejected(b"step,lr\n1,1\n1," + token, "SERIES_NUMBER", omit_zero_lr=True)
    _rejected(b"step,train_loss\n1,0\n1," + token, "SERIES_NUMBER")


def test_opt_in_only_omits_mathematical_zero_lr_and_preserves_every_other_token() -> None:
    zero = b"0e" + b"9" * 62
    data = (
        b"step,lr,val_lr,train_loss\n0,0,-0.0,0\n0,,,"
        + zero
        + b"\n1,,,-0\n2,-0.0E+4,"
        + zero
        + b",\n3,5e-324,0.0004,1"
    )
    _rejected(data, "SERIES_NUMBER")
    review, files = lightning.convert(data, [], omit_zero_lr=True)
    assert review["ignored"] == dict(records=1, columns=0, cells=0, zero_lr=4)
    assert review["duplicates"] == 1
    assert review["mapping"]["omit_zero_lr"] is True
    output = files[lightning.OUTPUT]
    assert b'"loss":-0' in output and b'"lr":5e-324' in output
    assert [p["values"] for p in series_codec.parse(output, "jsonl")] == [
        dict(loss=0),
        dict(loss=0),
        dict(loss=1, lr=5e-324),
        dict(lr=0.0004),
    ]
    _rejected(data, "LIGHTNING_RESTART", [5], omit_zero_lr=True)


def test_restart_on_physical_lines_keeps_independent_split_and_epoch_cursors() -> None:
    data = b"epoch,step,train_loss,val_f1\n9,100,1,\n2,1,,0.8\n1,0,,\n0,0,1,0.5\n0,0,1,\n1,0,,0.9"
    _rejected(data, "SERIES_ORDER")
    starts = [5, 7]
    review, files = lightning.convert(data, starts)
    starts.clear()
    assert review["restart_at"] == [5, 7] and review["merged"] == 1
    assert [
        (p["segment"], p["split"], p["step"], p["values"]["epoch"])
        for p in series_codec.parse(files[lightning.OUTPUT], "jsonl")
    ] == [
        (0, "train", 100, 9),
        (0, "val", 1, 2),
        (1, "train", 0, 0),
        (1, "val", 0, 0),
        (2, "val", 0, 1),
    ]


@pytest.mark.parametrize("starts", [[1], [2], [3], [5], [4, 4], [4, 3], [4.0], [True], None, "4"])
def test_restart_lines_must_exist_in_order_and_contribute(starts: Any) -> None:
    _rejected(b"step,lr\n0,1\n1,\n2,1", "LIGHTNING_RESTART", starts)


def test_restart_cannot_hide_an_empty_first_segment() -> None:
    _rejected(b"step,lr\n0,\n1,1", "LIGHTNING_RESTART", [3])


@pytest.mark.parametrize(
    "raw",
    [
        b"step,lr\n1,1\n2,1\n1,1",
        b"step,epoch,val_f1\n0,1,1\n1,,1\n2,0,1",
        b"step,test_samples,test_loss\n0,4,\n1,,1\n2,3,",
        b"step,train_elapsed_s,train_loss\n0,5.1,\n1,,1\n2,5,",
    ],
)
def test_no_hidden_order_reversal_in_segment_even_with_missing_counters(raw: bytes) -> None:
    _rejected(raw, "SERIES_ORDER")


def test_request_types_are_exact() -> None:
    _rejected(b"step,lr\n0,1", "INVALID_REQUEST", omit_zero_lr=1)
    _rejected(bytearray(b"step,lr\n0,1"), "INVALID_REQUEST")


def test_byte_and_column_bounds_include_physical_terminators() -> None:
    header = b"step,lr,extra\r\n"
    line = b"1,1," + b"x" * (lightning.MAX_LINE - 6) + b"\r\n"
    # The last line has a shorter free-text cell and the same numeric prefix.
    data = header + line * 255 + b"1,1," + line[len(header) + 4 :]
    assert len(data) == lightning.MAX_SOURCE == 4 * 1024**2
    review, _ = lightning.convert(data, [])
    assert review["source"]["records"] == 256
    _rejected(data + b"\n", "LIGHTNING_LIMIT")
    _rejected(header + line[:-3] + "é\r\n".encode(), "LIGHTNING_LIMIT")
    wide = b"step,lr" + b"".join(f",x{n}".encode() for n in range(126))
    assert lightning.convert(wide + b"\n0,1" + b"," * 126, [])[0]["source"]["columns"] == 128
    last = wide + b"\n0," + b"," * 126 + b"1"
    selected, _ = lightning.convert(last, [], mappings=["128:val:accuracy"])
    assert selected["mapping"]["columns"] == [dict(column=128, split="val", metric="accuracy")]
    _rejected(wide + b",one_more", "LIGHTNING_LIMIT")


def test_source_and_output_row_counts_have_independent_limits() -> None:
    data = b"step,lr\n" + b"1,\n" * 16383 + b"2,1\n"
    assert lightning.convert(data, [])[0]["ignored"]["records"] == 16383
    _rejected(data + b"2,\n", "LIGHTNING_LIMIT")
    data = b"step,lr\n" + b"".join(f"{n},1\n".encode() for n in range(8192))
    assert lightning.convert(data, [])[0]["output"]["rows"] == 8192
    _rejected(data + b"8192,1", "SERIES_LIMIT")


def test_jsonl_limit_is_inclusive_and_counts_final_lf() -> None:
    # Four-digit steps with this schema use 66 bytes besides the three metric tokens.
    template = b'{"step":1000,"segment":0,"split":"val","loss":,"accuracy":,"f1":}\n'
    tokens = [b"0." + b"1" * n for n in (62, 61, 61)]
    assert len(template) + sum(map(len, tokens)) == 256
    payload = b",".join(tokens)
    data = b"step,val_loss,val_accuracy,val_f1\n" + b"\n".join(
        str(n).encode() + b"," + payload for n in range(1000, 5096)
    )
    assert len(lightning.convert(data, [])[1][lightning.OUTPUT]) == 4096 * 256 == 1024**2
    _rejected(data + b"1", "SERIES_LIMIT")


def test_series_groups_and_origins_are_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    data = b"step,lr\n" + b"0,1\n" * 32
    assert len(lightning.convert(data, list(range(3, 34)))[0]["groups"]) == 32
    _rejected(data + b"0,1", "LIGHTNING_RESTART", list(range(3, 35)))
    _rejected(b"step,lr,val_lr,test_lr\n" + b"0,1,1,1\n" * 11, "SERIES_LIMIT", list(range(3, 13)))
    assert lightning.MAX_INDEX == 8 * 1024**2
    expected = lightning.convert(data, [])
    length = len(expected[1][lightning.INDEX])
    monkeypatch.setattr(lightning, "MAX_INDEX", length)
    assert lightning.convert(data, []) == expected
    monkeypatch.setattr(lightning, "MAX_INDEX", length - 1)
    _rejected(data, "LIGHTNING_LIMIT")
