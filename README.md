# LabMoor / 实验锚

**Develop locally. Run remotely. Stay in control.**

Local-first, SSH-native experiment orchestration for researchers using shared GPU servers.
面向共享 GPU 服务器的本地优先、低权限、断线容错科研实验编排工具。

> Status: initialization only (P00 pending maintainer acceptance). The scaffold validates a small local configuration example; it does not connect to hosts, schedule jobs, run experiments, or offer a dashboard. All remote behavior described in docs is proposed, not implemented.

## Goals / 目标

- Local IDE, Git, Codex and LLM credentials; remote nodes receive only selected code and job instructions.
- Durable runs independent of SSH/IDE lifecycle; reconcile after reconnect rather than assume failure.
- Reproducible code snapshots, environment fingerprints, selective artifact synchronization.
- Best-effort multi-host GPU scheduling without root; optional dashboard, MCP and notification adapters.

## Bootstrap / 本地初始化

Python 3.11+; Windows PowerShell example (Linux: use `python3 -m venv .venv` and `.venv/bin/python` instead).

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m labmoor --version
.venv\Scripts\python -m labmoor validate examples/experiment.toml
.venv\Scripts\python -m pytest
.venv\Scripts\python -m ruff check .
.venv\Scripts\python -m ruff format --check .
.venv\Scripts\python -m mypy src
```

`validate` only validates the provisional local manifest; it does not submit a job.
Installation requires access to configured package indexes or pre-cached dependencies.

## Start here / 开发入口

1. [AGENTS.md](AGENTS.md) — mandatory agent guardrails.
2. [Project brief](docs/00-project-brief.md) and [requirements](docs/01-requirements.md).
3. [Architecture](docs/02-architecture.md), [protocol](docs/03-protocol.md), [security](docs/04-security.md).
4. [Roadmap](docs/05-roadmap.md), [qualification](docs/06-qualification.md), [upstream research](docs/07-upstream-research.md).
5. [Decision log](docs/adr/README.md) and [current status](docs/status.md).
6. [First Codex prompt](docs/handoff/first-codex-prompt.md).

## License / 许可

Not yet selected or granted. Keep this repository private pending maintainer approval of ADR-0004 and review of dependency licenses. No public release or package publishing is authorized by this scaffold.
