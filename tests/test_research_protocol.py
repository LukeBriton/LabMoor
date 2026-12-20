"""Independent vectors, hostile frames and single-device admission."""

import copy
import hashlib
import io
import json
import zipfile
from unittest.mock import Mock, patch

import pytest
from test_research_worker import make_sub

from labmoor.execution import bundle
from labmoor.private import Problem, digest, encode
from labmoor.research import admission, deployment, evidence, supervision
from labmoor.research import protocol as wire

UUID = "gpu-00000000-0000-0000-0000-000000000001"
DRIVER = "567.12"
CARD = dict(uuid=UUID, driver=DRIVER, total_mib=4096, min_free_mib=256)
CAP = dict(uuid=UUID.upper(), driver=DRIVER, total_mib=4096, free_mib=256, utilization=0)
IDLE = dict(uuid=UUID, physical=True, used_mib=0, occupied=False)


def test_vectors_and_legacy_archives():
    hello = b'{"id":"0123456789abcdef0123456789abcdef","op":"hello","versions":[3]}\n'
    positive = dict(driver="a" * 64, min_free_mib=256, uuids=[UUID])
    assert wire.operation(wire.parse(hello)) == "hello"
    assert (
        wire.h("request", wire.parse(hello))
        == "3dd5db25963e9e3d903693974eb6f747caf823b1633c3c1c474f6d2d19e9d3c4"
    )
    assert (
        wire.h("devices", positive)
        == "8c27d293ab65f847e8b6dce096aa491668a208c152b155a9ccf2320a9c4fce71"
    )
    assert (
        wire.h("devices", dict(positive, uuids=["0"]))
        == "0eec23e18492a2fe8fd0f0d876dbe73cb661f6fcb67b9c00994f6d22f96d314c"
    )
    assert wire.h("request", positive) != wire.h("devices", positive)
    for snap, length, sha in (
        (False, 34612, "8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad"),
        (True, 57461, "aa97ea674d6d898e044fb789c057af5ea2e72a1e680a3b431fdf416abfc82604"),
    ):
        data = bundle.archive(snapshot=snap)
        assert len(data) == length and hashlib.sha256(data).hexdigest() == sha
    package = deployment.archive()
    assert package == deployment.archive()
    assert len(deployment.command()) < 24000
    with zipfile.ZipFile(io.BytesIO(package)) as z:
        assert "entry.py" in z.namelist()
        assert not any("access" in n or "transport" in n or "controller" in n for n in z.namelist())


@pytest.mark.parametrize(
    "change",
    [
        lambda x: x.replace(b"[3]", b"[2]"),
        lambda x: x[:-1],
        lambda x: x + b"\n",
        lambda x: x.replace(b"\n", b"\r\n"),
        lambda x: x.replace(b'"op"', b'"op":"hello","op"'),
        lambda x: x.replace(b"[3]", b"[3.0]"),
        lambda x: x.replace(b"[3]", b"[true]"),
        lambda x: x.replace(b"[3]", b"[3,2]"),
        lambda x: x.replace(b'"hello"', b'"Hello"'),
        lambda x: x.replace(b'{"id"', b'{"a":1,"id"'),
        lambda x: x.replace(b'"hello"', b'"\\ud800"'),
    ],
)
def test_hello_rejects_changes(change):
    with pytest.raises(Problem):
        wire.operation(wire.parse(change(wire.frame(wire.request("hello", {})))))


def test_wrong_reply_and_base64():
    msg = wire.request("status", {})
    response = wire.reply(msg, dict(text="水 🚀"))
    assert wire.response(msg, response) == dict(text="水 🚀")
    for k, v in [("v", 2), ("ok", 1), ("id", "other"), ("request", digest("other"))]:
        with pytest.raises(Problem):
            wire.response(msg, encode(dict(json.loads(response), **{k: v})) + b"\n")
    for raw in ("AA", "AB==", "AA==\n", "_w==", None, "AAAA"):
        with pytest.raises(Problem):
            wire.unb64(raw, 1)


@pytest.mark.parametrize(
    "variant",
    [
        "index",
        "duplicate",
        "mig",
        "driver",
        "total",
        "free",
        "unknown",
        "util",
        "used",
        "different",
        "bad",
    ],
)
def test_single_physical_selection(variant):
    assert admission.device(CARD, [CAP], [IDLE])["free_mib"] == 256
    gpu = dict(CARD)
    cards = [dict(CAP)]
    jobs = [dict(IDLE)]
    if variant == "index":
        gpu["uuid"] = "0"
    if variant == "duplicate":
        cards.append(CAP)
    if variant == "mig":
        jobs[0]["physical"] = False
    if variant == "driver":
        cards[0]["driver"] = "different"
    if variant == "total":
        cards[0]["total_mib"] = 512
    if variant == "free":
        cards[0]["free_mib"] = 255
    if variant == "unknown":
        cards[0]["free_mib"] = None
    if variant == "util":
        cards[0]["utilization"] = 100
    if variant == "used":
        jobs[0]["used_mib"] = 4097
    if variant == "different":
        jobs[0]["uuid"] = UUID[:-1] + "2"
    if variant == "bad":
        gpu["min_free_mib"] = True
    with pytest.raises(Problem):
        admission.device(gpu, cards, jobs)


@pytest.mark.parametrize("utilization", [0, 5, 6, 80, 81, 100, 101, -1, None, True])
def test_device_load_boundary_is_bound_to_the_approved_budget(utilization):
    for shared in (False, True):
        card = dict(CARD)
        if shared:
            card["shared"] = dict(capacity_mib=4096, reserved_mib=3840)
        observed = dict(CAP, utilization=utilization)
        if type(utilization) is int and 0 <= utilization <= (100 if shared else 80):
            assert admission.device(card, [observed], [IDLE])["utilization"] == utilization
        else:
            with pytest.raises(Problem, match="GPU_BUSY"):
                admission.device(card, [observed], [IDLE])
        with pytest.raises(Problem, match="VRAM_LOW"):
            admission.device(card, [dict(observed, free_mib=255)], [IDLE])


@pytest.mark.parametrize(
    "budget",
    [
        None,
        {},
        {"capacity_mib": 4096, "reserved_mib": 0},
        {"capacity_mib": 4096, "reserved_mib": True},
        {"capacity_mib": 4096, "reserved_mib": 3841},
        {"capacity_mib": 4097, "reserved_mib": 1},
        {"capacity_mib": 4096, "reserved_mib": 1, "allow": True},
    ],
)
def test_no_shared_override_without_a_valid_budget(budget):
    with pytest.raises(Problem):
        admission.device(dict(CARD, shared=budget), [dict(CAP, utilization=100)], [IDLE])


def test_idle_compute_context_is_not_a_reservation():
    for used in (1025, 3840):
        row = admission.device(CARD, [CAP], [dict(IDLE, occupied=True, used_mib=used)])
        assert row["used_mib"] == used and row["free_mib"] == CARD["min_free_mib"]
    with patch.object(admission, "command", return_value=UUID + ", [N/A], 3840\n") as cmd:
        row = admission.occupancy()[0]
        assert row == dict(uuid=UUID, physical=True, used_mib=3840)
        cmd.assert_called_once_with("--query-gpu=uuid,mig.mode.current,memory.used")
    with patch.object(admission, "command", return_value=UUID + ", Enabled, 10\n"):
        assert not admission.occupancy()[0]["physical"]
    with patch.object(admission, "command", return_value=UUID + ", Disabled, [N/A]\n"):
        with pytest.raises(Problem):
            admission.occupancy()


def test_unlimited_monitor_does_not_signal_after_a_simulated_two_days():
    receipt = Mock()
    receipt.pending.return_value = False
    child = Mock()
    child.poll.side_effect = [None, None, 0]
    child.wait.return_value = 0
    output = Mock(sent=True, started=True, failed=False)
    with (
        patch.object(supervision, "elapsed_clock", return_value=172800),
        patch.object(supervision, "send_term", side_effect=AssertionError),
        patch.object(supervision.receipts, "seal", return_value=[]),
    ):
        supervision.monitor(receipt, "test", child, output, None)
    assert receipt.pending.call_count == 2
    receipt.append.assert_called_once_with("exited", code=0, files=[], output_error=False)


def test_gpu_actual_proof_and_environment(tmp_path):
    sub = make_sub(dict(node=digest("node")))
    contract = sub["contract"]
    contract["gpu"] = CARD
    with pytest.raises(Problem, match="ENVIRONMENT_REQUIRED"):
        wire.submission(sub)
    contract["env"] = dict(
        prefix="/env",
        python="python",
        cooperative=False,
        aliases=[],
        fingerprint=digest("test"),
        libraries=False,
    )
    wire.submission(sub)
    env = supervision.environment(tmp_path, contract, dict(prefix=dict(physical="/env")))
    assert env["CUDA_VISIBLE_DEVICES"] == "GPU-" + UUID[4:]
    assert not {"SSH_AUTH_SOCK", "PYTHONPATH", "LD_PRELOAD", "API_KEY", "HTTP_PROXY"} & env.keys()
    ready = dict(
        pid=123,
        executable=[1, 2],
        python=[3, 11, 1],
        packages=[],
        gpu=dict(
            uuid=UUID,
            count=1,
            integer_result=[4, 6],
            torch="2.6",
            cuda="12.4",
            driver_api=12040,
            total_mib=4096,
        ),
    )
    evidence.startup(contract, ready, dict(pid=123), [1, 2])
    for k, v in [
        ("uuid", UUID[:-1] + "2"),
        ("count", 2),
        ("total_mib", 1),
        ("integer_result", [3, 5]),
        ("cuda", None),
    ]:
        bad = copy.deepcopy(ready)
        bad["gpu"][k] = v
        with pytest.raises(Problem):
            evidence.startup(contract, bad, dict(pid=123), [1, 2])
