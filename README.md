# LabMoor / 实验锚

**Develop locally. Run remotely. Stay in control.**

Local-first, SSH-native experiment orchestration for researchers using shared GPU servers.
面向共享 GPU 服务器的本地优先、低权限、断线容错科研实验编排工具。

> **P01 · Host onboarding and inspection / 主机接入与巡检**
>
> P00 and P01 Core are accepted. P01 supports local registration, selective OpenSSH import, authorized read-only inspection and offline observations. One real inspection validated two GPUs. Another host has a confirmed NVML failure. The maintainer accepted one elevated Windows 10 x64 EasyTier 2.6.4 system-only session. The [managed CLI](docs/15-managed-connectivity.md) is in progress. Its repeated sessions and managed GPU checks have synthetic evidence only.
>
> P00 和 P01 Core 已验收。已支持私有主机登记、SSH 配置选择性导入、显式授权的只读刷新及离线缓存。[一次实测](docs/evidence/P01/gpu-gate.md)取得两张卡的有效观测，另一台有已确认的 NVML 故障。维护者限范围接受[一次受管系统巡检与清理](docs/evidence/P01/trusted-overlay.md)。受管 CLI 集成进行中，连续会话和受管 GPU 仍待实测。查看[使用说明](docs/14-host-inspection.md)和[台账](docs/status.md)。

## Goals / 目标

- Local IDE, Git, Codex and LLM credentials; remote nodes receive only selected code and job instructions.
- Durable runs independent of SSH/IDE lifecycle; reconcile after reconnect rather than assume failure.
- Reproducible code snapshots, environment fingerprints, selective artifact synchronization.
- Best-effort multi-host GPU scheduling without root; optional dashboard, MCP and notification adapters.

## Try locally / 无需安装的本地检查

From the repository root in PowerShell, with Python 3.11 or later. 以下命令使用当前解释器，不安装依赖。

```powershell
$env:PYTHONPATH = 'src'
python -B -m labmoor validate examples/experiment.toml --json
python -B -m unittest discover -s tests -p test_cli.py -v
```

Exit 0 returns `execution=not_submitted`. With `--json`, exit 2 reports `INVALID_ARGUMENTS` for usage errors or `INVALID_MANIFEST` for file or schema errors. Help and version output remain text.

`examples/experiment.toml` 使用临时 v1 格式。`experiment.target.toml.example` 是设计草案，当前校验器会拒绝它。校验不会启动程序、探测主机或检查入口是否存在。

### Offline onboarding preview / 离线预览

```powershell
python -m labmoor hosts import-ssh --file examples/ssh.synthetic.conf --alias demo-gpu --id demo --json
python -m labmoor hosts list --json
python -m labmoor gpu list --json
```

The preview saves nothing. An empty GPU inventory returns exit 4. Only `doctor --refresh` can contact an approved target. Use `--home` before the subcommand for a private directory outside the project. An existing VPN needs no special protocol.

不确认则不保存，未授权不能连接。默认使用个人目录下的 `.labmoor`。现有 EasyTier 等组网可作为外部网络，LabMoor 不接管外部进程。可选的[受管连接适配器](docs/15-managed-connectivity.md)支持离线计划，真实网络仍需单独批准。

### Managed inspection / 受管巡检

The default route stays native or operator-managed. On a registered external-overlay host, `network register` previews an existing private TOML and runtime. Saving that preview grants no network access. Use `network provider --host HOST` for local status. Only after independent operational permission, use `network approve --host HOST` and then `doctor --host HOST --refresh --via managed`. Confirm in a local terminal. An already elevated controller requires an additional risk confirmation each time. Use `network revoke --host HOST` to close a pending approval. There is no automatic fallback or unattended start.

[登记、审批及恢复](docs/15-managed-connectivity.md)使用已有私有清单和运行目录。普通批量刷新不会启动受管网络。以下命令只查本地状态及独立受管缓存。系统巡检不含 GPU，额外范围须另批。真实操作仍在[下一门槛](docs/evidence/P01/integration.md)等待批准。

```powershell
labmoor --home $store network provider --host lab2 --json
labmoor --home $store doctor --host lab2 --via managed --cached --json
```

## Development setup / 开发环境（需另行批准安装）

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
5. [Workflows](docs/08-user-workflows.md), [environments](docs/09-environment-management.md), [files](docs/10-file-lifecycle.md), [plans](docs/11-execution-planning.md), [deployment](docs/12-deployment-modes.md), [experiments](docs/13-experiment-management.md).
6. [Decision log](docs/adr/README.md) and [current status](docs/status.md).
7. [P00 acceptance](docs/evidence/P00/acceptance.md) and [optional connectivity research](docs/evidence/P01/easytier.md).

## License / 许可

Not yet selected or granted. Keep this repository private pending maintainer approval of ADR-0004 and review of dependency licenses. No public release or package publishing is authorized by this scaffold.
