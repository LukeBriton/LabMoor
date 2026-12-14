import json
from pathlib import Path

import pytest

from labmoor.cli import main
from labmoor.manifest import ManifestError, load_manifest

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "experiment.toml"


def test_example() -> None:
    assert load_manifest(EXAMPLE)["resources"]["gpu_count"] == 0


@pytest.mark.parametrize(
    "before,after",
    [
        ("schema_version = 1", "schema_version = 2"),
        ("schema_version = 1", "schema_version = true"),
        ("gpu_count = 0", "gpu_count = -1"),
        ("gpu_count = 0", "gpu_count = true"),
        ("min_free_vram_mib = 0", "min_free_vram_mib = 1"),
        ('project = "demo"', 'project = "../escape"'),
        ('command = ["python", "-u", "smoke.py"]', "command = []"),
        ('command = ["python", "-u", "smoke.py"]', 'command = [" "]'),
        ('command = ["python", "-u", "smoke.py"]', 'command = "python"'),
        ("gpu_count = 0", "gpu_count = 0\nunknown = 1"),
    ],
)
def test_invalid_manifest(tmp_path: Path, before: str, after: str) -> None:
    path = tmp_path / "invalid.toml"
    path.write_text(EXAMPLE.read_text(encoding="utf-8").replace(before, after), encoding="utf-8")
    with pytest.raises(ManifestError):
        load_manifest(path)


def test_cli_json(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["validate", str(EXAMPLE), "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "ok": True,
        "schema_version": 1,
        "execution": "not_submitted",
    }


def test_cli_missing_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["validate", str(tmp_path / "missing.toml"), "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "INVALID_MANIFEST"


def test_validation_has_no_filesystem_side_effect(tmp_path: Path) -> None:
    path = tmp_path / "experiment.toml"
    original = EXAMPLE.read_bytes()
    path.write_bytes(original)
    assert main(["validate", str(path)]) == 0
    assert list(tmp_path.iterdir()) == [path]
    assert path.read_bytes() == original


def test_invalid_utf8(tmp_path: Path) -> None:
    path = tmp_path / "invalid.toml"
    path.write_bytes(b"\xff")
    with pytest.raises(ManifestError):
        load_manifest(path)
