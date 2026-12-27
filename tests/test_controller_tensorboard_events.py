"""The event-to-row projection must explain every decision without echoing private text."""

import json
import struct
from hashlib import sha256

import pytest
from test_controller_file_preview import block, open_slot, options

from labmoor.controller import file_preview, series_codec
from labmoor.controller import tensorboard_events as events
from labmoor.private import Problem, digest, encode
from labmoor.research import scalars

message = scalars._message
header = scalars.frame(message(3, b"brain.Event:2"))
hidden = "私有/record-with-personal-details"
private = hidden.encode()
media = message(1, message(1, private) + message(4, b"ignored"))
graph = scalars.frame(message(4, private))


def point(tag, number):
    return message(1, message(1, tag.encode()) + b"\x15" + struct.pack("<f", number))


def precise(tag, number):
    tensor = b"\x08\x02" + message(6, struct.pack("<d", number))
    return message(1, message(1, tag.encode()) + message(8, tensor))


def frame(step, *values):
    return scalars.frame(b"\x10" + scalars._varint(step) + message(5, b"".join(values)))


def full():
    return b"".join(
        [
            header,
            graph,
            frame(
                0,
                media,
                point(hidden, 3),
                point("Loss/train", 0.125),
                precise("val/accuracy", 0.79),
            ),
            frame(0, point("Loss/train", 0.125), precise("train/lr", 0.00001)),
            frame(
                1, point("train_epoch", 1), point("train_samples", 8), point("Loss/train", 0.0625)
            ),
            frame(1, precise("val/accuracy", 0.9), point("train/lr", 0.0)),
        ]
    )


def test_catalog_preserves_physical_frame_positions_and_does_not_list_metadata():
    data = full()
    review = events.catalog(data)
    assert review.pop("digest") == digest(review)
    assert review["format"] == "tensorboard-catalog-1"
    assert review["source"] == dict(
        size=len(data), records=6, tags=6, sha256=sha256(data).hexdigest()
    )
    assert review["ignored"] == dict(events=1, values=1)
    assert [row["name"] for row in review["tags"]] == [
        None,
        "Loss/train",
        "val/accuracy",
        "train/lr",
        "train_epoch",
        "train_samples",
    ]
    assert review["tags"][0] == dict(
        tag=1, name=None, count=1, first=3, last=3, sha256=sha256(private).hexdigest()
    )
    assert review["tags"][1]["count"] == 3
    assert review["tags"][1]["last"] == 5
    assert hidden not in json.dumps(review, ensure_ascii=False)


def test_every_emitted_scalar_links_to_the_original_value_location_and_frame_bytes():
    data = full()
    preview, files = events.convert(data, [], omit_zero_lr=True)
    assert preview.pop("digest") == digest(preview)
    assert preview["ignored"] == dict(events=1, values=1, unmapped=1, zero_lr=1)
    assert preview["merged"] == 1 and preview["duplicates"] == 1
    assert [(x["split"], x["rows"]) for x in preview["groups"]] == [("train", 2), ("val", 2)]
    points = series_codec.parse(files[events.OUTPUT], "jsonl")
    assert [row["values"] for row in points] == [
        dict(lr=0.00001, loss=0.125),
        dict(accuracy=0.79),
        dict(epoch=1, loss=0.0625, samples=8),
        dict(accuracy=0.9),
    ]
    assert sha256(files[events.INDEX]).hexdigest() == preview.pop("provenance")["sha256"]
    proof = json.loads(files[events.INDEX])
    lines = proof.pop("lines")
    frames = proof.pop("source_frames")
    assert proof == preview
    assert [row["frame"] for row in frames] == [3, 4, 5, 6]
    for origin in frames:
        start = origin["offset"]
        raw = data[start : start + origin["length"]]
        assert sha256(raw).hexdigest() == origin["sha256"]
    for row, line in zip(points, lines, strict=True):
        assert row["line"] == line["line"] and row["sha256"] == line["sha256"]
        assert row["values"].keys() == line["fields"].keys()
    assert lines[0]["fields"]["loss"] == [
        dict(frame=3, index=3, tag=2, encoding="simple32"),
        dict(frame=4, index=1, tag=2, encoding="simple32"),
    ]
    assert lines[1]["fields"]["accuracy"] == [dict(frame=3, index=4, tag=3, encoding="tensor64")]
    assert hidden not in json.dumps(lines, ensure_ascii=False)
    assert b"personal-details" not in b"".join(files.values()) + encode(preview)


def test_ambiguous_mappings_never_replace_earlier_values():
    data = header + frame(7, point("train/acc", 0.5)) + frame(8, point("Accuracy/train", 0.75))
    with pytest.raises(Problem, match="TENSORBOARD_MAPPING"):
        events.convert(data, [])
    preview, files = events.convert(data, [], mappings=["1:train:accuracy"])
    assert preview["ignored"]["unmapped"] == 1
    assert len(series_codec.parse(files[events.OUTPUT], "jsonl")) == 1
    other, _ = events.convert(data, [], mappings=["2:train:accuracy"])
    assert other["digest"] != preview["digest"]


@pytest.mark.parametrize(
    "bad",
    [
        [],
        {},
        ["1:val:loss", "1:val:lr"],
        ["1:val:loss", "2:val:loss"],
        ["7:val:loss"],
        ["1:eval:loss"],
        ["0:val:loss"],
        ["01:val:loss"],
        ["1:val:acc"],
        [" 1:val:loss"],
        ["1:val:loss\n"],
        ["1:VAL:LOSS"],
        [True],
        [["1:val:loss"]],
    ],
)
def test_mapping_replaces_all_defaults_and_must_match_the_catalog(bad):
    with pytest.raises(Problem, match="TENSORBOARD_MAPPING"):
        events.convert(full(), [], mappings=bad)


def test_unknown_tag_can_be_selected_only_by_exact_ordinal():
    data = full()
    preview, files = events.convert(data, [], mappings=["1:test:epoch"])
    assert preview["mapping"]["tags"] == [
        dict(tag=1, split="test", metric="epoch", sha256=sha256(private).hexdigest())
    ]
    assert preview["ignored"]["unmapped"] == 9
    assert json.loads(files[events.OUTPUT]) == dict(step=0, epoch=3, segment=0, split="test")
    assert b"personal-details" not in files[events.INDEX]


def test_step_restarts_use_physical_frames_and_never_sort_away_a_reset():
    data = header + frame(5, point("train_loss", 1)) + graph + frame(0, point("train_loss", 2))
    with pytest.raises(Problem, match="SERIES_ORDER"):
        events.convert(data, [])
    result, files = events.convert(data, [4])
    assert result["restart_at"] == [4]
    assert [json.loads(row)["step"] for row in files[events.OUTPUT].splitlines()] == [5, 0]
    assert [g["segment"] for g in result["groups"]] == [0, 1]


@pytest.mark.parametrize("bad", [[True], [2], [1], [0], [3], [7], [4, 3], [4, 4], [16385], (3,)])
def test_restart_requires_an_existing_preceding_and_new_observation(bad):
    data = header + frame(1, point("train_loss", 1)) + graph + frame(2, point("train_loss", 2))
    with pytest.raises(Problem, match="TENSORBOARD_RESTART"):
        events.convert(data, bad)


def test_conflict_in_different_precisions_is_not_rounded_away():
    data = header + frame(1, point("val/loss", 0.5), precise("val/loss", 0.5 + 2**-50))
    with pytest.raises(Problem, match="TENSORBOARD_CONFLICT"):
        events.convert(data, [])


@pytest.mark.parametrize(
    ("tag", "n", "code"),
    [
        ("val_loss", -1, "SERIES_NUMBER"),
        ("val/acc", 1 + 2**-50, "SERIES_NUMBER"),
        ("train_samples", 1.5, "TENSORBOARD_NUMBER"),
        ("test/epoch", 2**53, "TENSORBOARD_NUMBER"),
        ("lr", 0, "SERIES_NUMBER"),
        ("lr", -0.1, "SERIES_NUMBER"),
    ],
)
def test_values_must_also_satisfy_intake(tag, n, code):
    with pytest.raises(Problem, match=code):
        events.convert(header + frame(4, precise(tag, n)), [])


def test_ignored_tail_still_changes_the_digest_and_is_checked():
    data = header + frame(1, point("val_loss", 0.1))
    other = data + graph
    a, files = events.convert(data, [])
    b, more = events.convert(other, [])
    assert a["digest"] != b["digest"] and files[events.OUTPUT] == more[events.OUTPUT]
    with pytest.raises(Problem, match="TENSORBOARD_CRC"):
        events.convert(other[:-1] + bytes([other[-1] ^ 1]), [])
    with pytest.raises(Problem, match="TENSORBOARD_FORMAT"):
        events.catalog(other[:-1])


def test_catalog_can_show_an_empty_result_but_conversion_cannot_create_an_empty_file():
    data = header + graph + frame(2, media)
    assert events.catalog(data)["tags"] == []
    with pytest.raises(Problem, match="TENSORBOARD_EMPTY"):
        events.convert(data, [])


def test_original_report_export_keeps_split_evidence_and_ambiguous_eval_is_opt_in():
    data = scalars.file(
        [
            dict(step=1, split="train", loss=0.125),
            dict(step=2, split="validation", accuracy=0.875),
            dict(step=3, split="eval", accuracy=0.25),
        ],
        12.0,
    )[1]
    shown, files = events.convert(data, [])
    assert shown["ignored"]["unmapped"] == 1
    assert [row["split"] for row in series_codec.parse(files[events.OUTPUT], "jsonl")] == [
        "train",
        "val",
    ]
    assert events.catalog(data)["tags"][-1]["name"] is None


@pytest.mark.parametrize(
    "options_extra", [dict(mappings=["1:val:loss"]), dict(restart_at=[3]), dict(omit_zero_lr=True)]
)
def test_catalog_does_not_take_conversion_switches(options_extra):
    with pytest.raises(Problem, match="INVALID_REQUEST"):
        file_preview.Previews().handle(
            "file-preview-start", options(full(), "event-catalog", **options_extra)
        )


def test_unsaved_catalog_then_review_is_isolated_from_intake():
    shelf = file_preview.Previews()
    data = full()
    key = open_slot(shelf, data, "event-catalog")
    review = shelf.handle("file-preview-append", block(key, data))
    assert review["preview"] == events.catalog(data) and not shelf._items
    key = open_slot(shelf, data, "tensorboard", omit_zero_lr=True)
    review = shelf.handle("file-preview-append", block(key, data))
    preview, files = events.convert(data, [], omit_zero_lr=True)
    assert review["preview"] == preview and shelf._items[key].files == files
    shelf.handle("file-preview-drop", dict(id=key))
    assert not shelf._items
