"""Exercise installed dev7 through dev28 history against a checkout or wheel, entirely offline.

Run with an isolated Python containing pip. Each invocation creates its own temporary
applications and controllers. Wheel digests must have been reviewed independently.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import traceback
from contextlib import closing, contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OLD_PIN = "f5d839dac04642d8e3d8eedc145e8ba685d51ec59c277578327b683ae4851d9c"
DEV8_PIN = "b4d57648ed6f7cb33a7e55cfa1c3bb66d86a9b9969018d2f37415345d993bddd"
DEV9_PIN = "e1129cdeae9fc5e79522d0d968eff377d86e2ce673be2bdf725e8ab9fa39d9c5"
DEV10_PIN = "de3693638bfa6e9d352ad1b130c327c0752ed99e6107de9ea1ddd2e2e7b02a2b"
DEV11_PIN = "950c99dc76302f79d0849072b82094a8b7022d516b445598ae5d8e1282ce20d4"
DEV12_PIN = "8b34dbfe17c89590910bf90604988a527ac457ba8d0c77bd7e28005746d65983"
DEV13_PIN = "7b2398603c508daebdc4bf6ada2772b9b832a167a218fed457aeefdcaaf6f8f0"
DEV14_PIN = "3752d006446a3331b9222d558770b6de6ff7a44d927393aeb8f25c79a01a0b03"
DEV15_PIN = "c9ea660577efdbc8ae76c0f47cb9c78c5971641db6d7bfb4737ea51b409f2cbb"
DEV16_PIN = "5d62c329a1a9346471815c4837ba08c3616aec93d7d89ac229a3d2aac5e4fcc8"
DEV17_PIN = "f9a871362585dc9dbfcfa6f248639a023d9cab47a48233240555a24e5e08272e"
DEV18_PIN = "3e2241f88e37e72b4c2365bb39b0ff3fcd0bda07179928a43b89efec534e40ef"
DEV19_PIN = "a0dbde5c60fd5cfb6076dcc95c3a498be81e186735d83398652eddcf502c59c3"
DEV20_PIN = "98839dc45ea43165154732cf1d326c4674d17bfd9b02bd8983e34c5c6d33ee41"
DEV21_PIN = "62415d2444381fa679697d9ebbd9378d949308a8e4ce0d8714eaa8b8d603006a"
DEV22_PIN = "e7346f1c605a338754417905bd4837f8989ab57c26466d0c5e8774bfb281c517"
DEV23_PIN = "449b90899fed321afe5dc7fd7e48b4acbbd04c07cee408d245bf7a9d708b5998"
DEV24_PIN = "cf592dbcf045003c39b2d7df1d0fe1cba3fbdc816e47e010d0945cf15205c65a"
DEV25_PIN = "a4d1604978e69a85d2c0039dda04e61effb8cde67fb42742d7c726ec89af24eb"
DEV26_PIN = "c7a1ede42408897215044aa29630dab327106e0c5b1db6dc2265c01d61443cc3"
DEV27_PIN = "7cbebd201169a338f445696e346dbd865885d63f24d89ef4109a506a995bb169"
DEV28_PIN = "0a944fc6d35bc5ce1984f9b8b22ee6d03ee30d4c10e9ffc544aad03b9fb591a0"
PINS = {
    7: OLD_PIN,
    8: DEV8_PIN,
    9: DEV9_PIN,
    10: DEV10_PIN,
    11: DEV11_PIN,
    12: DEV12_PIN,
    13: DEV13_PIN,
    14: DEV14_PIN,
    15: DEV15_PIN,
    16: DEV16_PIN,
    17: DEV17_PIN,
    18: DEV18_PIN,
    19: DEV19_PIN,
    20: DEV20_PIN,
    21: DEV21_PIN,
    22: DEV22_PIN,
    23: DEV23_PIN,
    24: DEV24_PIN,
    25: DEV25_PIN,
    26: DEV26_PIN,
    27: DEV27_PIN,
    28: DEV28_PIN,
}
SCHEMAS = {
    7: 8001,
    8: 8002,
    9: 8003,
    10: 8004,
    11: 8005,
    12: 8005,
    13: 8006,
    14: 8006,
    15: 8007,
    16: 8008,
    17: 8008,
    18: 8009,
    19: 8009,
    20: 8009,
    21: 8010,
    22: 8010,
    23: 8011,
    24: 8011,
    25: 8011,
    26: 8011,
    27: 8011,
    28: 8011,
    29: 8011,
    30: 8011,
    31: 8011,
    32: 8011,
    33: 8011,
}
SOURCE = (
    "import sys;sys.path.insert(0,sys.argv.pop(1));from labmoor.cli import main;sys.exit(main())"
)
PYTHON = [sys.executable, "-I", "-B", "-X", "utf8"]
# Run the same Center code in the tested interpreter. Keep reviews inside that process.
CENTER = """
import json, sys
from pathlib import Path
checkout, path, checked, expected = sys.argv[1:]
if checkout:
    sys.path.insert(0, checkout)
from labmoor import __version__
from labmoor.controller import API, SCHEMA, TARGET, identity, maintenance
from labmoor.private import Problem
root = identity.load(Path(path))
report = json.loads(checked) if not checkout else dict(
    ok=True, api=API, target=TARGET, schema=SCHEMA, version=__version__,
    controller_tag=root.id[:16], build=identity.build(), wheel_sha256="0" * 64,
)
center = maintenance.Center(root.home, root.id, report)
review = center.overview()
assert review["service"] == expected and review["mode"] == "PAUSED"
if expected == "DIFFERENT_BUILD":
    assert review["actions"] == []
else:
    assert "stop" in review["actions"] and center.overview()["ticket"] != review["ticket"]
try:
    center.control("stop", review["ticket"])
except Problem as exc:
    assert exc.code == "REVIEW_REQUIRED" and exc.status == 3
else:
    raise AssertionError
"""


def run(base, args, timeout=45):
    env = {
        k: os.environ[k]
        for k in ("SystemRoot", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "PROGRAMFILES")
        if k in os.environ
    }
    env.update(
        HOME=str(base),
        USERPROFILE=str(base),
        APPDATA=str(base),
        LOCALAPPDATA=str(base),
        TMP=str(base),
        TEMP=str(base),
        TMPDIR=str(base),
        LC_ALL="C.UTF-8",
        PATH=os.pathsep.join([str(Path(sys.executable).parent), os.defpath]),
        PIP_NO_INDEX="1",
        PIP_CONFIG_FILE=os.devnull,
    )
    return subprocess.run(
        list(map(str, args)),
        capture_output=True,
        cwd=base,
        env=env,
        timeout=timeout,
        stdin=subprocess.DEVNULL,
    )


def install(base, wheel, pin, app, home, *, tag=None):
    assert wheel and re.fullmatch("[0-9a-f]{64}", pin)
    assert hashlib.sha256(wheel.read_bytes()).hexdigest() == pin
    bind = ["--initialize"] if tag is None else ["--expect-controller", tag]
    result = run(
        base,
        [
            *PYTHON,
            ROOT / "tools" / "install-local.py",
            "--wheel",
            wheel.absolute(),
            "--sha256",
            pin,
            "--app",
            app,
            "--home",
            home,
            "--local-cpu",
            *bind,
        ],
        timeout=200,
    )
    assert not result.returncode
    exe = app / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return [exe, "-I", "-B", "-X", "utf8", "-m", "labmoor"]


def cli(program, root, *args, refused=None):
    result = run(
        root.parent,
        [*program, "controller", "--home", root, *args],
        timeout=150 if args[0] == "stop" else 45,
    )
    reply = json.loads(result.stdout)
    if refused is None:
        assert not result.returncode and reply["ok"]
    else:
        assert result.returncode and not reply["ok"] and reply["error"]["code"] in refused
    return reply


@contextmanager
def online(program, home):
    assert cli(program, home, "start")["service"] == "ONLINE"
    try:
        yield
    finally:
        assert cli(program, home, "stop")["service"] == "STOPPED"


def plan(program, root, project, seed):
    result = cli(
        program,
        root,
        "draft",
        "--project",
        project,
        "--seeds",
        seed,
        "--rates",
        60,
        "--epochs",
        3,
    )["plan"]
    return approve(program, root, result)


def approve(program, root, result):
    assert result["state"] == "DRAFT"
    args = ["--plan", result["id"], "--digest", result["digest"]]
    assert cli(program, root, "approve", *args)["plan"]["state"] == "APPROVED"
    return args


def task(program, home, key, epochs=3):
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        detail = cli(program, home, "task", "--task", key)
        if detail["task"]["state"] == "SUCCEEDED":
            assert len(detail["points"]) == epochs and detail["checkpoint"]
            assert detail["task"]["epoch"] == detail["task"]["epochs"] == epochs
            assert [point["epoch"] for point in detail["points"]] == list(range(1, epochs + 1))
            return detail
        assert detail["task"]["state"] in ("RUNNING", "QUEUED")
        time.sleep(0.1)
    raise TimeoutError


def fingerprints(home):
    return {
        f.relative_to(home): hashlib.sha256(f.read_bytes()).digest()
        for f in home.rglob("*")
        if f.is_file()
    }


def continuation(program, home, parent, epochs):
    old = parent["task"]
    draft = cli(
        program,
        home,
        "continuation",
        "--task",
        old["id"],
        "--epochs",
        epochs,
    )["plan"]
    assert draft["continuation"]["checkpoint"] == parent["checkpoint"]
    assert draft["continuation"]["task"] == old["id"]
    args = approve(program, home, draft)
    child = cli(program, home, "enqueue", *args)["tasks"][0]
    assert all(old[k] != child[k] for k in ("id", "run", "attempt", "plan"))
    assert child["continuation"] == draft["continuation"]
    result = task(program, home, child["id"], epochs)
    assert result["points"][: old["epoch"]] == parent["points"]
    assert result["checkpoint"] != parent["checkpoint"]
    return result


def report(program, home, detail, original=None):
    """Export only from verified history, including the original writer identity."""
    key = detail["task"]["id"]
    summary = (
        cli(program, home, "report-save", "--tasks", key)["report"]
        if original is None
        else original["summary"]
    )
    flag = ["--report", summary["id"]]
    saved = cli(program, home, "report", *flag)
    assert saved["report"] == summary and summary["rows"] == len(detail["points"])
    assert len(saved["tasks"]) == 1 and saved["tasks"][0]["id"] == key
    assert saved["tasks"][0]["checkpoint"] == detail["checkpoint"]
    assert saved["tasks"][0]["continuation"] == detail["task"].get("continuation")
    series = cli(program, home, "report-series", *flag, "--task", key)
    assert series["points"] == detail["points"] and series["next"] is None
    directory = home / "reports" / summary["sha256"]
    assert not directory.exists()
    exported = cli(program, home, "report-export", *flag)
    assert exported["report"] == summary and exported["directory"] == "reports/" + directory.name
    payload = {"summary": summary, "saved": saved, "exported": exported}
    for name, filename in (("json", "report.json"), ("csv", "measurements.csv")):
        metadata = exported[name]
        assert metadata["file"] == filename
        data = (directory / filename).read_bytes()
        assert (
            len(data) == metadata["bytes"]
            and hashlib.sha256(data).hexdigest() == metadata["sha256"]
        )
        assert metadata["sha256"] == summary["sha256" if name == "json" else "csv_sha256"]
        payload[name] = data
    if original is not None:
        assert payload == original
    return payload


def verify_rows(old, target, before, after, fixtures):
    """Compare exact, immutable data in our stopped, disposable ledgers."""

    def ledger(home):
        path = home / "execution" / "ledger.sqlite3"
        return closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True))

    with ledger(old) as source, ledger(target) as restored:
        for schema, query in (
            (8001, "SELECT * FROM points ORDER BY task,epoch"),
            (8001, "SELECT id,project,body,digest FROM plans ORDER BY id"),
            (8001, "SELECT id,run,attempt,epoch,checkpoint,stamp FROM tasks ORDER BY id"),
            (8002, "SELECT * FROM reports ORDER BY id"),
            (8003, "SELECT * FROM schedules ORDER BY task,revision"),
            (8004, "SELECT * FROM grant_plans ORDER BY grant_id"),
            (8006, "SELECT * FROM grant_reports ORDER BY grant_id"),
            (8007, "SELECT * FROM review_actions ORDER BY seq"),
            (8008, "SELECT * FROM grid_templates ORDER BY seq"),
            (8009, "SELECT * FROM grant_watches ORDER BY grant_id"),
            (
                8005,
                "SELECT id,label,format,size,sha256,received,created,rows,receipt,overview "
                "FROM measurements ORDER BY id",
            ),
        ):
            if after >= schema:
                expected = source.execute(query).fetchall() if before >= schema else []
                assert restored.execute(query).fetchall() == expected
        if after >= 8005:
            steps = "SELECT * FROM measurement_steps ORDER BY rowid"
            prior = source.execute(steps).fetchall() if before >= 8005 else []
            current = restored.execute(steps).fetchall()
            assert current[: len(prior)] == prior
            pending = (
                source.execute(
                    "SELECT id,revision+1 FROM measurements WHERE state='RECEIVING' ORDER BY rowid"
                ).fetchall()
                if before >= 8005
                else []
            )
            added = [(r[0], r[1], r[2], r[4]) for r in current[len(prior) :]]
            assert added == [(key, revision, "RESTORE", b"") for key, revision in pending]
            for fixture in fixtures:
                item = fixture["item"]
                retained = b"".join(row[4] for row in current if row[0] == item["id"])
                assert retained == fixture["data"][: item["received"]]
        events = source.execute("SELECT * FROM events ORDER BY seq").fetchall()
        prefix = restored.execute("SELECT * FROM events ORDER BY seq LIMIT ?", (len(events),))
        assert prefix.fetchall() == events
        assert not restored.execute("SELECT 1 FROM requests").fetchone()
        assert not restored.execute("SELECT 1 FROM grants WHERE revoked IS NULL").fetchone()


def measurement_counts(counts, version, fixtures, *, restoring):
    actual = {k: v for k, v in counts.items() if k == "series" or k.startswith("series_")}
    if version < 8005:
        assert not actual
        return
    items = [fixture["item"] for fixture in fixtures]
    states = [item["state"] for item in items]
    assert actual == dict(
        series=len(items),
        series_bytes=sum(item["received"] for item in items),
        series_reserved=sum(
            item["size"] - item["received"]
            for item in items
            if item["state"] in ("RECEIVING", "PAUSED")
        ),
        series_queued=states.count("QUEUED"),
        series_ready=states.count("READY"),
        series_paused=states.count("PAUSED") + (states.count("RECEIVING") if restoring else 0),
    )


def migrate(
    current,
    previous,
    old,
    target,
    archive,
    versions,
    decisions,
    *,
    retired,
    compatible,
    fixtures=(),
    report_shares=0,
    watches=0,
    templates=0,
):
    """Check independent verification and both refusal directions without editing either root."""
    before, after = versions
    original = fingerprints(old)
    changing = before != after
    if changing:
        cli(current, old, "start", refused={"INCOMPATIBLE"})
        if after >= 8003:
            status = cli(current, old, "doctor")
            assert status["status"]["service"] == "OFFLINE_ONLY"
            assert status["ledger"]["schema"] == before
    summary = cli(current, old, "backup", "--output", archive)
    assert summary["schema"] == before and summary["counts"]["queued"] == 1
    assert summary["counts"]["consumed"] == decisions
    assert summary["counts"]["approved"] == retired
    assert summary["counts"]["shared"] == retired + report_shares + watches
    assert summary["counts"]["reports"] == int(before >= 8002)
    measurement_counts(summary["counts"], before, fixtures, restoring=False)
    for key in ("races", "active_races", "race_rounds"):
        if before >= 8010:
            assert summary["counts"][key] == 0
        else:
            assert key not in summary["counts"]
    if before >= 8008:
        assert summary["counts"]["templates"] == templates
        assert summary["counts"]["template_versions"] == 2 * templates
    else:
        assert "templates" not in summary["counts"] and "template_versions" not in summary["counts"]
    with archive.open("rb") as stream:
        pin = hashlib.file_digest(stream, "sha256").hexdigest()
    assert pin == summary["sha256"]
    source = ["--file", archive, "--sha256", pin]
    cli(current, target, "verify-backup", *source[:-1], "0" * 64, refused={"BACKUP_DIGEST"})
    assert cli(current, target, "verify-backup", *source) == summary
    siblings = set(target.parent.iterdir())
    rehearsal = cli(current, target, "restore", *source, "--dry-run")
    assert not target.exists() and rehearsal["dry_run"] and not rehearsal["restored"]
    assert rehearsal["controller"] is None and set(target.parent.iterdir()) == siblings
    cli(current, old, "restore", *source, refused={"ROOT_EXISTS"})
    restored = cli(current, target, "restore", *source)
    assert restored["counts"] == rehearsal["counts"] and restored["restored"]
    assert restored["source_schema"] == before and restored["schema"] == after
    assert restored["source_controller_tag"] == summary["controller_tag"]
    assert restored["controller_tag"] != summary["controller_tag"]
    for result in (rehearsal, restored):
        assert result["blocked"] == 1
        assert result["reset_approvals"] == retired
        assert result["revoked"] == retired + report_shares + watches
        measurement_counts(result["counts"], after, fixtures, restoring=True)
        if after >= 8010:
            assert result["retired_races"] == 0
            assert all(result["counts"][k] == 0 for k in ("races", "active_races", "race_rounds"))
        if after >= 8008:
            for key in ("templates", "template_versions"):
                assert result["counts"][key] == summary["counts"].get(key, 0)
    assert all(restored["counts"][k] == 0 for k in ("queued", "approved", "shared"))
    for key in ("points", "tasks", "projects", "plans", "reports", "consumed", "grants"):
        assert restored["counts"][key] == summary["counts"][key]
    assert not any((target / name).exists() for name in ("runtime.json", "reports", "comparisons"))
    assert [p.name for p in (target / "credentials").iterdir()] == ["operator.key"]
    verify_rows(old, target, before, after, fixtures)
    assert cli(current, target, "status")["mode"] == "PAUSED"
    pristine = fingerprints(target)
    if compatible:
        assert cli(previous, target, "status")["service"] == "STOPPED"
    else:
        cli(previous, target, "start", refused={"INCOMPATIBLE"})
    for extra in ([], ["--dry-run"]):
        cli(current, target, "restore", *source, *extra, refused={"ROOT_EXISTS"})
    assert fingerprints(target) == pristine and fingerprints(old) == original
    return restored


def unchanged(program, home, history, version):
    for record in history:
        item = record["task"]
        actual = task(program, home, item["id"], item["epochs"])
        expected = dict(item)
        if version >= 8003 and "dispatch" not in expected:
            expected["dispatch"] = dict(
                priority=item["priority"], held=False, revision=0, changed=None, status="TERMINAL"
            )
        assert actual["task"] == expected
        for field in ("points", "checkpoint"):
            assert record[field] == actual[field]


def blocked(program, home, prior):
    item = cli(program, home, "task", "--task", prior["id"])["task"]
    assert item["state"] == "BLOCKED" and item["reason"] == "RESTORED_REVIEW_REQUIRED"
    for key in ("id", "run", "attempt", "plan", "priority", "after"):
        assert item[key] == prior[key]
    if "dispatch" in prior:
        assert item["dispatch"] == dict(prior["dispatch"], held=False, status="TERMINAL")
    return item


def schedule(program, home, key, revision, priority, *, hold):
    args = [
        "schedule",
        "--task",
        key,
        "--revision",
        revision,
        "--priority",
        priority,
        "--hold" if hold else "--release",
    ]
    result = cli(program, home, *args)
    choice = result["task"]["dispatch"]
    assert choice["status"] == ("HELD" if hold else "PAUSED")
    assert choice["held"] == hold and choice["priority"] == priority
    assert choice["changed"] and choice["revision"] == revision + 1
    replay = [*args, "--request", result["request"]]
    assert cli(program, home, *replay) == result
    return result["task"], replay


def schedule_events(program, home):
    items = []
    after = 0
    for _ in range(8):
        page = cli(program, home, "events", "--after", after, "--limit", 50)
        items.extend(row for row in page["items"] if row["kind"] == "SCHEDULE")
        if not page["more"]:
            return items
        assert page["next"] > after
        after = page["next"]
    raise AssertionError("Unexpected fixture event volume")


def source_snapshot(base):
    """Keep running services on the same implementation even during parallel development."""
    checkout = base / "source"
    source = ROOT / "src"
    for path in (source / "labmoor").rglob("*"):
        if path.suffix in {".py", ".js", ".css", ".svg", ".html", ".txt"} and path.is_file():
            target = checkout / path.relative_to(source)
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            shutil.copyfile(path, target)
    return [*PYTHON, "-c", SOURCE, checkout]


def limited_grant(program, home, project):
    approval = plan(program, home, project, 6)
    items = cli(program, home, "plans", "--project", project)["items"]
    reviewed = next(item for item in items if item["id"] == approval[1])
    assert reviewed["state"] == "APPROVED" and reviewed["digest"] == approval[3]
    issued = cli(
        program,
        home,
        "grant",
        "--project",
        project,
        "--role",
        "submit",
        "--seconds",
        600,
        *approval,
        "--approved-until",
        reviewed["expires"],
    )["grant"]
    assert issued["project"] == project and issued["role"] == "submit" and not issued["revoked"]
    permit = issued["permit"]
    assert permit["plan"] == reviewed["id"] and permit["digest"] == reviewed["digest"]
    assert permit["approved_until"] == issued["expires"] == reviewed["expires"]
    assert type(permit["approval"]) is int and permit["approval"] > 0
    return issued


def share_frozen(program, home, summary):
    """A frozen report grant must survive only as revoked history in the next restore."""
    binding = dict(report=summary["id"], sha256=summary["sha256"])
    grant = cli(
        program,
        home,
        "grant",
        "--role",
        "report",
        "--project",
        summary["project"],
        "--report",
        binding["report"],
        "--digest",
        binding["sha256"],
        "--seconds",
        600,
    )["grant"]
    assert grant["role"] == "report" and grant["snapshot"] == binding and not grant["revoked"]
    page = cli(program, home, "grants", "--limit", 1)
    assert page["grants"] == [grant] and page["next"]
    return grant


def retired_grants(program, home, originals):
    items = cli(program, home, "grants")["grants"]
    grants = {g["id"]: g for g in items}
    assert len(grants) == len(items) == len(originals)
    for original in originals:
        retired = grants[original["id"]]
        assert retired["revoked"]
        assert retired == dict(original, revoked=original["revoked"] or retired["revoked"])
        if original["role"] == "submit":
            permit = original["permit"]
            plans = cli(program, home, "plans", "--project", original["project"])["items"]
            draft = next(item for item in plans if item["id"] == permit["plan"])
            assert draft["state"] == "DRAFT" and draft["expires"] is None
            approval = ["--plan", permit["plan"], "--digest", permit["digest"]]
            cli(program, home, "enqueue", *approval, refused={"APPROVAL_REQUIRED"})
    return items


def import_measurement(program, home, label, fmt, data, *, partial=False):
    """Exercise the local preview and explicit acceptance with a new private fixture."""
    path = home.parent / f"{label}.{fmt}"
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as out:
        out.write(data)
    args = ["series-import", "--label", label, "--format", fmt, "--file", path]
    preview = cli(program, home, *args)["preview"]
    stamp = hashlib.sha256(data).hexdigest()
    assert preview["size"] == len(data) and preview["sha256"] == stamp
    args.extend(["--accept", stamp])
    result = cli(program, home, *args, "--request", secrets.token_hex(16), "--max-parts", 1)
    item = result["series"]
    assert result["parts"] == 1 and item["sha256"] == stamp
    if partial:
        assert item["state"] == "RECEIVING" and item["rows"] == 384
        assert item["revision"] == 1 and item["received"] == 49152 < item["size"] == 65536
    else:
        assert item["received"] == len(data)
    return dict(item=item, args=args, data=data, summary=preview["summary"])


def ready_measurement(program, home, fixture):
    prior = fixture["item"]
    key = ["--series", prior["id"]]
    deadline = time.monotonic() + 25
    while True:
        info = cli(program, home, "series-info", *key)
        item = info["series"]
        if item["state"] == "READY":
            break
        assert item["state"] == "QUEUED" and time.monotonic() < deadline
        time.sleep(0.1)
    assert item["rows"] == info["summary"]["rows"] and info["summary"] == fixture["summary"]
    assert item["received"] == item["size"] and re.fullmatch("[0-9a-f]{64}", item["receipt"])
    if prior["state"] == "READY":
        assert item == prior
    output = home.parent / f"{home.name}-{item['label']}.out"
    result = cli(program, home, "series-export", *key, "--out", output)
    assert result["verified"] and result["sha256"] == item["sha256"]
    assert output.read_bytes() == fixture["data"]
    fixture["item"] = item


def series_change(program, home, action, item, *, refused=None):
    return cli(
        program,
        home,
        action,
        "--series",
        item["id"],
        "--revision",
        item["revision"],
        "--request",
        secrets.token_hex(16),
        refused=refused,
    )


def unfinished(program, home, i, label):
    data = b"".join(
        f'{{"step":{step},"split":"val","loss":{i}}}'.encode().ljust(127) + b"\n"
        for step in range(512)
    )
    return import_measurement(program, home, label, "jsonl", data, partial=True)


def mixed_measurements(program, home, ready, restored_prefix=None):
    """The verifier is globally paused. Exercise queued files and three open prefixes."""
    queued = import_measurement(program, home, "待核对", "csv", b"step,split,f1\n0,test,0.3\n")
    if restored_prefix:
        fixtures = [ready, restored_prefix, queued]
    else:
        fixtures = [ready, queued, unfinished(program, home, 0, "接收中")]
    for i, label in enumerate(("已暂停", "已取消"), 1):
        fixture = unfinished(program, home, i, label)
        action = "series-pause" if i == 1 else "series-cancel"
        fixture["item"] = series_change(program, home, action, fixture["item"])["series"]
        fixtures.append(fixture)
    assert [f["item"]["state"] for f in fixtures] == [
        "READY",
        "RECEIVING" if restored_prefix else "QUEUED",
        "QUEUED" if restored_prefix else "RECEIVING",
        "PAUSED",
        "CANCELLED",
    ]
    return fixtures


def series_budget(program, home, fixtures, reserved):
    listing = cli(program, home, "series-list")
    assert listing["next"] is None and listing["items"] == [f["item"] for f in reversed(fixtures)]
    budget = listing["budget"]
    assert budget["count"] == len(fixtures)
    assert budget["used"] == sum(f["item"]["received"] for f in fixtures)
    assert budget["reserved"] == reserved
    assert budget["available"] == budget["limit"] - budget["used"] - reserved


def restored_measurements(program, home, fixtures):
    ready, queued, partial, paused, cancelled = fixtures
    if queued["item"]["state"] == "RECEIVING":
        queued, partial = partial, queued
    assert queued["item"]["state"] == "QUEUED" and partial["item"]["state"] == "RECEIVING"
    old = partial["item"]
    key = ["--series", old["id"]]
    info = cli(program, home, "series-info", *key)
    item = info["series"]
    assert info["summary"] is None
    assert item == dict(old, revision=old["revision"] + 1, state="PAUSED", updated=item["updated"])
    partial["item"] = item
    series_budget(program, home, fixtures, 32768)
    ready_measurement(program, home, ready)
    for fixture in (queued, partial, paused, cancelled):
        cli(
            program,
            home,
            "series-data",
            "--series",
            fixture["item"]["id"],
            refused={"SERIES_NOT_READY"},
        )
    series_change(program, home, "series-resume", old, refused={"SERIES_CONFLICT"})
    resumed = series_change(program, home, "series-resume", item)["series"]
    assert resumed["state"] == "RECEIVING" and resumed["received"] == item["received"]
    reply = cli(program, home, *partial["args"], *key, "--request", secrets.token_hex(16))
    complete = reply["series"]
    assert complete["state"] == "QUEUED" and complete["revision"] == resumed["revision"] + 1
    assert complete["received"] == 65536 and reply["parts"] == 1
    partial["item"] = complete
    series_budget(program, home, fixtures, 16384)


def entry(program, home, flag):
    assert program[-2:] == ["-m", "labmoor"]
    path = Path(program[0]).parents[1] / "workbench.py"
    return run(home.parent, [*program[:-2], path, flag])


def stale_entry(program, home, *, stop):
    # Never open a browser. Launchers since dev12 are expected to guard --stop.
    folder = home / "research" / "sessions"
    before = set(folder.glob("open-*.html"))
    for flag in ("--no-open", "--stop") if stop else ("--no-open",):
        result = entry(program, home, flag)
        assert result.returncode and any(
            code in result.stderr
            for code in (b"DIFFERENT_BUILD", b"Different service build", b"REVIEW_REQUIRED")
        )
        assert set(folder.glob("open-*.html")) == before


def check_center(program, home, live, *, foreign):
    """Only an actual installation can supply the pinned report and launcher checks."""
    # Live writer locks need not be readable. Compare the signed event head and health instead.
    head = ["events", "--latest", "--limit", 1]
    before = cli(program, home, *head)
    checkout = program[-1] if program[-2] == SOURCE else ""
    checked = ""
    if not checkout:
        result = entry(program, home, "--check")
        assert not result.returncode
        checked = result.stdout.decode("utf-8")
        status = entry(program, home, "--status")
        assert not status.returncode and json.loads(status.stdout)["instance"] == live["instance"]
        if foreign:
            stale_entry(program, home, stop=True)
    expected = "DIFFERENT_BUILD" if foreign else "ONLINE"
    command = [*program[: len(PYTHON)], "-c", CENTER, checkout, home, checked, expected]
    assert not run(home.parent, command).returncode
    after = cli(program, home, "health")
    assert after == dict(live, at=after["at"]) and after["mode"] == "PAUSED"
    assert cli(program, home, *head) == before


def screen_history(current, home, evidence, *, old_cli=None):
    """Only the new writer can screen the historical five-epoch continuation."""
    summary = evidence["summary"]
    args = [
        "report-screen",
        "--json",
        "--report",
        summary["id"],
        "--epochs",
        5,
        "--metric",
        "val_loss",
        "--top",
        1,
    ]
    head = ["events", "--latest", "--limit", 1]
    before = cli(current, home, *head)
    if old_cli is not None:
        cli(old_cli, home, *args, refused={"INVALID_ARGUMENTS"})
        cli(current, home, *args, refused={"UNSUPPORTED_OPERATION"})
    else:
        result = cli(current, home, *args)["screen"]
        assert result["format"] == "report-screening-1"
        assert result["report_sha256"] == summary["sha256"]
        assert result["input_sha256"] == summary["input_sha256"]
        assert result["blocker"] == "SCREEN_GROUPS" and result["proposal"] is None
        (group,) = result["groups"]
        (cell,) = group["values"]
        assert cell["task"] == evidence["saved"]["tasks"][0]["id"]
        assert cell["reason"] == "CONTINUATION" and cell["value"] is None
    assert cli(current, home, *head) == before


def handoff(
    previous,
    current,
    home,
    earlier,
    later,
    history,
    fixtures,
    grants,
    replay,
    pending,
    *,
    plans,
    grids,
    evidence,
):
    """Back up before a stopped handoff. A direct switch retains live decisions."""
    archive = home.parent / "原版备份.lmb"
    before = fingerprints(home)
    summary = cli(previous, home, "backup", "--output", archive)
    with archive.open("rb") as stream:
        pin = hashlib.file_digest(stream, "sha256").hexdigest()
    assert cli(current, home, "verify-backup", "--file", archive, "--sha256", pin) == summary
    assert fingerprints(home) == before
    writers = [(current, later)]
    if earlier["schema"] >= 8008:
        writers.append((previous, earlier))
    for program, capabilities in writers:
        with online(program, home):
            live = cli(program, home, "health")
            assert live["build"] == capabilities["build"] and live["mode"] == "PAUSED"
            assert live["queue"]["held"] == 1 and live["counts"]["BLOCKED"] == 0
            if program is current:
                stale_entry(previous, home, stop=live["schema"] >= 8006)
            check_center(program, home, live, foreign=False)
            unchanged(program, home, history, live["schema"])
            assert cli(program, home, *replay)["task"] == pending
            assert cli(program, home, "grants")["grants"] == grants[::-1]
            series_budget(program, home, fixtures, 0)
            if earlier["schema"] >= 8008:
                screening = "report-screening-1" in capabilities["operator_features"]
                assert ("report-screening-1" in live["features"]) == screening
                screen_history(current, home, evidence, old_cli=None if screening else previous)
                assert cli(program, home, "plans") == plans
                assert cli(program, home, "task", "--task", pending["id"])["task"] == pending
                restored_grids(program, home, grids)
                if live["schema"] >= 8009:
                    (binding,) = [g["watch"] for g in grants if g["role"] == "watch"]
                    selector = [v for k, value in binding.items() for v in ("--" + k, value)]
                    status = cli(program, home, "plan-watch", *selector)["watch"]
                    assert status["plan_digest"] == binding["digest"]
                    assert status["held"] == 1 and status["next_step"] == "REVIEW_HOLDS"


def first_measurement(program, home):
    series_budget(program, home, [], 0)
    return import_measurement(
        program,
        home,
        "已核对",
        "csv",
        b"step,split,loss,accuracy\r\n0,val,1.5,\r\n5,val,0.25,0.75",
    )


def alignment(program, home, fixtures):
    """The original CSV and recovered JSONL have two steps in common."""
    first = fixtures[0]["item"]
    second = next(f["item"] for f in fixtures if f["item"]["label"] == "接收中")
    args = [
        "series-compare",
        "--baseline",
        first["id"],
        "--candidate",
        second["id"],
        "--baseline-segment",
        0,
        "--candidate-segment",
        0,
        "--split",
        "val",
        "--metric",
        "loss",
    ]
    preview = cli(program, home, *args)["preview"]
    assert preview["baseline"]["receipt"] == first["receipt"]
    assert preview["candidate"]["receipt"] == second["receipt"]
    args.extend(["--reviewed", preview["digest"]])
    result = cli(program, home, *args, "--from-step", 4, "--limit", 2)
    info = result["comparison"]
    assert info["n"] == 2 and info["total"] == 512 and info["last"]["delta"] == -0.25
    assert [r["step"] for r in result["items"]] == [4, 5] and result["next"] == 5
    files = cli(program, home, *args, "--export", info["evidence"])
    output = home / "comparisons" / info["evidence"]
    assert files["directory"] == output.relative_to(home).as_posix()
    assert hashlib.sha256((output / "comparison.json").read_bytes()).hexdigest() == info["evidence"]
    assert len((output / "aligned.csv").read_bytes().splitlines()) == 513


def review_items(program, home, project):
    """Leave one explicit request outstanding and close two different decisions."""
    samples = []
    for seed, outcome in enumerate(("REQUESTED", "DECLINED", "WITHDRAWN"), 71):
        item = cli(
            program,
            home,
            "draft",
            "--project",
            project,
            "--seeds",
            seed,
            "--rates",
            60,
            "--epochs",
            3,
        )["plan"]
        key = ["--plan", item["id"]]
        choice = [*key, "--digest", item["digest"]]
        initial = cli(program, home, "plans", *key)["items"][0]["review"]
        pending = cli(
            program,
            home,
            "review-request",
            *choice,
            "--revision",
            initial["revision"],
            "--intent",
            "REPLICATION",
        )["review"]
        assert pending["status"] == "REQUESTED" and pending["revision"] > initial["revision"]
        if outcome == "REQUESTED":
            proof = pending
        else:
            reviewed = pending
            if outcome == "WITHDRAWN":
                cli(program, home, "approve", *choice, "--revision", pending["revision"])
                reviewed = cli(program, home, "plans", *key)["items"][0]["review"]
            decision = "DECLINE" if outcome == "DECLINED" else "WITHDRAW"
            proof = cli(
                program,
                home,
                "review-close",
                *choice,
                "--revision",
                reviewed["revision"],
                "--decision",
                decision,
                "--reason",
                "SCOPE",
            )["review"]
        assert proof["status"] == outcome
        samples.append(proof)
    return samples


def restored_reviews(program, home, expected):
    for proof in expected:
        key = ["--plan", proof["plan"]]
        page = cli(program, home, "plans", *key, "--review-state", proof["status"])
        assert len(page["items"]) == 1 and page["items"][0]["review"] == proof
        error = "REVIEW_REQUIRED" if proof["status"] == "REQUESTED" else "REVIEW_CLOSED"
        cli(program, home, "approve", *key, "--digest", proof["digest"], refused={error})


def grid_items(program, home, reviews, name):
    """Use an old parameter version while pinning the latest history observed."""

    def keep(view, *args, refused=None):
        result = cli(
            program,
            home,
            "template-save",
            "--plan",
            view["plan"],
            "--digest",
            view["digest"],
            "--revision",
            view["revision"],
            *args,
            refused=refused,
        )
        return result.get("template")

    assert keep(reviews[0], "--name", "基准 & 变体", refused={"INVALID_NAME"}) is None
    first = keep(reviews[0], "--name", name)
    assert first["name"] == name
    key = ["--template", first["id"]]
    latest = keep(reviews[1], *key, "--head", first["digest"])
    assert latest["previous"] == first["digest"]
    history = cli(program, home, "templates", *key)["items"]
    assert history == [latest, dict(first, head=latest["digest"], head_version=2)]
    args = ["template-apply", *key, "--version", 1, "--digest", first["digest"], "--head"]
    cli(program, home, *args, first["digest"], refused={"TEMPLATE_CHANGED"})
    plan = cli(program, home, *args, latest["digest"], "--rates", 45, "--epochs", 5)["plan"]
    assert plan["seeds"] == first["seeds"] and plan["rates"] == [45] and plan["epochs"] == 5
    assert plan["template"] == dict(
        id=first["id"],
        version=1,
        digest=first["digest"],
        head=latest["digest"],
        changed=["rates", "epochs"],
    )
    assert plan["state"] == "DRAFT" and plan["after"] is None and plan["expires"] is None
    return history, plan


def restored_grids(program, home, grids):
    latest = [history[0] for history, _ in reversed(grids)]
    assert cli(program, home, "templates")["items"] == latest
    assert len({row["name"] for row in latest}) == len(latest)
    for history, plan in grids:
        rows = cli(program, home, "templates", "--template", history[0]["id"])["items"]
        assert rows == history
        query = ["--plan", plan["id"]]
        (item,) = cli(program, home, "plans", *query)["items"]
        assert item["template"] == plan["template"] and item["digest"] == plan["digest"]
        assert item["review"]["status"] == "DRAFT"
        cli(
            program,
            home,
            "enqueue",
            *query,
            "--digest",
            plan["digest"],
            refused={"APPROVAL_REQUIRED"},
        )


def checked_archive(path):
    with path.open("rb") as stream:
        return ["--file", path, "--sha256", hashlib.file_digest(stream, "sha256").hexdigest()]


def rollback(
    previous, current, old, target, copy, archive, version, prior, pending, reviews, grids
):
    """Switch stopped installations in both directions on disposable data only."""
    print("Checking rollback to isolated original schema", version, flush=True)
    base = old.parent
    original = fingerprints(old)
    published = fingerprints(target)
    other = fingerprints(copy)
    future = checked_archive(base / "第二份.lmb")
    sources = checked_archive(archive)
    for folder in (target, copy):
        assert cli(current, folder, "status")["service"] == "STOPPED"
        cli(previous, folder, "start", refused={"INCOMPATIBLE"})
    if version >= 8002:
        # An old reader must refuse a fully valid newer archive, even in a dry run.
        rejected = base / "不得创建"
        siblings = set(base.iterdir())
        for op in (["verify-backup"], ["restore", "--dry-run"], ["restore"]):
            cli(previous, rejected, *op, *future, refused={"INCOMPATIBLE"})
            assert not rejected.exists() and set(base.iterdir()) == siblings
        assert checked_archive(future[1]) == future
        assert cli(previous, old, "verify-backup", *sources)["schema"] == version
    else:
        print("dev7 has no archive commands, only the retained installation can switch back")
    assert fingerprints(old) == original and fingerprints(target) == published
    assert fingerprints(copy) == other
    if version in (8007, 8008):
        # Also test the backup-only rollback path when the retained installation is unavailable.
        recovery = base / "原版恢复"
        preview = cli(previous, recovery, "restore", *sources, "--dry-run")
        assert not recovery.exists() and preview["schema"] == version
        restored = cli(previous, recovery, "restore", *sources)
        assert restored["counts"] == preview["counts"] and restored["blocked"] == 1
        assert restored["revoked"] == 3 and restored["reset_approvals"] == 2
        with online(previous, recovery):
            assert cli(previous, recovery, "health")["mode"] == "PAUSED"
            unchanged(previous, recovery, prior, version)
            restored_reviews(previous, recovery, reviews)
            if version == 8008:
                restored_grids(previous, recovery, grids[:1])
            blocked(previous, recovery, pending)
        assert fingerprints(old) == original
    # The original still has pending work. In this fixture explicitly retire it before resuming.
    with online(previous, old):
        state = cli(previous, old, "health")
        assert state["mode"] == "PAUSED" and state["counts"]["QUEUED"] == 1
        unchanged(previous, old, prior, version)
        restored_reviews(previous, old, reviews)
        (earlier,) = cli(previous, old, "projects")["projects"]
        assert earlier["id"] == pending["project"]
        saved = cli(previous, old, "task", "--task", pending["id"])["task"]
        assert saved["state"] == "QUEUED" and saved["id"] == pending["id"]
        assert cli(previous, old, "cancel", "--task", pending["id"])["task"]["state"] == "CANCELLED"
        assert cli(previous, old, "task", "--task", pending["id"])["task"]["state"] == "CANCELLED"
        project = cli(previous, old, "register", "--name", "回退后独立验证")["project"]["id"]
        approved = plan(previous, old, project, 61)
        (job,) = cli(previous, old, "enqueue", *approved)["tasks"]
        assert cli(previous, old, "resume")["mode"] == "RUNNING"
        finished = task(previous, old, job["id"])
        assert cli(previous, old, "pause")["mode"] == "PAUSED"
        assert cli(previous, old, "health")["counts"]["SUCCEEDED"] == len(prior) + 1
        unchanged(previous, old, [*prior, finished], version)
    assert cli(previous, old, "status")["service"] == "STOPPED"
    assert fingerprints(target) == published and fingerprints(copy) == other
    retained = fingerprints(old)
    with online(current, target):
        assert cli(current, target, "health")["mode"] == "PAUSED"
        assert project not in {item["id"] for item in cli(current, target, "projects")["projects"]}
        restored_grids(current, target, grids)
        blocked(current, target, pending)
    assert cli(current, target, "status")["service"] == "STOPPED"
    assert fingerprints(old) == retained and fingerprints(copy) == other
    assert checked_archive(archive) == sources and checked_archive(future[1]) == future
    print("Rollback verified: separate histories, one fresh old-version run, both services stopped")


def check(base, args, release, wheel, successor):
    old, target = base / "原控制器", base / "恢复 & 数据"
    archive = base / "离线归档.lmb"
    old_version, version = SCHEMAS[release], SCHEMAS[successor]
    compatible = old_version == version
    has_reports = old_version >= 8002
    print("Preparing isolated applications for source schema", old_version, flush=True)
    previous = install(base, wheel, PINS[release], base / "原 app", old)
    if args.candidate_wheel:
        tag = cli(previous, old, "status")["controller"][:16] if compatible else None
        current = install(
            base,
            args.candidate_wheel,
            args.candidate_sha256,
            base / "新 app",
            old if compatible else base / "fresh",
            tag=tag,
        )
    else:
        current = source_snapshot(base)
    before = cli(previous, old, "capabilities")["capabilities"]
    after = cli(current, target, "capabilities")["capabilities"]
    assert before["schema"] == old_version
    assert before["version"] == f"0.1.0.dev{release}"
    assert after["version"] == f"0.1.0.dev{successor}"
    assert after["schema"] == version and not after["automatic_migration"]
    assert before["build"] != after["build"] and not target.exists()
    if version >= 8003:
        assert after["offline_backup_schemas"] == list(range(8001, version + 1))
    if version >= 8004:
        assert {"approved-plan-grant-1", "local-paired-1"} <= set(after["operator_features"])
        assert "submit" in after["mcp"]
    if version >= 8005:
        assert "local-measurements-1" in after["operator_features"]
    if successor >= 12:
        assert "local-maintenance-1" in after["operator_features"]
    if version >= 8006:
        assert {"frozen-report-grant-1", "grant-pages-1"} <= set(after["operator_features"])
        assert len(after["mcp"]["report"]) == 4
        assert ("report" in before["mcp"]) == (old_version >= 8006)
    if successor >= 14:
        assert "local-alignment-1" in after["operator_features"]
        if compatible:
            assert before["mcp"] == after["mcp"]
    if version >= 8007:
        assert "plan-review-1" in after["operator_features"]
        for role, menu in after["mcp"].items():
            assert ("labmoor_controller_request_review" in menu) == (role in ("prepare", "execute"))
    if version >= 8008:
        assert "grid-templates-1" in after["operator_features"]
        if old_version >= 8007:
            previous_menu = {
                k: v
                for k, v in after["mcp"].items()
                if (k != "watch" or old_version >= 8009) and (k != "race" or old_version >= 8011)
            }
            assert before["mcp"] == previous_menu
    if successor >= 17:
        assert "report-screening-1" in after["operator_features"]
        assert ("report-screening-1" in before.get("operator_features", [])) == (release >= 17)
    for since, feature in (
        (22, "browser-revisit-1"),
        (24, "metrics-preview-1"),
        (24, "lightning-csv-1"),
        (26, "tensorboard-scalars-1"),
        (27, "local-selection-1"),
    ):
        assert (feature in after["operator_features"]) == (successor >= since)
        assert (feature in before.get("operator_features", [])) == (release >= since)
    if successor >= 20:
        assert "local-cohort-1" in after["operator_features"]
        assert ("local-cohort-1" in before.get("operator_features", [])) == (release >= 20)
    if version >= 8011:
        assert "race-observer-1" in after["operator_features"]
        assert ("race" in before["mcp"]) == (old_version >= 8011)
        assert after["mcp"]["race"] == [
            "labmoor_controller_health",
            "labmoor_controller_race_status",
            "labmoor_controller_race_curve",
        ]
    if version >= 8010:
        assert "local-race-1" in after["operator_features"]
        assert ("local-race-1" in before.get("operator_features", [])) == (old_version >= 8010)
    if version >= 8009:
        assert "plan-watch-1" in after["operator_features"]
        assert ("watch" in before["mcp"]) == (old_version >= 8009)
        assert after["mcp"]["watch"] == [
            "labmoor_controller_health",
            "labmoor_controller_watch_status",
            "labmoor_controller_watch_curve",
        ]
    if has_reports:
        assert before["source"] == after["source"]
    print("Recording decisions on installed", before["version"], flush=True)
    evidence = None
    prior_reviews = []
    grids = []
    prior_plans = None
    prior_choices = []
    fixtures = []
    predecessor_prefix = None
    with online(previous, old):
        key = cli(previous, old, "register", "--name", "历史实验")["project"]["id"]
        first = plan(previous, old, key, 1)
        done = cli(previous, old, "enqueue", *first)["tasks"][0]
        saved = task(previous, old, done["id"])
        history = [saved]
        if has_reports:
            child = continuation(previous, old, saved, 5)
            history.append(child)
            evidence = report(previous, old, child)
            assert "LEGACY_EVIDENCE" not in evidence["summary"]["warnings"]
        if old_version >= 8005:
            ready = first_measurement(previous, old)
            ready_measurement(previous, old, ready)
            fixtures = [ready]
            if not compatible:
                predecessor_prefix = unfinished(previous, old, 0, "接收中")
                fixtures.append(predecessor_prefix)
                series_budget(previous, old, fixtures, 16384)
        assert cli(previous, old, "pause")["mode"] == "PAUSED"
        consumed = plan(previous, old, key, 2)
        pending = cli(previous, old, "enqueue", *consumed)["tasks"][0]
        if old_version >= 8003:
            pending, old_replay = schedule(previous, old, pending["id"], 0, 9, hold=True)
            prior_choices = schedule_events(previous, old)
            assert [c["state"] for c in prior_choices] == ["HELD"]
        held = plan(previous, old, key, 3)
        grant = cli(
            previous, old, "grant", "--project", key, "--role", "execute", "--seconds", 600
        )["grant"]
        original_grants = [grant]
        if old_version >= 8004:
            original_grants.append(limited_grant(previous, old, key))
        if old_version >= 8006:
            original_grants.append(share_frozen(previous, old, evidence["summary"]))
        if old_version >= 8007:
            prior_reviews = review_items(previous, old, key)
        if old_version >= 8008:
            grids.append(grid_items(previous, old, prior_reviews, "历史参数模板"))
            prior_plans = cli(previous, old, "plans")
            assert prior_plans["next"] is None
            assert sum(p["review"]["status"] == "APPROVED" for p in prior_plans["items"]) == 2
        if old_version >= 8009:
            observer = cli(
                previous,
                old,
                "grant",
                "--project",
                key,
                "--role",
                "watch",
                "--seconds",
                900,
                *consumed,
                "--metric",
                "accuracy",
                "--threshold",
                812,
            )["grant"]
            assert observer["role"] == "watch" and observer["watch"]["plan"] == pending["plan"]
            original_grants.append(observer)
        if compatible:
            live = cli(previous, old, "health")
            assert live["build"] == before["build"]
            check_center(current, old, live, foreign=True)
        cli(current, old, "backup", "--output", archive, refused={"CONTROLLER_BUSY"})
        assert not archive.exists()
    if compatible:
        handoff(
            previous,
            current,
            old,
            before,
            after,
            history,
            fixtures,
            original_grants,
            old_replay,
            pending,
            plans=prior_plans,
            grids=grids,
            evidence=evidence,
        )
    prior_history = history.copy()
    original = fingerprints(old)
    print("Checking offline migration and reviewed new run on", after["version"], flush=True)
    restored = migrate(
        current,
        previous,
        old,
        target,
        archive,
        (old_version, version),
        len(history) + 1,
        retired=len(original_grants) - int(old_version >= 8006) - int(old_version >= 8009),
        report_shares=int(old_version >= 8006),
        watches=int(old_version >= 8009),
        compatible=compatible,
        fixtures=fixtures,
        templates=len(grids),
    )
    if args.candidate_wheel:
        current = install(
            base,
            args.candidate_wheel,
            args.candidate_sha256,
            base / "恢复 app",
            target,
            tag=restored["controller_tag"],
        )
    with online(current, target):
        assert cli(current, target, "health")["mode"] == "PAUSED"
        unchanged(current, target, history, version)
        restored_reviews(current, target, prior_reviews)
        if predecessor_prefix:
            prior = predecessor_prefix["item"]
            item = cli(current, target, "series-info", "--series", prior["id"])["series"]
            assert item == dict(
                prior, revision=prior["revision"] + 1, state="PAUSED", updated=item["updated"]
            )
            series_change(current, target, "series-resume", prior, refused={"SERIES_CONFLICT"})
            resumed = series_change(current, target, "series-resume", item)["series"]
            assert resumed["state"] == "RECEIVING" and resumed["received"] == 49152
            predecessor_prefix["item"] = resumed
            series_budget(current, target, fixtures, 16384)
        blocked(current, target, pending)
        if prior_choices:
            assert schedule_events(current, target) == prior_choices
            cli(current, target, *old_replay, refused={"SCHEDULE_CONFLICT"})
        grants = retired_grants(current, target, original_grants)
        plans = {p["id"]: p for p in cli(current, target, "plans")["items"]}
        assert plans[held[1]]["state"] == "DRAFT" and plans[held[1]]["expires"] is None
        cli(current, target, "enqueue", *consumed, refused={"ALREADY_CONSUMED"})
        if has_reports:
            report(current, target, child, evidence)
            if successor >= 17:
                screen_history(current, target, evidence)
            cli(current, target, "enqueue", *held, refused={"APPROVAL_REQUIRED"})
        else:
            rechecked = task(current, target, done["id"])
            assert not rechecked["can_continue"]
            assert rechecked["continuation_reason"] == "RUNTIME_UNVERIFIED"
            cli(current, target, "approve", *held, refused={"RUNTIME_UNVERIFIED"})
            cli(
                current,
                target,
                "continuation",
                "--task",
                done["id"],
                "--epochs",
                5,
                refused={"RUNTIME_UNVERIFIED"},
            )
            evidence = report(current, target, saved)
            assert "LEGACY_EVIDENCE" in evidence["summary"]["warnings"]
        fresh = cli(current, target, "register", "--name", "新实验")["project"]["id"]
        review = plan(current, target, fresh, 4)
        new = cli(current, target, "enqueue", *review)["tasks"][0]
        if version >= 8003:
            schedule(current, target, new["id"], 0, 8, hold=True)
            released, _ = schedule(current, target, new["id"], 1, 7, hold=False)
        assert cli(current, target, "resume")["mode"] == "RUNNING"
        complete = task(current, target, new["id"])
        if version >= 8003:
            assert complete["task"]["dispatch"] == dict(released["dispatch"], status="TERMINAL")
        history.append(complete)
        if has_reports:
            history.append(continuation(current, target, child, 7))
        counts = cli(current, target, "health")["counts"]
        assert counts["BLOCKED"] == 1 and counts["SUCCEEDED"] == len(history)
        assert counts["QUEUED"] == 0
        if version >= 8005:
            if old_version >= 8005:
                series_budget(current, target, fixtures, 16384 if predecessor_prefix else 0)
            else:
                ready = first_measurement(current, target)
            ready_measurement(current, target, ready)
        if version >= 8003:
            assert cli(current, target, "pause")["mode"] == "PAUSED"
            review = plan(current, target, fresh, 5)
            waiting = cli(current, target, "enqueue", *review)["tasks"][0]
            waiting, replay = schedule(current, target, waiting["id"], 0, 9, hold=True)
            choices = schedule_events(current, target)
            assert choices[: len(prior_choices)] == prior_choices
            assert [c["state"] for c in choices[len(prior_choices) :]] == [
                "HELD",
                "RELEASED",
                "HELD",
            ]
            assert cli(current, target, "health")["queue"]["held"] == 1
        if version >= 8004:
            grants.append(limited_grant(current, target, fresh))
        if version >= 8005:
            fixtures = mixed_measurements(current, target, ready, predecessor_prefix)
            series_budget(current, target, fixtures, 32768)
        if version >= 8006:
            grants.append(share_frozen(current, target, evidence["summary"]))
        if version >= 8007:
            pending_reviews = review_items(current, target, fresh)
        if version >= 8008:
            restored_grids(current, target, grids)
            grids.append(grid_items(current, target, pending_reviews, "恢复后参数模板"))
        if version >= 8009:
            selector = [*review, "--metric", "f1", "--threshold", 700]
            watched = cli(current, target, "plan-watch", *selector)["watch"]
            assert watched["held"] == 1 and watched["next_step"] == "REVIEW_HOLDS"
            grant = cli(
                current,
                target,
                "grant",
                "--role",
                "watch",
                "--seconds",
                600,
                "--project",
                fresh,
                *selector,
            )["grant"]
            assert grant["watch"]["plan"] == waiting["plan"] and grant["role"] == "watch"
            grants.append(grant)
    if version >= 8003:
        print("Checking second recovery, schedule history and exact report files", flush=True)
        copy = base / "再次恢复"
        published = fingerprints(target)
        second = migrate(
            current,
            previous,
            target,
            copy,
            base / "第二份.lmb",
            (version, version),
            len(history) + 2,
            retired=int(version >= 8004),
            report_shares=int(version >= 8006),
            watches=int(version >= 8009),
            compatible=compatible,
            fixtures=fixtures,
            templates=len(grids),
        )
        assert second["source_controller_tag"] == restored["controller_tag"]
        if compatible:
            # Read the new writer's evidence using the installed old CLI on a disposable copy.
            with online(previous, copy):
                old_live = cli(previous, copy, "health")
                assert old_live["build"] == before["build"] and old_live["mode"] == "PAUSED"
                unchanged(previous, copy, history, version)
                if old_version >= 8008:
                    restored_grids(previous, copy, grids)
                    restored_reviews(previous, copy, [*prior_reviews, *pending_reviews])
                    blocked(previous, copy, pending)
                    blocked(previous, copy, waiting)
                    assert schedule_events(previous, copy) == choices
                    if old_version >= 8009:
                        retired_grants(previous, copy, grants)
                        closed = cli(previous, copy, "plan-watch", *selector)["watch"]
                        assert closed["verdict"] == "INCOMPLETE" and closed["held"] == 0
                records = cli(previous, copy, "series-list")["items"]
                assert [item["state"] for item in records] == [
                    "CANCELLED",
                    "PAUSED",
                    "PAUSED",
                    "QUEUED",
                    "READY",
                ]
                assert records[-1] == ready["item"]
        with online(current, copy):
            status = cli(current, copy, "health")
            assert status["mode"] == "PAUSED" and status["queue"]["pending"] == 0
            assert status["counts"]["BLOCKED"] == 2
            assert not cli(current, copy, "tasks", "--held")["items"]
            unchanged(current, copy, history, version)
            blocked(current, copy, pending)
            blocked(current, copy, waiting)
            assert schedule_events(current, copy) == choices
            cli(current, copy, *replay, refused={"SCHEDULE_CONFLICT"})
            report(current, copy, child if has_reports else saved, evidence)
            if version >= 8004:
                retired_grants(current, copy, grants)
            if version >= 8007:
                restored_reviews(current, copy, [*prior_reviews, *pending_reviews])
            if version >= 8008:
                restored_grids(current, copy, grids)
            if version >= 8009:
                ended = cli(current, copy, "plan-watch", *selector)["watch"]
                assert ended["plan_digest"] == watched["plan_digest"]
                assert ended["verdict"] == "INCOMPLETE" and ended["finished"] == 1
                assert ended["trials"][0]["state"] == "BLOCKED" and ended["held"] == 0
                assert not (copy / "credentials" / (grant["id"] + ".key")).exists()
            if version >= 8005:
                restored_measurements(current, copy, fixtures)
            assert cli(current, copy, "resume")["mode"] == "RUNNING"
            assert cli(current, copy, "health")["queue"]["pending"] == 0
            if version >= 8005:
                for fixture in fixtures[1:3]:
                    ready_measurement(current, copy, fixture)
                series_budget(current, copy, fixtures, 16384)
                if successor >= 14:
                    alignment(current, copy, fixtures)
        assert fingerprints(target) == published
    assert fingerprints(old) == original and cli(previous, old, "status")["service"] == "STOPPED"
    assert fingerprints(old) == original
    if version >= 8008 and not compatible:
        rollback(
            previous,
            current,
            old,
            target,
            copy,
            archive,
            old_version,
            prior_history,
            pending,
            prior_reviews,
            grids,
        )
    print(
        "Installed",
        before["version"],
        old_version,
        "to",
        "installed" if args.candidate_wheel else "checkout",
        after["version"],
        version,
    )
    if compatible:
        print(
            "Same schema, stopped handoffs both ways, maintenance controls refused on live mismatch"
        )
    else:
        print(
            "Direct starts refused both ways, source unchanged, clean rehearsal and paused restore"
        )
    print(
        "Consumed plans preserved, one blocked, initial approvals and grants retired",
        len(original_grants),
    )
    print("All original points and checkpoints matched, one independently approved fresh run")
    if version >= 8003:
        print("Restored twice, matched report JSON/CSV, scheduling decisions", len(choices))
    if version >= 8004:
        print("Limited grant revoked, binding history intact, approval reset, old receipts absent")
    if version >= 8005:
        print(
            "Five measurement states, exact prefixes, paused restore, explicit resume and exports"
        )
    if version >= 8006:
        print("Frozen report binding and receipt preserved without access on the new root")
    if version >= 8007:
        print("Review requests, declined drafts and withdrawn approvals preserved with no dispatch")
    if version >= 8008:
        print(
            "Templates with two versions and pinned unapproved variants after recovery", len(grids)
        )
    if successor >= 14:
        print("Compared two recovered sources at exact steps and exported all 512 union rows")
    if predecessor_prefix:
        print("Original 49152-byte prefix restored twice, resumed and verified byte for byte")
    if has_reports:
        print("Continuation 3 -> 5 -> 7 preserved the original prefixes and distinct attempts")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for release in PINS:
        parser.add_argument(f"--dev{release}-wheel", type=Path)
    parser.add_argument("--candidate-wheel", type=Path)
    parser.add_argument("--candidate-sha256")
    args = parser.parse_args()
    sources = [(release, getattr(args, f"dev{release}_wheel")) for release in PINS]
    selected = [(release, wheel) for release, wheel in sources if wheel]
    if not selected:
        parser.error("select at least one source from --dev7-wheel through --dev28-wheel")
    if (args.candidate_wheel is None) != (args.candidate_sha256 is None):
        parser.error("use --candidate-wheel with --candidate-sha256")
    if args.candidate_wheel and not re.fullmatch("[0-9a-f]{64}", args.candidate_sha256):
        parser.error("expected a lowercase SHA-256 for --candidate-sha256")
    pinned = {pin: release for release, pin in PINS.items()}
    successor = pinned.get(args.candidate_sha256, 33)
    if any(release >= successor for release, _ in selected):
        parser.error("choose a successor newer than every selected source")
    assert sys.flags.isolated
    for release, wheel in selected:
        with tempfile.TemporaryDirectory(prefix="lm-update-") as directory:
            check(Path(directory).resolve(), args, release, wheel, successor)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without optimization")
    try:
        main()
    except Exception as error:
        lines = [
            frame.lineno
            for frame in traceback.extract_tb(error.__traceback__)
            if Path(frame.filename).name == Path(__file__).name
        ]
        print("Controller upgrade check failed", type(error).__name__, lines)
        raise SystemExit(1) from None
