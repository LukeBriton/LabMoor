"""Local CLI checks that also run without development dependencies."""

import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from labmoor.cli import main

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class ValidationTest(unittest.TestCase):
    def invoke(self, *args: str) -> tuple[int, str, str]:
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = main(args)
            except SystemExit as exc:
                if not isinstance(exc.code, int):
                    raise
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def test_usage_errors_are_json_without_argument_values(self) -> None:
        for args in (
            ("validate", "--json"),
            ("validate", "--json", "private-path", "--private-option"),
            ("private-command", "--json"),
        ):
            with self.subTest(args=args):
                code, out, err = self.invoke(*args)
                self.assertEqual((code, err), (2, ""))
                result = json.loads(out)
                self.assertFalse(result["ok"])
                self.assertEqual(result["error"]["code"], "INVALID_ARGUMENTS")
                self.assertNotIn("private", out)

    def test_text_usage_and_help(self) -> None:
        code, out, err = self.invoke("validate")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("labmoor", err)
        self.assertEqual(self.invoke("validate", "--help")[0], 0)
        code, out, err = self.invoke("validate", "--", "--json")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("Invalid manifest", err)

    def test_preview_is_not_a_v1_manifest(self) -> None:
        preview = EXAMPLES / "experiment.target.toml.example"
        # A missing file also returns INVALID_MANIFEST.
        self.assertTrue(preview.is_file())
        code, out, err = self.invoke("validate", str(preview), "--json")
        self.assertEqual((code, err), (2, ""))
        self.assertEqual(json.loads(out)["error"]["code"], "INVALID_MANIFEST")

    def test_unicode_path_and_argument(self) -> None:
        with TemporaryDirectory() as root:
            path = Path(root) / "实验 1.toml"
            template = (EXAMPLES / "experiment.toml").read_text(encoding="utf-8")
            data = template.replace("smoke.py", "模型 1.py").encode("utf-8")
            path.write_bytes(data)
            code, out, err = self.invoke("validate", "--json", str(path))
            self.assertEqual((code, err), (0, ""))
            self.assertEqual(json.loads(out)["execution"], "not_submitted")
            self.assertEqual(path.read_bytes(), data)
            self.assertEqual(list(Path(root).iterdir()), [path])
