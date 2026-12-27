"""The offline kit retains exact bytes across clocks and local release directories."""

import hashlib
import os
import re
import runpy
import zipfile
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
BUILD = runpy.run_path(str(TOOLS / "build-candidate.py"))
KIT = BUILD["offline_kit"]


def chapters(template):
    links = re.findall('href="([^"]+)"', template)
    numbers = range(27, 55)
    assert set(links) == {f"Manual.html#chapter-{i}" for i in numbers}
    assert len(links) == len(numbers)
    guides = [next((TOOLS.parent / "docs").glob(f"{n}-*.md")).name for n in numbers]
    assert BUILD["OFFLINE_GUIDES"] == tuple("docs/" + name for name in guides)
    return guides


def test_candidate_requires_validation_selection_checks_and_guide():
    required = {
        "docs/47-validation-selection.md",
        "tools/check-selection.py",
        "tools/check-selection.mjs",
        "src/labmoor/workbench/static/selection.js",
        "src/labmoor/controller/selection.py",
        "tests/test_controller_selection.py",
        "tests/test_controller_selection_view.py",
        "tools/check-alignment.py",
        "tools/check-controller-series.py",
    }
    manifest = (TOOLS.parent / "MANIFEST.in").read_text("utf-8").splitlines()
    assert all(manifest.count("include " + path) == 1 for path in required)
    assert required <= BUILD["REQUIRED_SDIST"]
    assert all((TOOLS.parent / path).is_file() for path in required)


def test_selection_guide_uses_validation_only_and_readable_exact_rows():
    import ast
    import json
    import math

    from labmoor.controller import cohort_view, selection, series, series_codec
    from labmoor.private import digest

    guide = (TOOLS.parent / "docs/47-validation-selection.md").read_text("utf-8")
    # Only parse the literal data. No execution of instructions from a guide.
    (cases,) = re.findall(r"^trials = (\[.*?\n\])$", guide, re.M | re.S)
    rows = ast.literal_eval(cases)
    (example,) = re.findall(r"```json\n(.*?)```", guide, re.S)
    plan = json.loads(example)
    members = [m for g in plan["groups"] for m in g["members"]]
    snapshots = {}
    for member, (label, losses, scores) in zip(members, rows, strict=True):
        assert member["unit"] == int(label[1:])
        assert member["segment"] == 0
        lines = ["step,split,loss,f1"]
        for step, loss, score in zip(plan["steps"], losses, scores, strict=True):
            lines.extend([f"{step},val,{loss},", f"{step},test,,{score}"])
        data = ("\n".join(lines) + "\n").encode("ascii")
        points = series_codec.parse(data, "csv")
        summary = series_codec.summarize(points)
        item = dict(
            id=member["id"],
            label=label,
            format="csv",
            size=len(data),
            rows=len(points),
            state="READY",
            sha256=hashlib.sha256(data).hexdigest(),
        )
        item["receipt"] = series.receipt(item, summary)
        snapshots[item["id"]] = (item, data, summary)
    sources, selected = [], {}
    for key, snapshot in snapshots.items():
        source, runs = cohort_view._candidates(snapshot, plan, 0)
        sources.append(source)
        selected[key] = runs

    preview = dict(format=selection.FORMAT, design=plan, units=[17, 29], sources=sources)
    preview["digest"] = digest(preview)
    result = selection.compute(preview, selected)
    assert [cell["chosen"] for cell in result["cells"]] == [5, 5, 0, 10]
    assert [cell["tied"] for cell in result["cells"]] == [1, 2, 1, 1]
    assert [g["mean"] for g in result["groups"]] == [0.625, 0.875]
    assert result["groups"][1]["delta_mean"] == 0.25
    assert math.isclose(result["groups"][1]["delta_stdev"], 0.17678, abs_tol=0.000005)


def test_candidate_requires_research_report_library_checks_and_guide():
    required = {
        "docs/48-research-report-library.md",
        "tools/check-report-library.py",
        "tools/check-report-library.mjs",
        "tests/report_library_fixture.py",
        "src/labmoor/workbench/static/reportlibrary.js",
        "src/labmoor/research/report_library.py",
        "src/labmoor/research/report_projection.py",
        "tests/test_research_report_projection.py",
        "tests/test_research_report_library.py",
        "tools/check-transfer-review.py",
        "tests/transfer_view_fixture.py",
    }
    manifest = (TOOLS.parent / "MANIFEST.in").read_text("utf-8").splitlines()
    assert all(manifest.count("include " + path) == 1 for path in required)
    assert required <= BUILD["REQUIRED_SDIST"]
    assert all((TOOLS.parent / path).is_file() for path in required)


def test_candidate_requires_workbench_return_checks_and_guide():
    required = {
        "docs/49-workbench-return.md",
        "tools/check-research-return.mjs",
        "src/labmoor/workbench/revisit.py",
        "tests/test_workbench_revisit.py",
        "tools/check-installed-return.mjs",
    }
    manifest = (TOOLS.parent / "MANIFEST.in").read_text("utf-8").splitlines()
    assert all(manifest.count("include " + path) == 1 for path in required)
    assert required <= BUILD["REQUIRED_SDIST"]
    assert all((TOOLS.parent / path).is_file() for path in required)


def test_candidate_requires_report_series_checks_and_guide():
    required = {
        "docs/50-report-series.md",
        "tools/check-report-series.py",
        "tools/check-report-series.mjs",
        "tests/report_series_fixture.py",
        "src/labmoor/workbench/static/reportseries.js",
        "src/labmoor/research/report_series.py",
        "src/labmoor/research/report_export.py",
        "src/labmoor/controller/series_files.py",
        "tests/test_research_report_series.py",
        "tests/test_research_report_export.py",
        "tools/check-report-library.py",
        "tests/report_library_fixture.py",
        "tools/check-selection.py",
    }
    manifest = (TOOLS.parent / "MANIFEST.in").read_text("utf-8").splitlines()
    assert all(manifest.count("include " + path) == 1 for path in required)
    assert required <= BUILD["REQUIRED_SDIST"]
    assert all((TOOLS.parent / path).is_file() for path in required)


def test_candidate_requires_workbench_service_checks_and_guide():
    required = {
        "docs/51-workbench-service.md",
        "src/labmoor/workbench/background.py",
        "src/labmoor/workbench/channel.py",
        "src/labmoor/workbench/managed.py",
        "tools/check-research-background.mjs",
        "tests/test_workbench_desktop.py",
        "tests/test_workbench_background_cli.py",
        "tests/test_workbench_managed.py",
    }
    manifest = (TOOLS.parent / "MANIFEST.in").read_text("utf-8").splitlines()
    assert all(manifest.count("include " + path) == 1 for path in required)
    assert required <= BUILD["REQUIRED_SDIST"]
    assert all((TOOLS.parent / path).is_file() for path in required)


def test_candidate_requires_research_manager_checks_and_guide():
    required = {
        "docs/52-research-manager.md",
        "src/labmoor/workbench/desktop.py",
        "src/labmoor/workbench/maintenance.py",
        "tests/test_research_desktop.py",
        "tests/test_research_maintenance.py",
        "tests/test_research_manager_binding.py",
        "tools/check-research-desktop.py",
    }
    manifest = (TOOLS.parent / "MANIFEST.in").read_text("utf-8").splitlines()
    assert all(manifest.count("include " + path) == 1 for path in required)
    assert required <= BUILD["REQUIRED_SDIST"]
    assert all((TOOLS.parent / path).is_file() for path in required)


def test_candidate_requires_training_arguments_checks_and_guide():
    required = {
        "docs/53-training-arguments.md",
        "src/labmoor/research/argument_review.py",
        "src/labmoor/research/argument_tokens.py",
        "src/labmoor/workbench/static/arguments.js",
        "tests/test_research_argument_review.py",
        "tools/check-research-matrix.mjs",
        "tests/research_matrix_fixture.py",
    }
    manifest = (TOOLS.parent / "MANIFEST.in").read_text("utf-8").splitlines()
    assert all(manifest.count("include " + path) == 1 for path in required)
    assert required <= BUILD["REQUIRED_SDIST"]
    assert all((TOOLS.parent / path).is_file() for path in required)


def test_candidate_requires_resource_directories_checks_and_guide():
    required = {
        "docs/54-resource-directories.md",
        "src/labmoor/research/survey_frames.py",
        "tests/test_research_directory_capacity.py",
        "tools/check-research-matrix.py",
        "tools/check-research-matrix.mjs",
        "tests/research_matrix_fixture.py",
    }
    manifest = (TOOLS.parent / "MANIFEST.in").read_text("utf-8").splitlines()
    assert all(manifest.count("include " + path) == 1 for path in required)
    assert required <= BUILD["REQUIRED_SDIST"]
    assert all((TOOLS.parent / path).is_file() for path in required)


def test_candidate_requires_tensorboard_guide_writer_checks_and_preview():
    required = {
        "docs/46-tensorboard-scalars.md",
        "tools/check-event-import.py",
        "tools/check-pytorch-events.py",
        "tools/check-tensorboard.mjs",
        "src/labmoor/workbench/static/eventpreview.js",
        "src/labmoor/controller/tensorboard_events.py",
        "src/labmoor/controller/tensorboard_wire.py",
        "src/labmoor/research/scalars.py",
        "tests/test_controller_tensorboard_events.py",
        "tests/test_controller_tensorboard_wire.py",
        "tests/test_controller_tensorboard_cli.py",
        "tests/test_controller_file_preview.py",
        "tests/test_controller_lifecycle.py",
        "tools/check-controller-series.py",
        "tools/controller-releases.mjs",
    }
    manifest = (TOOLS.parent / "MANIFEST.in").read_text("utf-8").splitlines()
    assert all(manifest.count("include " + path) == 1 for path in required)
    assert required <= BUILD["REQUIRED_SDIST"]
    assert all((TOOLS.parent / path).is_file() for path in required)


def test_tensorboard_guide_replays_catalog_mapping_and_event_frame(tmp_path, capsys):
    import base64
    import json
    import shlex

    from labmoor import cli
    from labmoor.controller import file_preview, series_codec
    from labmoor.research import scalars

    guide = (TOOLS.parent / "docs" / "46-tensorboard-scalars.md").read_text("utf-8")
    # Read only the synthetic data and arguments, never execute a manual's script.
    ((rows, clock),) = re.findall(
        r"^rows = (\[.*?\])\n_, data = scalars.file\(rows, ([0-9.]+)\)$", guide, re.M | re.S
    )
    _, data = scalars.file(json.loads(rows), float(clock))
    assert len(data) == 282 and hashlib.sha256(data).hexdigest() in guide
    source, output = tmp_path / "events.out.tfevents.demo", tmp_path / "converted-events"
    source.write_bytes(data)
    (prefix,) = re.findall(
        r"^    \$Reply = & \$Python -I -B -m labmoor (.+) @args --json$", guide, re.M
    )
    assert prefix == "controller tensorboard-convert --file $Source"
    (options,) = re.findall(r"^\$Options = @\((.+)\)$", guide, re.M)
    args = shlex.split(options.replace(",", " "))
    assert args == ["--map", "1:train:loss", "--map", "2:val:accuracy"]
    calls = re.findall(r"^\$\w+ = Invoke-LabMoorEventReview (.+)$", guide, re.M)
    assert calls == [
        "--catalog",
        "@Options",
        "@Options --out $Out --accept $Digest",
        "@Options --verify $Out --accept $Digest",
    ]
    variables = {"$Source": str(source), "$Out": str(output)}

    def invoke(arguments):
        line = prefix + " " + arguments.replace("@Options", shlex.join(args))
        argv = [variables.get(token, token) for token in shlex.split(line)]
        assert cli.main([*argv, "--json"]) == 0
        result = json.loads(capsys.readouterr().out)
        assert result.pop("ok")
        return result

    catalog = invoke(calls[0])["catalog"]
    assert catalog["source"]["records"] == 5
    first, hidden = catalog["tags"]
    assert first["name"] == "step/split_train/loss" and hidden["name"] is None
    assert hidden["sha256"] == hashlib.sha256(b"step/split_eval/accuracy").hexdigest()
    assert hidden["sha256"] in guide
    assert invoke("")["preview"]["output"]["rows"] == 2
    preview = invoke(calls[1])["preview"]
    assert not output.exists()
    assert preview["digest"] in guide and preview["output"]["sha256"] in guide
    assert preview["output"]["size"] == 211 and preview["output"]["rows"] == 4
    assert [(g["split"], g["rows"]) for g in preview["groups"]] == [("train", 2), ("val", 2)]
    variables["$Digest"] = preview["digest"]
    assert invoke(calls[2]) == dict(preview=preview, written=True)
    assert invoke(calls[3]) == dict(preview=preview, verified=True)
    points = series_codec.parse((output / "measurements.jsonl").read_bytes(), "jsonl")
    curve = series_codec.curve(points, 0, "val", "accuracy")
    assert [(p["line"], p["step"], p["value"]) for p in curve["samples"]] == [
        (2, 1, 0.625),
        (4, 3, 0.875),
    ]
    proof = json.loads((output / "provenance.json").read_bytes())
    line = proof["lines"][1]
    assert line["line"] == 2 and line["sha256"] == points[1]["sha256"]
    assert line["fields"]["accuracy"] == [dict(frame=3, index=1, tag=2, encoding="simple32")]
    assert proof["source_frames"][1] == dict(
        frame=3, offset=99, length=62, sha256=hashlib.sha256(data[99:161]).hexdigest()
    )

    session = file_preview.Previews()
    for kind, mapping, expected in (
        ("event-catalog", None, catalog),
        ("tensorboard", args[1::2], preview),
    ):
        chosen = dict(
            kind=kind,
            size=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
            restart_at=[],
            mappings=mapping,
            omit_zero_lr=False,
        )
        item = session.handle("file-preview-start", chosen)
        assert item["seconds"] == 180 and item["chunk"] > len(data)
        body = dict(id=item["id"], offset=0, data=base64.b64encode(data).decode())
        assert session.handle("file-preview-append", body) == dict(
            received=len(data), preview=expected
        )
        if kind == "event-catalog":
            continue
        for part in ("output", "provenance"):
            request = dict(id=item["id"], offset=0, part=part, digest=preview["digest"])
            block = session.handle("file-preview-read", request)
            assert block["next"] is None
            assert (
                base64.b64decode(block["data"], validate=True)
                == (output / preview[part]["file"]).read_bytes()
            )
        assert session.handle("file-preview-drop", {"id": item["id"]}) == dict(closed=True)


def test_candidate_requires_matrix_guide_checks_fixture_and_runtime():
    required = {
        "docs/45-research-matrix.md",
        "tools/check-research-matrix.py",
        "tools/check-research-matrix.mjs",
        "tools/measure-research-matrix.py",
        "tools/check-installed-return.mjs",
        "tools/install-local.py",
        "tools/check-transfer-review.py",
        "tests/transfer_view_fixture.py",
        "tests/research_matrix_fixture.py",
        "tests/test_research_matrix.py",
        "tests/test_research_plan_stream.py",
        "src/labmoor/workbench/static/matrix.js",
        "src/labmoor/research/matrix.py",
        "src/labmoor/research/matrix_history.py",
        "src/labmoor/research/matrix_design.py",
    }
    manifest = (TOOLS.parent / "MANIFEST.in").read_text("utf-8").splitlines()
    assert all(manifest.count("include " + path) == 1 for path in required)
    assert required <= BUILD["REQUIRED_SDIST"]
    assert all((TOOLS.parent / path).is_file() for path in required)


def test_matrix_guide_checks_review_save_and_lookup_on_disposable_drafts(tmp_path, capsys):
    import json
    import shlex
    from unittest.mock import patch

    from labmoor import cli, transport

    guide = (TOOLS.parent / "docs" / "45-research-matrix.md").read_text("utf-8")
    (argv,) = re.findall(r"```text\n(.*?)\n```", guide, re.S)
    (spec,) = re.findall(r"^\$Spec = @\(\n(.*?)^\)$", guide, re.M | re.S)
    calls = re.findall(
        r"^& \$Python -I -B -m labmoor --home \$Research research (.+) --json$", guide, re.M
    )
    assert calls == [
        "drafts",
        "matrix @Spec",
        "matrix @Spec --save $Reviewed",
        "matrix-view --matrix $Reviewed",
        "verify",
    ]
    prepare = runpy.run_path(str(TOOLS / "measure-research-matrix.py"))["prepare"]
    with patch.object(transport, "_run", side_effect=AssertionError):
        home, parent = prepare(tmp_path)
        variables = {"$Plan": parent["id"], "$Confirm": parent["confirm"]}

        def run(line):
            tokens = shlex.split(line.replace("@Spec", spec.replace(",", " ")))
            args = [variables.get(token, token) for token in tokens]
            assert cli.main(["--home", str(home), "research", *args, "--json"]) == 0
            result = json.loads(capsys.readouterr().out)
            assert result["ok"]
            return result

        (draft,) = run(calls[0])["drafts"]["plans"]
        assert draft["id"] == parent["id"] and draft["confirm"] == parent["confirm"]
        assert draft["settings"]["argv"] == argv.splitlines()
        preview = run(calls[1])["matrix"]
        assert preview["saved"] is False and preview["count"] == 6
        assert preview["snapshot"] == draft["snapshot"] and preview["axis"] == "seed"
        assert preview["position"] == 2 and preview["unit_position"] == 4
        assert [(row["value"], row["unit"]) for row in preview["rows"]] == [
            (value, unit) for value in ("1e-3", "0.02") for unit in ("17", "43", "0")
        ]
        vector = json.dumps(preview["rows"][3]["argv"], separators=(",", ":"))
        assert f"第 4 项应为 `{vector}`" in guide
        variables["$Reviewed"] = preview["id"]
        saved = run(calls[2])["matrix"]
        assert saved["saved"] is True and saved["id"] == preview["id"]
        assert all(row["phase"] == "DRAFT" and row["run"] is None for row in saved["rows"])
        assert run(calls[3])["matrix"] == saved
        check = run(calls[4])["verification"]
        assert check["ok"] and not check["runs"]
        assert check["plans"] == dict(total=7, open=7, closed=0, linked=0)


def test_candidate_requires_preview_guide_converter_example_and_cli_check():
    support = {
        "docs/44-file-preview.md",
        "examples/lightning.synthetic.csv",
        "tools/check-lightning.py",
        "tools/check-controller-series.py",
        "tools/check-manual.mjs",
    }
    runtime = {
        "src/labmoor/controller/file_preview.py",
        "src/labmoor/controller/lightning_csv.py",
        "src/labmoor/controller/trainer_cli.py",
        "src/labmoor/controller/trainer_history.py",
    }
    manifest = (TOOLS.parent / "MANIFEST.in").read_text("utf-8").splitlines()
    assert all(manifest.count("include " + path) == 1 for path in support)
    assert support | runtime <= BUILD["REQUIRED_SDIST"]
    assert all((TOOLS.parent / path).is_file() for path in support | runtime)
    assert set(BUILD["OFFLINE_SAMPLES"]) == {
        "examples/metrics.synthetic.csv",
        "examples/metrics.candidate.synthetic.csv",
        "examples/trainer.synthetic.json",
        "examples/lightning.synthetic.csv",
    }


def test_candidate_requires_observer_guide_mcp_and_browser_checks():
    support = {
        "docs/43-race-observation.md",
        "tools/check-race-mcp.py",
        "tools/check-race-observer.mjs",
        "tools/check-codex.py",
        "tools/check-controller-series.py",
        "tools/check-controller-mcp.py",
        "tools/controller-releases.mjs",
    }
    runtime = {
        "src/labmoor/agent/controller.py",
        "src/labmoor/agent/race_observer.py",
        "src/labmoor/controller/race_observer.py",
        "src/labmoor/controller/permits.py",
        "src/labmoor/workbench/static/racing.js",
        "src/labmoor/workbench/static/planner.js",
    }
    manifest = (TOOLS.parent / "MANIFEST.in").read_text("utf-8").splitlines()
    assert all(manifest.count("include " + path) == 1 for path in support)
    assert support | runtime <= BUILD["REQUIRED_SDIST"]
    assert all((TOOLS.parent / path).is_file() for path in support | runtime)


def test_candidate_requires_transfer_guide_cli_and_browser_support():
    support = {
        "docs/42-transfer-review.md",
        "tools/check-transfer-review.py",
        "tools/check-transfer-review.mjs",
        "tests/transfer_view_fixture.py",
    }
    runtime = {
        "src/labmoor/research/object_health.py",
        "src/labmoor/research/sync_batch.py",
        "src/labmoor/workbench/static/library.js",
    }
    manifest = (TOOLS.parent / "MANIFEST.in").read_text("utf-8").splitlines()
    assert all(manifest.count("include " + path) == 1 for path in support)
    assert support | runtime <= BUILD["REQUIRED_SDIST"]
    assert all((TOOLS.parent / path).is_file() for path in support | runtime)


def test_candidate_requires_racing_guide_checks_and_runtime():
    support = {
        "docs/41-bounded-racing.md",
        "tools/check-racing.py",
        "tools/check-racing.mjs",
        "tools/check-race-switch.py",
    }
    runtime = {
        "src/labmoor/controller/race_rules.py",
        "src/labmoor/controller/race_history.py",
        "src/labmoor/controller/racing.py",
        "src/labmoor/workbench/static/racing.js",
    }
    manifest = (TOOLS.parent / "MANIFEST.in").read_text("utf-8").splitlines()
    assert all(manifest.count("include " + path) == 1 for path in support)
    assert support | runtime <= BUILD["REQUIRED_SDIST"]
    assert all((TOOLS.parent / path).is_file() for path in support | runtime)


def test_offline_links_preserve_examples_and_never_point_outside_kit():
    template = (TOOLS / "candidate-start.html").read_text("utf-8")
    guides = chapters(template)
    paths = (*("docs/" + name for name in guides), *BUILD["OFFLINE_SAMPLES"])
    installed = {Path(path).name for path in paths}
    examples = re.compile(r"```.*?```", re.S)
    for name in guides:
        doc = (TOOLS.parent / "docs" / name).read_bytes()
        flat = BUILD["offline_links"](doc, paths).decode("utf-8")
        assert examples.findall(flat) == examples.findall(doc.decode("utf-8"))
        for link in re.findall(r"\]\(([^()\s]+)\)", examples.sub("", flat)):
            assert link.partition("#")[0] in installed
        if name in (
            "41-bounded-racing.md",
            "42-transfer-review.md",
            "43-race-observation.md",
            "45-research-matrix.md",
            "46-tensorboard-scalars.md",
            "47-validation-selection.md",
            "48-research-report-library.md",
            "49-workbench-return.md",
            "50-report-series.md",
            "51-workbench-service.md",
            "52-research-manager.md",
            "53-training-arguments.md",
            "54-resource-directories.md",
        ):
            assert flat == doc.decode("utf-8")
        if name == "44-file-preview.md":
            assert "(lightning.synthetic.csv)" in flat and "../examples/" not in flat
        if name == "37-trainer-history.md":
            assert "(trainer.synthetic.json)" in flat and "docs/adr/0072-" in flat


def test_deterministic_unpacked_install_guide_and_internal_hashes(tmp_path):
    first, second = tmp_path / "一次", tmp_path / "二 &"
    for target in (first, second):
        target.mkdir()
    template = (TOOLS / "candidate-start.html").read_text("utf-8")
    for name in ("COMMIT_TEXT", "VERSION_TEXT", "BUILD_TEXT", "WHEEL_TEXT"):
        assert template.count(name) == 1
    assert "<script" not in template and "http://" not in template and "https://" not in template
    names = chapters(template)
    inputs = [TOOLS.parent / "docs" / name for name in names]
    samples = [Path(path).name for path in BUILD["OFFLINE_SAMPLES"]]
    for name in samples:
        assert name in template
        inputs.append(TOOLS.parent / "examples" / name)
    manual = tmp_path / "Manual.html"
    render = runpy.run_path(str(TOOLS / "offline-manual.py"))["render"]
    manual.write_bytes(render(inputs[: len(names)], inputs[len(names) :]))
    inputs.append(manual)
    stub = tmp_path / "START-HERE.html"
    stub.write_text(template, encoding="utf-8")
    inputs.append(stub)
    original = KIT(first, "0.1.0.dev8", "1786400000", inputs)
    os.utime(stub, (1750000000, 1750000000))
    repeated = KIT(second, "0.1.0.dev8", "1786400000", inputs)
    assert original.read_bytes() == repeated.read_bytes()
    with zipfile.ZipFile(original) as archive:
        assert set(archive.namelist()) == {
            *names,
            *samples,
            "START-HERE.html",
            "Manual.html",
            "SHA256SUMS",
        }
        hashes = dict(
            line.split("  ")[::-1] for line in archive.read("SHA256SUMS").decode().splitlines()
        )
        for path in inputs:
            assert archive.read(path.name) == path.read_bytes()
            assert hashlib.sha256(path.read_bytes()).hexdigest() == hashes[path.name]
    with pytest.raises(FileExistsError):
        KIT(first, "0.1.0.dev8", "1786400000", inputs)


def test_reject_ambiguous_or_unexpected_support_files_before_publication(tmp_path):
    left, right = tmp_path / "A", tmp_path / "B"
    left.mkdir()
    right.mkdir()
    a = left / "one.txt"
    a.write_bytes(b"test")
    for name in ("ONE.txt", "SHA256SUMS", "controller.key", "binding.local.json"):
        b = right / name
        b.write_bytes(b"synthetic")
        with pytest.raises(SystemExit):
            KIT(tmp_path, "0.1.0.dev8", "1786400000", [a, b])
        assert not list(tmp_path.glob("*.zip"))


def test_observer_guide_matches_the_operator_cli_and_codex_profile():
    import argparse
    import shlex
    import tomllib

    from labmoor.controller import commands

    guide = (TOOLS.parent / "docs" / "43-race-observation.md").read_text("utf-8")
    parser = argparse.ArgumentParser()
    commands.register(parser.add_subparsers(dest="action", required=True))
    variables = {
        "$ProjectId": "1" * 32,
        "$RaceId": "2" * 32,
        "$Digest": "3" * 64,
        "$IssueRequest": "4" * 32,
        "$GrantId": "5" * 32,
        "$RevokeRequest": "6" * 32,
    }
    calls = {}
    for line in re.findall(r"^(?:\$\w+ = )?Invoke-LabMoorObserver (.+)$", guide, re.M):
        tokens = [variables.get(v, v) for v in shlex.split(line)]
        args = parser.parse_args(["controller", "--home", "合成 & CPU", *tokens, "--json"])
        assert args.operation not in calls
        calls[args.operation] = args
    assert list(calls) == ["health", "projects", "races", "race", "grant", "grants", "revoke"]
    grant = calls["grant"]
    assert grant.role == "race" and grant.seconds == 900
    for name in ("metric", "threshold", "plan", "report", "revision", "approved_until"):
        assert getattr(grant, name) is None
    assert grant.project == calls["races"].project == variables["$ProjectId"]
    assert grant.race == calls["race"].race == variables["$RaceId"]
    assert grant.digest == variables["$Digest"] and grant.request == variables["$IssueRequest"]
    assert calls["revoke"].request == variables["$RevokeRequest"]
    assert calls["revoke"].grant == variables["$GrantId"]

    (snippet,) = re.findall(r"```toml\n(.*?)\n```", guide, re.S)
    profile = tomllib.loads(snippet)["mcp_servers"]["labmoor_controller"]
    assert profile["command"].endswith("/App/Scripts/python.exe")
    assert profile["args"][:4] == ["-I", "-B", "-m", "labmoor"]
    args = parser.parse_args(profile["args"][4:])
    assert args.operation == "mcp" and args.legacy and args.grant == "GRANT_ID"
    assert (
        args.root.as_posix()
        == profile["command"].removesuffix("/App/Scripts/python.exe") + "/Controller"
    )


def test_observer_guide_uses_only_the_three_advertised_tools_and_paginates_one_trial():
    import json

    from labmoor.agent import contracts, controller
    from labmoor.controller import training

    guide = (TOOLS.parent / "docs" / "43-race-observation.md").read_text("utf-8")
    calls = [json.loads(x) for x in re.findall(r"```json\n(.*?)\n```", guide, re.S)]
    tools = {item["name"]: item for item in controller.menu("race", schema=8011)}
    assert len(tools) == 3
    assert [call["name"] for call in calls] == [*tools, "labmoor_controller_race_curve"]
    for call in calls:
        assert set(call) == {"name", "arguments"}
        tool = tools[call["name"]]
        assert tool["annotations"]["readOnlyHint"]
        assert contracts.matches(tool["inputSchema"], call["arguments"])

    first, second = (call["arguments"] for call in calls[2:])
    assert first == dict(index=2, seed=11, rate=350, after=0, limit=2)
    assert second == dict(first, after=first["after"] + first["limit"])
    points = [m for m, _ in training.train(first["seed"], first["rate"], 3)]
    assert "、".join(f"{p['val_loss']:.6f}" for p in points) in guide


def test_racing_commands_and_results_in_the_operator_guide():
    import argparse
    import shlex

    from labmoor.controller import commands, race_rules, training

    guide = (TOOLS.parent / "docs" / "41-bounded-racing.md").read_text("utf-8")
    parser = argparse.ArgumentParser()
    commands.register(parser.add_subparsers(dest="action", required=True))
    variables = {
        "$ProjectId": "1" * 32,
        "$Digest": "2" * 64,
        "$StartRequest": "3" * 32,
        "$RaceId": "4" * 32,
        "$Revision": "17",
        "$After": "16",
        "$CloseRequest": "5" * 32,
    }
    calls = {}
    for line in re.findall(r"^(?:\$\w+ = )?Invoke-LabMoorRace (.+)$", guide, re.M):
        tokens = [variables.get(v, v) for v in shlex.split(line)]
        args = parser.parse_args(["controller", "--home", "合成 & CPU", *tokens, "--json"])
        calls[args.operation] = vars(args)
    assert {"health", "projects", "races", "race", "events"} <= calls.keys()
    assert calls["race"]["race"] == calls["race-close"]["race"] == variables["$RaceId"]
    assert calls["events"]["after"] == calls["race-close"]["revision"] - 1 == 16
    assert calls["events"]["milestones"] and calls["events"]["limit"] == 1
    assert calls["race-close"]["request"] == variables["$CloseRequest"]
    assert calls["race-start"] == dict(
        calls["race-preview"],
        operation="race-start",
        reviewed=variables["$Digest"],
        request=variables["$StartRequest"],
    )

    fields = "project seeds rates epochs metric target".split()
    spec = {k: calls["race-preview"][k] for k in fields}
    origin = dict(controller="a" * 32, source=training.source(), runtime="b" * 64)
    preview = race_rules.preview(spec, **origin)
    with_target = race_rules.preview(dict(spec, target=440), **origin)
    assert (preview["max_trials"], preview["max_work"]) == (14, 30)
    assert spec["metric"] == "val_loss" and spec["target"] is None
    assert spec["seeds"] == [11, 23] and spec["epochs"] == [1, 3, 5]
    rates = spec["rates"]
    for stage, selected, early in zip(
        preview["stages"], [[180, 350], [350], []], ["PROMOTE", "TARGET_MET", None], strict=True
    ):
        rows = []
        for seed in spec["seeds"]:
            for rate in rates:
                metrics, _ = list(training.train(seed, rate, stage["epochs"]))[-1]
                rows.append(
                    dict(
                        id=f"{len(rows) + 1:032x}",
                        seed=seed,
                        rate=rate,
                        epoch=metrics["epoch"],
                        state="SUCCEEDED",
                        value=metrics["val_loss"],
                    )
                )
        index = stage["index"]
        result = race_rules.decide(preview, index, rates, rows)
        assert result["selected"] == selected
        assert result["outcome"] == ("PROMOTE" if selected else "COMPLETE")
        if early:
            assert race_rules.decide(with_target, index, rates, rows)["outcome"] == early
        for group in result["groups"]:
            assert (
                f"| {index} | {group['rate'] / 1000:.3f} | {group['mean']:.6f} "
                f"| {group['stdev']:.6f} | {group['rank']} |"
            ) in guide
        rates = selected


def test_installed_walkthrough_inputs_and_missing_f1():
    from labmoor.controller import series_codec

    data = (TOOLS.parent / "examples" / "metrics.synthetic.csv").read_bytes()
    points = series_codec.parse(data, "csv")
    assert len(points) == 19
    assert len(series_codec.summarize(points)["groups"]) == 5
    assert series_codec.curve(points, 0, "val", "f1")["missing"] == 1
    assert series_codec.curve(points, 0, "val", "f1")["n"] == 5
    assert series_codec.curve(points, 1, "train", "loss")["samples"][0]["step"] == 0


def test_installed_trainer_history_guide_preserves_line_mapping():
    import json

    from labmoor.controller import trainer_history

    data = (TOOLS.parent / "examples" / "trainer.synthetic.json").read_bytes()
    preview, files = trainer_history.convert(data, [])
    assert preview["source"]["sha256"] == (
        "6e6d6f0bb3a4b9b49a95326f794ca6338330ffe90748e6ff8af0a8fd15a9c2f7"
    )
    assert preview["output"]["sha256"] == (
        "d9cd2b36f4940a58e07c33dce6702a195a562dd87094a8ad8555876d6f5f1398"
    )
    rows = files[trainer_history.OUTPUT].splitlines(keepends=True)
    proof = json.loads(files[trainer_history.INDEX])
    assert len(rows) == len(proof["lines"]) == 6
    assert proof["lines"][3]["record"] == 4
    assert proof["lines"][3]["sha256"] == hashlib.sha256(rows[3]).hexdigest()


def test_lightning_guide_matches_cli_preview_files_and_curve(tmp_path, capsys):
    import json
    import shlex

    from labmoor import cli
    from labmoor.controller import series_codec

    guide = (TOOLS.parent / "docs" / "44-file-preview.md").read_text("utf-8")
    source = TOOLS.parent / "examples" / "lightning.synthetic.csv"
    output = tmp_path / "converted-lightning"
    variables = {"$Source": str(source), "$Out": str(output)}
    (prefix,) = re.findall(
        r"^    \$Reply = & \$Python -I -B -m labmoor (.+) @args --json$", guide, re.M
    )
    commands = re.findall(r"^(?:\$\w+ = )?Convert-LabMoorCsv(.*)$", guide, re.M)
    assert prefix == "controller lightning-convert --file $Source"
    assert commands == [
        "",
        " --out $Out --accept $Digest",
        " --verify $Out --accept $Digest",
        " --map 5:val:loss --map 7:val:f1",
    ]
    review, save, verify, mapped = commands

    def invoke(arguments):
        args = [variables.get(token, token) for token in shlex.split(prefix + arguments)]
        assert cli.main([*args, "--json"]) == 0
        result = json.loads(capsys.readouterr().out)
        assert result.pop("ok")
        return result

    preview = invoke(review)["preview"]
    assert not output.exists()
    assert preview["source"]["size"] == 216 and preview["output"]["size"] == 408
    assert preview["source"]["sha256"] in guide and preview["output"]["sha256"] in guide
    assert preview["digest"] in guide
    assert preview["merged"] == 2 and preview["duplicates"] == 1
    assert [(g["split"], g["rows"]) for g in preview["groups"]] == [("train", 3), ("val", 3)]
    variables["$Digest"] = preview["digest"]
    assert invoke(save) == dict(preview=preview, written=True)
    assert invoke(verify) == dict(preview=preview, verified=True)

    data = (output / "measurements.jsonl").read_bytes()
    points = series_codec.parse(data, "jsonl")
    curve = series_codec.curve(points, 0, "val", "accuracy")
    assert curve["missing"] == 1
    assert [(p["line"], p["step"], p["value"]) for p in curve["samples"]] == [
        (2, 10, 0.76),
        (6, 30, 0.84),
    ]
    proof = json.loads((output / "provenance.json").read_bytes())
    line = proof["lines"][1]
    assert line["line"] == 2 and line["sha256"] == points[1]["sha256"]
    assert line["fields"] == {"accuracy": [4], "loss": [3, 4]}
    origins = {entry["line"]: entry for entry in proof["source_lines"]}
    assert 7 not in origins and origins[3]["offset"] == 90 and origins[3]["length"] == 18
    original = source.read_bytes()[90:108]
    assert hashlib.sha256(original).hexdigest() == origins[3]["sha256"]
    custom = invoke(mapped)["preview"]
    assert custom["digest"] != preview["digest"]
    assert custom["groups"] == [
        dict(segment=0, split="val", rows=3, counts=dict(epoch=2, loss=3, f1=3))
    ]


def test_lightning_example_browser_preflight_matches_offline_bytes():
    import base64

    from labmoor.controller import file_preview, lightning_csv

    source = (TOOLS.parent / "examples" / "lightning.synthetic.csv").read_bytes()
    preview, files = lightning_csv.convert(source, [])
    session = file_preview.Previews()
    chosen = dict(
        kind="lightning",
        size=len(source),
        sha256=hashlib.sha256(source).hexdigest(),
        restart_at=[],
        mappings=None,
        omit_zero_lr=False,
    )
    item = session.handle("file-preview-start", chosen)
    assert item["seconds"] == 180 and item["chunk"] > len(source)
    body = dict(id=item["id"], offset=0, data=base64.b64encode(source).decode())
    assert session.handle("file-preview-append", body) == dict(
        received=len(source), preview=preview
    )
    for part in ("output", "provenance"):
        request = dict(id=item["id"], offset=0, part=part, digest=preview["digest"])
        block = session.handle("file-preview-read", request)
        assert block["next"] is None
        assert base64.b64decode(block["data"], validate=True) == files[preview[part]["file"]]
    assert session.handle("file-preview-drop", {"id": item["id"]}) == dict(closed=True)


def test_walkthrough_step_alignment_and_file_receipts(tmp_path):
    from test_controller_alignment_view import add, export, query, reviewed, see

    from labmoor.controller import store

    guide = (TOOLS.parent / "docs" / "32-local-measurements.md").read_text("utf-8")
    with store.authority(store.initialize(tmp_path / "按步比较")) as active:
        ids = []
        for name, size in [
            ("metrics.synthetic.csv", 808),
            ("metrics.candidate.synthetic.csv", 626),
        ]:
            raw = (TOOLS.parent / "examples" / name).read_bytes()
            assert len(raw) == size and hashlib.sha256(raw).hexdigest() in guide
            ids.append(add(active, raw))
        args = reviewed(active, query(*ids))
        page = see(active, args)
        info = page["comparison"]
        assert [info[k] for k in ("total", "n", "baseline_only", "candidate_only", "neither")] == [
            7,
            3,
            2,
            1,
            1,
        ]
        assert info["low"]["step"] == 20 and info["high"]["step"] == info["last"]["step"] == 60
        assert [round(row["delta"], 2) for row in page["items"] if row["delta"] is not None] == [
            0.03,
            -0.03,
            0.06,
        ]
        assert page["items"][3]["candidate"] is None
        located = see(active, args, from_step=45)["items"][0]
        assert located["step"] == 50 and located["candidate"]["line"] == 11
        assert located["candidate"]["value"] is None
        result = export(active, dict(args, evidence=info["evidence"]))
        assert result["json"]["sha256"] == info["evidence"]
        assert (
            len((active.root.home / result["directory"] / "aligned.csv").read_bytes().splitlines())
            == 8
        )
