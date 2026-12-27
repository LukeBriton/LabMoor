"""Transient review in one paired browser, separate from the real durable import."""

import base64
import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from test_controller_lifecycle import online as online
from test_controller_lifecycle import post, write

from labmoor.controller import (
    client,
    commands,
    file_preview,
    lifecycle,
    lightning_csv,
    trainer_history,
)
from labmoor.private import Problem, digest, encode
from labmoor.snapshot import policy

CHUNK = file_preview.CHUNK
TRAINER = b'{"log_history":[{"step":1,"loss":0.314159,"learning_rate":0.0001}]}'
CSV = b"step,train_loss,PRIVATE_note,val/acc\r\n0,0.314159,PRIVATE_one,\r\n0,,PRIVATE_note,0.80\r\n"


def options(raw=CSV, kind="lightning", **changes):
    args = dict(
        kind=kind,
        size=len(raw),
        sha256=policy.hash_bytes(raw),
        restart_at=[],
        mappings=None,
        omit_zero_lr=False,
    )
    return dict(args, **changes)


def block(key, raw, offset=0):
    return dict(id=key, offset=offset, data=base64.b64encode(raw).decode("ascii"))


def open_slot(shelf, raw=CSV, kind="lightning", **changes):
    result = shelf.handle("file-preview-start", options(raw, kind, **changes))
    assert set(result) == {"id", "seconds", "chunk"}
    assert result["seconds"] == 180 and result["chunk"] == CHUNK == 49152
    return result["id"]


@pytest.mark.parametrize(
    "changes",
    [
        dict(kind="tsv"),
        dict(kind=[]),
        dict(size=0),
        dict(size=True),
        dict(size=4 * 1024**2 + 1),
        dict(kind="jsonl", size=1024**2 + 1),
        dict(sha256="A" * 64),
        dict(sha256=[]),
        dict(sha256="0" * 63),
        dict(restart_at=[1]),
        dict(kind="lightning", restart_at=[2]),
        dict(kind="lightning", restart_at=[16386]),
        dict(kind="trainer", restart_at=[16385]),
        dict(kind="tensorboard", restart_at=[16385]),
        dict(kind="event-catalog", restart_at=[2]),
        dict(restart_at=True),
        dict(restart_at=[True]),
        dict(restart_at=[3, 3]),
        dict(restart_at=[5, 4]),
        dict(restart_at=list(range(3, 35))),
        dict(omit_zero_lr=0),
        dict(kind="csv", omit_zero_lr=True),
        dict(kind="jsonl", restart_at=[3]),
        dict(kind="trainer", mappings=["1:val:loss"]),
        dict(mappings=[]),
        dict(mappings=[1]),
        dict(mappings=["z" * 33]),
        dict(mappings=["2:train:lr"] * 129),
        dict(path="private-input.csv"),
        dict(filename="private-input.csv"),
        dict(label="Unused"),
        dict(request="a" * 32),
    ],
)
def test_no_path_no_hidden_defaults_or_unlimited_buffers(changes):
    shelf = file_preview.Previews()
    for _ in range(3):
        with pytest.raises(Problem):
            shelf.handle("file-preview-start", dict(options(), **changes))
    assert open_slot(shelf) != open_slot(shelf)


@pytest.mark.parametrize(
    "kind,bounds",
    [("lightning", [3, 16385]), ("trainer", [2, 16384]), ("tensorboard", [2, 16384])],
)
def test_admit_exact_format_bounds_before_receiving_content(kind, bounds):
    shelf = file_preview.Previews()
    key = open_slot(shelf, kind=kind, restart_at=bounds)
    assert shelf.handle("file-preview-drop", {"id": key}) == {"closed": True}


def test_capacity_and_fixed_expiry_apply_to_incomplete_and_completed_uploads(monkeypatch):
    now = 0
    monkeypatch.setattr(file_preview, "time", SimpleNamespace(monotonic=lambda: now))
    shelf = file_preview.Previews()
    first = open_slot(shelf, size=CHUNK + 1)
    second = open_slot(shelf)
    with pytest.raises(Problem, match="PREVIEW_LIMIT"):
        open_slot(shelf)
    now = 179
    result = shelf.handle("file-preview-append", block(first, b"x" * CHUNK))
    assert result == dict(received=CHUNK, preview=None)
    ready = shelf.handle("file-preview-append", block(second, CSV))["preview"]
    read = dict(id=second, digest=ready["digest"], part="output", offset=0)
    assert shelf.handle("file-preview-read", read)["data"]
    with pytest.raises(Problem, match="PREVIEW_LIMIT"):
        open_slot(shelf)
    now = 180
    for act, args in (("append", block(first, b"x", CHUNK)), ("read", read)):
        with pytest.raises(Problem, match="PREVIEW_CLOSED"):
            shelf.handle("file-preview-" + act, args)
    assert len({first, second, open_slot(shelf), open_slot(shelf)}) == 4


def test_parse_crossing_deadline_is_discarded(monkeypatch):
    shelf = file_preview.Previews()
    ticks = iter([0, 0, 179, 180, 181])
    monkeypatch.setattr(file_preview, "time", SimpleNamespace(monotonic=lambda: next(ticks)))
    key = open_slot(shelf)
    with pytest.raises(Problem, match="PREVIEW_CLOSED"):
        shelf.handle("file-preview-append", block(key, CSV))
    with pytest.raises(Problem, match="PREVIEW_CLOSED"):
        shelf.handle("file-preview-drop", dict(id=key))


@pytest.mark.parametrize(
    "raw,kind,code",
    [
        (b"invalid", "csv", "SERIES_FIELDS"),
        (b"{}", "jsonl", "SERIES_FIELDS"),
        (b"not JSON", "trainer", "TRAINER_FORMAT"),
        (b"step,train_loss\n3,0.1\n3,0.2", "lightning", "LIGHTNING_CONFLICT"),
    ],
)
def test_no_result_or_retained_slot_on_typed_parse_error(raw, kind, code):
    shelf = file_preview.Previews()
    for _ in range(3):
        key = open_slot(shelf, raw, kind)
        with pytest.raises(Problem, match=code):
            shelf.handle("file-preview-append", block(key, raw))
        with pytest.raises(Problem, match="PREVIEW_CLOSED"):
            shelf.handle("file-preview-drop", dict(id=key))


def test_exact_bytes_id_and_order_before_any_file_is_released():
    shelf = file_preview.Previews()
    key = open_slot(shelf)
    for arg in (
        dict(offset=True),
        dict(offset=1),
        dict(data=""),
        dict(data="!invalid"),
        block(key, CSV[:-1]),
        block(key, CSV + b"\n"),
        dict(filename="private-input"),
    ):
        with pytest.raises(Problem):
            shelf.handle("file-preview-append", dict(block(key, CSV), **arg))
    with pytest.raises(Problem, match="PREVIEW_CHANGED"):
        shelf.handle("file-preview-append", block(key, CSV.replace(b"0.80", b"0.81")))
    with pytest.raises(Problem, match="PREVIEW_CLOSED"):
        shelf.handle("file-preview-append", block(key, CSV))
    key = open_slot(shelf)
    expected = dict(id=key, digest="0" * 64, part="output", offset=0)
    with pytest.raises(Problem, match="PREVIEW_CHANGED"):
        shelf.handle("file-preview-read", expected)
    review = shelf.handle("file-preview-append", block(key, CSV))["preview"]
    with pytest.raises(Problem, match="PREVIEW_CHANGED"):
        shelf.handle("file-preview-append", block(key, CSV))
    with pytest.raises(Problem, match="PREVIEW_CHANGED"):
        shelf.handle("file-preview-read", expected)
    read = dict(expected, digest=review["digest"])
    for change in (
        dict(offset=1),
        dict(offset=True),
        dict(offset=CHUNK),
        dict(part="source"),
        dict(part="../index"),
        dict(part=42),
        dict(extra=None),
    ):
        with pytest.raises(Problem):
            shelf.handle("file-preview-read", dict(read, **change))
    assert shelf.handle("file-preview-drop", dict(id=key)) == dict(closed=True)
    with pytest.raises(Problem, match="PREVIEW_CLOSED"):
        shelf.handle("file-preview-read", read)


def pair(root):
    origin = f"http://127.0.0.1:{client.endpoint(root)['port']}"
    headers = {"Origin": origin, "X-LabMoor": "workbench"}
    path = root.home / lifecycle.open_page(root.home, browser=False)["launcher"]
    code = policy.stable(path, 4096).split(b"#pair=")[1].split(b'"')[0].decode()
    status, packet = post(root, "/v1/pair", dict(code=code), **headers)
    assert status == 200 and not path.exists()
    headers["Authorization"] = "Bearer " + packet["result"]["bearer"]
    return headers


def invoke(root, headers, name, args, error=None):
    request = dict(action="file-preview-" + name, args=args)
    status, body = post(root, "/v1/action", request, **headers)
    if error is not None:
        assert status in (400, 401) and body == dict(error=error)
        return
    assert status == 200 and len(encode(body)) < 128 * 1024
    return body["result"]


@pytest.mark.parametrize(
    "kind,raw",
    [
        ("csv", b"step,split,loss\n0,val,0.314159"),
        ("jsonl", b'{"step":3,"loss":0.314159,"split":"train"}'),
        ("trainer", TRAINER),
        ("lightning", CSV),
    ],
)
def test_preview_never_registers_a_measurement_even_while_draining(online, kind, raw):
    home = online.home
    headers = pair(online)
    assert file_preview.FEATURE in commands.capabilities()["operator_features"]
    assert file_preview.FEATURE in lifecycle.status(home)["features"]
    write(home, "drain")
    before = client.call(home, "series-list", {})
    events = client.call(home, "events", {})
    for _ in range(3):
        key = invoke(online, headers, "start", options(raw, kind))["id"]
        body = invoke(online, headers, "append", block(key, raw))
        preview = body["preview"]
        assert body["received"] == preview["source"]["size"] == len(raw)
        assert preview["digest"] == digest({k: v for k, v in preview.items() if k != "digest"})
        assert preview["source"]["sha256"] == policy.hash_bytes(raw)
        assert b"PRIVATE" not in encode(body) and b"0.314159" not in encode(body)
        if kind in ("csv", "jsonl"):
            assert preview["format"] == "series-input-1"
            assert preview["source"]["records"] == 1
            assert preview["groups"][0]["counts"] == {"loss": 1}
            invoke(online, headers, "drop", dict(id=key), "PREVIEW_CLOSED")
            continue
        converter = lightning_csv if kind == "lightning" else trainer_history
        assert preview == converter.convert(raw, [])[0]
        assert invoke(online, headers, "drop", dict(id=key)) == dict(closed=True)
    assert client.call(home, "series-list", {}) == before
    assert client.call(home, "events", {}) == events
    assert client.call(home, "tasks", {})["items"] == []


def test_in_flight_repair_and_no_grant_or_operator_ipc_can_read_a_browser_preview(online):
    home = online.home
    key = write(home, "register", name="Example")["project"]["id"]
    grant = write(home, "grant", role="read", project=key, seconds=300)["grant"]["id"]
    headers = pair(online)
    ticket = invoke(online, headers, "start", options())["id"]
    with pytest.raises(Problem, match="PERMISSION_DENIED"):
        client.call(home, "file-preview-drop", dict(id=ticket), grant=grant)
    with pytest.raises(Problem, match="UNSUPPORTED_OPERATION"):
        client.call(home, "file-preview-drop", dict(id=ticket))
    fresh = pair(online)
    invoke(online, headers, "append", block(ticket, CSV), "SESSION_REQUIRED")
    invoke(online, fresh, "append", block(ticket, CSV), "PREVIEW_CLOSED")
    assert file_preview.FEATURE not in client.call(home, "health", {}, grant=grant).get(
        "features", []
    )


def test_multiframe_browser_review_matches_local_converter_byte_for_byte(online):
    raw = b"step,example,unused\n" + b"".join(
        f"{i},0.314159,PRIVATE_{i:06d}\n".encode() for i in range(2000)
    )
    assert len(raw) > CHUNK
    mappings = ["2:val:loss"]
    expected, files = lightning_csv.convert(raw, [], mappings=mappings)
    headers = pair(online)
    options_a = options(raw, mappings=mappings)
    key = invoke(online, headers, "start", options_a)["id"]
    start = block(key, raw[:CHUNK])

    def append_first():
        return post(online, "/v1/action", dict(action="file-preview-append", args=start), **headers)

    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(append_first) for _ in range(2)]
        ordered = sorted(job.result() for job in jobs)
    assert ordered == [
        (200, dict(result=dict(received=CHUNK, preview=None))),
        (400, dict(error="PREVIEW_CHANGED")),
    ]
    done = invoke(online, headers, "append", block(key, raw[CHUNK:], CHUNK))
    assert done == dict(received=len(raw), preview=expected)
    for part in ("output", "provenance"):
        dest = bytearray()
        while True:
            query = dict(id=key, part=part, offset=len(dest), digest=expected["digest"])
            result = invoke(online, headers, "read", query)
            assert result["part"] == part and result["offset"] == len(dest)
            dest.extend(base64.b64decode(result["data"], validate=True))
            if result["next"] is None:
                break
            assert result["next"] == len(dest)
        assert len(dest) > CHUNK and bytes(dest) == files[expected[part]["file"]]
        assert policy.hash_bytes(bytes(dest)) == expected[part]["sha256"]
        assert b"PRIVATE" not in dest
        if part == "provenance":
            assert len(json.loads(dest)["lines"]) == 2000
    previous = pair(online)
    invoke(online, previous, "read", query, "PREVIEW_CLOSED")
    assert client.call(online.home, "series-list", {})["budget"]["count"] == 0
