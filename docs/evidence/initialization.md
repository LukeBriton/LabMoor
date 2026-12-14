# Initialization verification

Date: 2026-12-15 (user local date). Environment: local Linux container, CPython 3.13.5, pytest 9.0.2. This is seed verification only, not P00 acceptance.

| Command | Actual result |
|---|---|
| `PYTHONPATH=src python -m labmoor --version` | exit 0; 0.1.0.dev0 |
| `PYTHONPATH=src python -m labmoor validate examples/experiment.toml --json` | exit 0; ok true, execution not_submitted |
| `python -m pytest -q` | 15 passed |
| `python -m compileall -q src tests examples` | exit 0 |
| `python examples/smoke.py` | exit 0; result 45 (local only) |
| Parse pyproject and example TOML files with tomllib | passed |

Not run: editable installation/build in a clean venv, Ruff and mypy (not installed in this environment), hosted CI, Windows native checks, SSH, remote runner, GPU, network fault injection, broker, dashboard, MCP. Development dependency ranges are provisional, not a lockfile. No server credentials requested or transferred. No Git repository initialized or committed, no public publication. All five ADRs and P00–P09 remain pending maintainer review. No LICENSE granted. Name availability is not confirmed; preliminary public search found no clear same-name research orchestration project, but PyPI project page could not be verified.
