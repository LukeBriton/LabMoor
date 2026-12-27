# LabMoor / 实验锚

**Develop locally. Run remotely. Stay in control.**

Local-first, SSH-native experiment orchestration for researchers using shared GPU servers.
面向共享 GPU 服务器的本地优先、低权限、断线容错科研实验编排工具。

## Returning to the workbench · 返回工作台

Starting with dev20 both workbenches offer **记住此浏览器** on private devices. Return in the same
browser profile while the original service is running. Individual sessions last up to
eight hours. Explicit re-pairing and service restarts revoke the remembered browser.
With dev29, [relaunching the research workbench](docs/49-workbench-return.md) in its default mode
can open the original running session. Keep the foreground terminal open and use the same profile.
From dev31 you can [start a background research workbench](docs/51-workbench-service.md)
with `labmoor --home ROOT workbench start`. Use `status` to check it and `stop` to end it.
From dev32, use [Manage-LabMoor](docs/52-research-manager.md) in the research installation for these actions.

一次性配对页限 3 分钟，默认会话最长 8 小时。在个人电脑上点侧栏下方的「记住此浏览器」，
关闭所有浏览器窗口后仍可通过原网址返回，短会话按需更新。查看[桌面启动与撤销](docs/27-local-controller.md#关闭浏览器后直接返回)
或[研究工作台终端快捷键](docs/23-research-workbench.md#打开工作台)。dev29 研究工作台使用默认方式启动时，
保留原终端即可[再次双击原启动器](docs/49-workbench-return.md)返回。共享设备请保持默认。
dev32 可在研究安装目录双击 `Manage-LabMoor.cmd`，选择[启动后台或返回工作台](docs/52-research-manager.md)。
dev31 可[单独启动研究后台](docs/51-workbench-service.md)，原终端关闭后仍能回访。

## Local CPU candidate · 本机后台候选

On a separately installed research workbench, [check a downloaded copy](docs/42-transfer-review.md)
against its ledger and review the analysis cursor before asking for another transfer.
Selecting a suggested batch does not start a connection.
[Convert verified history](docs/50-report-series.md) into numeric JSONL with a separate row index.
Check both files against the original report before approving a numeric import in the CPU app.
[Review local limits](docs/54-resource-directories.md) for memory, GPU sharing, directory registration,
local scheduling, search budgets and delegation. The default job memory ceiling is 64 GiB.
Requests over 8 GiB require research-3.5.
Each experiment can reference up to eight of them.
[Check argument positions](docs/53-training-arguments.md) against the frozen Python entry point.
[Prepare an experiment matrix](docs/45-research-matrix.md) from a frozen draft. Review one
parameter across seeds or folds. Each resulting draft needs its own placement and approval.

The [dev34 guide](docs/27-local-controller.md) covers a separately installed, persistent
CPU controller. Launch the paired workbench, review a synthetic experiment grid and
inspect its metrics after reconnecting. On your own computer, opt in to remember your browser.
Use `controller --home ROOT revisit` for the same running service. The CLI and [scoped MCP clients](docs/28-controller-mcp.md)
use the same queue. Agents can [request review](docs/34-plan-review.md) of their own drafts.
Operators can decline drafts or withdraw unconsumed approvals before jobs enter the queue.
Operators can save [versioned parameter templates](docs/35-grid-templates.md) and start
a fresh draft from any version. Each draft needs separate approval.
[Screen a frozen grid on common seeds](docs/36-report-screening.md) and review a replication
draft with fresh seeds. [Convert Trainer history](docs/37-trainer-history.md) offline and
trace imported measurements back to their original records.
[Track a single grid](docs/38-plan-watch.md) against a target and optionally share
one metric with a short-lived, read-only observer.
[Search learning rates](docs/41-bounded-racing.md) with a fixed trial and training budget.
Only the operator can approve progression. Share [one search](docs/43-race-observation.md) for read-only review of its rounds and selected metric.
Moving from schema 8010 or earlier to 8011 needs
a stopped backup and a fresh, paused root.
Operators can hold or reprioritize individual queued jobs. Each
claimed job runs in a separate Python process. Give an agent project read access with
permission to enqueue a single reviewed plan. To share only a frozen report, issue
a separate `report` grant for its statistics, learning curves and paired seed differences.
A reviewed checkpoint can start an independent run. Keep an
[immutable report](docs/31-controller-reports.md) or [restore stopped history](docs/30-controller-backup.md)
into a fresh, paused controller. Training is limited to the built-in classifier and has no remote dispatch.
Operators can also [import local CSV or JSONL metrics](docs/32-local-measurements.md),
resume interrupted transfers and [compare two curves at matching steps](docs/33-measurement-comparison.md).
[Preview or convert logs](docs/44-file-preview.md) from Lightning and Trainer before import.
[Review TensorBoard scalar tags](docs/46-tensorboard-scalars.md) offline and trace a converted value to its original event frame.
[Compare groups at one step](docs/40-measurement-cohorts.md) across matched seeds or folds.
[Select checkpoints on validation data](docs/47-validation-selection.md) and compare matching test readings without ranking models by test performance.
Review missing observations and replay the exported evidence against the original files.
Each value links back to its original row. Imported files stay private
to the operator and are included in local backups.
Use `App\Manage-LabMoor.cmd` on Windows with Tk to inspect the installation, stop the
service, check an archive and rehearse a restore before creating a new controller.
Keep the original installation and controller for ongoing research. On an authorized research
root, [review held attempts offline](docs/39-research-recovery.md) before taking any recovery action.

在独立目录按[启动指南](docs/27-local-controller.md)试用 dev34。用[分轮搜索](docs/41-bounded-racing.md)
预先核对总预算，再让控制器逐轮选出候选。可授权助手[只观察这一次搜索](docs/43-race-observation.md)的判据和曲线。
从 8010 或更早版本升级至 8011 需要停机备份和全新恢复目录。
在受信的个人电脑上选「记住此浏览器」，关窗后可用启动器或 `controller --home ROOT revisit` 返回运行中的服务。
工作台、CLI 和 MCP 共用持久任务与审批。受托方可[送审自己的草稿](docs/34-plan-review.md)，操作员可筛选待审计划、
拒绝草稿或撤回尚未消费的批准。还可以[保存参数模板](docs/35-grid-templates.md)，
从任一历史版本创建独立草稿，在批准前核对变更。支持逐项暂缓和调整优先级，已领取任务由独立 Python 进程计算。
可从封存网格中[按共同种子筛选学习率](docs/36-report-screening.md)并用新种子起草复验。
从已入队计划[核对目标与各档进度](docs/38-plan-watch.md)，按需只共享一个指标的曲线和结果。
研究节点默认可[登记 64 个数据集与模型目录](docs/54-resource-directories.md)，每次实验可引用 8 项。
可在管理窗口[调整上限](docs/54-resource-directories.md#调整资源上限)，包括主存、显卡共享、目录和受托试验。
已有研究台账可从冻结草稿[核对训练参数](docs/53-training-arguments.md)，
再[按种子或折号生成参数矩阵](docs/45-research-matrix.md)，逐项评估与批准。
还可以[单独核对原始副本、分析进度和下一批](docs/42-transfer-review.md)。
在原研究工作台[离线核对预留](docs/39-research-recovery.md)，追溯提交失联、取消请求和终态回执。
已有训练日志可[离线转换 Trainer 历史](docs/37-trainer-history.md)，导入后按行找回原始记录。
导入前可[预检文件或转换 Lightning 和 Trainer 日志](docs/44-file-preview.md)，下载每个指标的来源索引。
也可[离线核对 TensorBoard 标量](docs/46-tensorboard-scalars.md)，自行选择标签，从曲线追溯到原件中的事件帧。
可按[共同种子或折号比较多组结果](docs/40-measurement-cohorts.md)，核对缺项、差值和每行来源，下载证据后独立复算。
也可为每次训练[按验证集选步](docs/47-validation-selection.md)，仅对照同一步的测试值。
可以委托 Agent 读取项目并仅提交一份已批准的计划。若只想分享一份封存报告，
可单独授权查看该报告的统计、曲线和配对差值。在历史报告内选择两种学习率，
核对同一种子下的差值及缺失原因。可复核[多种子分类实验](docs/29-local-experiment.md)的逐轮曲线、
检查点和对比数据。支持另行审阅续算、保存[历史报告](docs/31-controller-reports.md)以及
[停机备份和异地恢复](docs/30-controller-backup.md)。新根只运行本机合成任务。
操作员可[分段导入 CSV 或 JSONL 指标](docs/32-local-measurements.md)，
[按相同步号比较两条曲线](docs/33-measurement-comparison.md)，回查原行并导出完整差值表。原始字节进入私有备份，受托方无权访问。
Windows 可用 `App\Manage-LabMoor.cmd` 核对构建、停机备份、校验和预演恢复。
原 SSH 研究工作流继续使用原安装和原根。

## Research Pilot · 本机研究工作台

The [coexistence guide](docs/26-version-coexistence.md) separates the operational
0.1.0.dev1 installation from the dev2–dev6 candidates. Use `research capabilities --json`
on the new package to inspect supported versions and limits without opening a ledger.
Use a separate empty controller for development. Keep the original launcher for active work.

现有实验请继续使用原安装及原控制根。开发和试用使用全新的隔离目录。
[版本兼容表和切换步骤](docs/26-version-coexistence.md)区分软件能力、实际授权和现场证据。

The dev6 candidate adds [live training history](docs/23-research-workbench.md#训练追踪)
and [reviewed node readmission](docs/23-research-workbench.md#重启后的节点复核).
One Python process can use two GPUs on a single research-3.4 node. The
[example](examples/research/dual_train.py) checks how the batch is split across devices.
The controller does not convert a single-GPU program into parallel training.

dev6 候选版可在「实验详情 → 训练追踪」查看作者说明、数据集、训练用时、进度、
训练和评测曲线。用 `research progress --run RUN_ID --json` 离线读取已同步的记录。
[同机双卡](docs/23-research-workbench.md#同机双卡训练)需 research-3.4 及能分配两张卡的单进程脚本。
[重启后的节点复核](docs/23-research-workbench.md#重启后的节点复核)保留原部署和历史，
仅在独立核对并批准后才能建立新关联。

The `storage-budget-v1` controller defaults to **100 GiB per node** across projects.
On the original controller, `research storage-budget --host worker --json` shows the
effective limit and charges offline. Replace `worker` with the registered node name.
Checkpoints can raise the charge above the original request. GPU memory has its own
admission checks. Verify available disk space and site quotas separately.

支持 `storage-budget-v1` 的控制端默认采用**每节点 100 GiB** 的本机存储预算，
可[按节点调整](docs/23-research-workbench.md#节点存储预算)。在原控制端用
`research storage-budget --host worker --json` 离线查看上限和明细，将 `worker`
换成登记名。已确认未发送的作业计零，失联作业保留原申请。检查点可能让实际计费高于
原声明。显存单独检查，磁盘可用空间和站点配额仍须另行核实。

With dev5 and research-3.3, ordinary jobs default to no runtime deadline (`seconds = 0`).
GPU placement checks free memory and accepts utilization up to 80%. Jobs confirmed running
on the same controller and deployment can share a card at up to 100%. Set `min_free_mib`
to the expected peak plus headroom. These cooperative budgets cannot prevent all OOMs.

dev5 配合 [research-3.3](docs/23-research-workbench.md#多核与多项单卡实验) 时，普通任务
默认不限时。每项仍最多用一张卡，同一控制器可以按显存预算把多个任务放在同一张卡上。
没有可共用预留时，启动利用率上限为 80%，同卡共用时可达 100%。运行中不按利用率停机。
dev4 已取消每节点与控制端 GPU 作业数上限，超过 2 个逻辑核需用 3.2 或更新版本。
既有安装与运行中的任务不会随仓库更新而改变。

In dev3, open a current or historical project registration to see its Runs and files.
Use `research files --project NAME --filter pending --json` for an offline inventory.
Node reservations still account for every project on the same controller.

dev3 的「项目与源码」按登记区分同名来源，可直接打开实验记录、同步中心和结果。
[文件清单](docs/23-research-workbench.md#结果和同步中心)支持按历史登记查询。
节点预留按控制器汇总，不随项目筛选改变。

Use the [workbench guide](docs/23-research-workbench.md) to install an offline wheel,
register selected project files, bind an existing Python or Conda environment and compare
candidate hosts. The pilot runs one reviewed Python process on CPU or one physical GPU.
The local CLI and browser share a ledger. Reopen the **same controller** to recover the
original Attempt, retrieve verified results and inspect remote checkpoint metadata.
The [offline installer](tools/install-local.py) creates an isolated app directory. Start
`Open-LabMoor.cmd` on Windows or `Open-LabMoor` on Linux from that directory.
Export a [private report](docs/23-research-workbench.md#保存本机实验报告) with JSON
provenance, CSV measurements and optional local TensorBoard scalars from verified results.
[Reopen a saved report](docs/48-research-report-library.md) on the original controller
to check its evidence and trace a chart point to the exact CSV row.

按[操作手册](docs/23-research-workbench.md)安装后，在 Windows 双击安装目录下的
`Open-LabMoor.cmd`。已激活安装环境时也可在 PowerShell 指向**原控制端**启动工作台。
只有创建空白控制器才使用安装器的 `--initialize` 或单独执行一次 `research init`。

```powershell
$Store = Join-Path $HOME '.labmoor-research'
python -I -B -m labmoor --home $Store workbench
```

工作台在本机浏览器打开。选择「节点与环境」查看最近 GPU 和环境观测，在「项目」
确认配置或选择模板。在「实验记录」核对原 Run、启动证据、日志、曲线和结果。
工作台启动和读取台账不会发起 SSH。真实刷新、部署、启动、同步与取消各自需要批准。
已结束的实验可生成本机报告，使用原始步数导出 [TensorBoard 曲线](docs/23-research-workbench.md#在本机查看-tensorboard-曲线)。
在「已保存报告」中[复核旧报告](docs/48-research-report-library.md#复核旧报告)，可从曲线回查当时的 CSV 原行。
需要做多种子比较时，可将[历史行转换为数值和来源索引](docs/50-report-series.md)。在原研究根复核后，
只把获准导入的数值文件交给独立的 CPU 应用预检。
单独的 v3 候选保留既有 v1/v2 的入口与身份。当前范围和未验证项见
[项目台账](docs/status.md)及 [ADR-0020](docs/adr/0020-research-pilot.md)。

The [latest qualification](docs/evidence/P06/sprint-20261219.md) distinguishes local,
hosted and field tests. The original SSH path recovered on three hosts. Two retained
deployments passed hands-on checks. One remains blocked on identity drift. Inspect
[original trust and deployment evidence](docs/23-research-workbench.md#ssh-身份待核实)
before approving another operation.

在「环境与资源」整理数据集、模型、环境版本和身份基线，追溯原实验。用「实验队列」
安排草稿、复核放置条件。用「同步中心」跟进分段文件和核验进度。[实机证据](docs/evidence/P05/study-field.md)
含两台现有解释器检查、目录关联和四次受托 CPU 对照。原实验和恢复通道均保留。

The optional [local Agent](docs/24-local-agent.md) supports summaries and scoped
live access. A separate [reviewed CPU study](docs/25-reviewed-studies.md) can delegate
single-use variants, supervision, numeric analysis and offline chart creation.
按需选择静态摘要、限时共享或受托 CPU 对照。先核对[披露与撤销边界](docs/24-local-agent.md)。
模型凭据留在本机。只有操作员独立批准的精确试验才可通过受托接口真正启动。

### Earlier workflows / 历史工作流

> **P01 · Host onboarding and inspection / 主机接入与巡检**
>
> P01 is closed for the qualified scope. P00 and P01 Core remain accepted. The maintainer [qualified the managed CLI](docs/evidence/P01/integration-acceptance.md) on an already elevated Windows 10 x64 controller with EasyTier 2.6.4 and one approved No-TUN profile. Two independently approved inspections verified system data, two GPUs, cleanup and offline retrieval.
>
> P01 已按当前验证范围关闭。P00、[P01 Core](docs/evidence/P01/acceptance.md) 和[内部 Gate B](docs/evidence/P01/trusted-overlay.md) 的验收保持不变。[受管 CLI](docs/15-managed-connectivity.md) 在已提升的 Windows 10 x64 控制端及指定 EasyTier 2.6.4 网络上，完成交互撤销、两次独立巡检、清理和离线复读。保留 [p9 NVML 故障](docs/evidence/P01/nvidia-incident.md)。查看[使用说明](docs/14-host-inspection.md)和[台账](docs/status.md)。

## P02 · Existing programs / 已有程序

P02 is [accepted and closed for the qualified scope](docs/evidence/P02/acceptance.md). One Windows controller and p10 verified a CPU program across SSH disconnects, recovery after a locally dropped acknowledgment, direct-child cancellation and bounded output retrieval. The approved cleanup removed the remote test files and Runner. The local ledger retains the three Runs. See the [single-host guide](docs/16-existing-run.md) for offline previews and per-operation approvals.

P02 已按 [p10 实测范围](docs/evidence/P02/acceptance.md)验收并关闭。原 Windows 控制端通过已有覆盖网，在协作共享 UID 和节点本地存储条件下验证了 CPU 单进程执行。远端试验材料已清理，原台账保留。后续部署与执行须另批。离线 `plan` 需要已登记主机和可信本地引用。[合成声明](examples/existing-run.toml)中的路径与身份均须替换。项目树未冻结。

## P03 · Small Git projects / 小型 Git 项目

The [snapshot workflow](docs/17-snapshot-run.md) previews selected working-tree bytes, including dirty files. The separate p03.1 Runner runs a private copy with system Python. Two CPU runs on p10 verified separate working copies, log recovery across a Windows controller shutdown and retrieval of approved artifacts. The maintainer [accepted and closed P03 in scope](docs/evidence/P03/acceptance.md) and [froze protocol v2 for p03.1](docs/evidence/P03/protocol-v2.md). Any new deployment or remote operation needs separate approval.

[单节点操作手册](docs/17-snapshot-run.md)和[合成声明](examples/snapshot.toml)说明如何从已有 Git 项目生成离线计划。用 `plan --snapshot` 预览，`runs list` 找回 Run，`summary` 离线核对结果。p10 两次 CPU 作业已验证独立工作副本、控制端关机后的日志续取和白名单产物回收。[P03 已限定验收并关闭，协议 v2 限定冻结](docs/evidence/P03/acceptance.md)。后续部署及远端操作均须另批。

## P04 · Local environment checks / 本地环境核查

Use `labmoor env target --json` to identify the local Python, ABI and platform. The [environment guide](docs/18-environments.md) covers read-only association, approved offline venv builds from pinned single-module wheels, CPU import checks and dataset or model readiness. These P04 Core checks do not launch experiments. Remote existing-prefix evidence belongs to the separate Research Pilot.

用 `labmoor env target --json` 查看本机目标，按[环境与资源手册](docs/18-environments.md)准备私有声明。外部环境只读关联，受管 venv 只接受[限定 wheel](examples/environment.toml)，构建和 CPU 验证分次批准。就绪报告不启动实验。既有前缀和 CUDA 现场证据单列于 Research Pilot，不能推断环境跨节点复建资格。

## P05-A · Offline queue / 本地队列

The maintainer [accepted P04 Core in scope](docs/evidence/P04/acceptance.md). The strict [P04 Field trial](docs/evidence/P04/batch-v.md) stopped at a writable ancestor. Use `labmoor queue plan` with existing private inspection caches or explicit synthetic observations. Review ranked hosts, freeze a local Run, recheck capacity and track cooperative reservations. Queue commands stay offline.

[多节点规划和队列手册](docs/19-local-queue.md)提供可运行的本地示例。`queue explain` 给出每台主机的等待或拒绝原因。`queue enqueue` 经交互批准后冻结输入。合成判断不代表真实 GPU 可用，任何队列命令均不会提交远端任务。

P05-B Local [passed controlled fixture qualification](docs/evidence/P05/batch-iii.md). Its [fixture interface](docs/20-queue-execution.md) has no SSH transport. The maintainer [accepted the production CPU adapter for one trusted controller and one host](docs/evidence/P05/acceptance-c.md).

[生产 CPU 接口](docs/21-queue-cpu.md)已在协作共享账户、单控制端与单节点范围通过。合成队项不能转为生产许可，真实操作须另批。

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

The onboarding preview saves nothing. An empty GPU inventory returns exit 4. In P01 only `doctor --refresh` can contact an approved target. Use `--home` before the subcommand for a private directory outside the project. An existing VPN needs no special protocol.

不确认则不保存，未授权不能连接。默认使用个人目录下的 `.labmoor`。现有 EasyTier 等组网可作为外部网络，LabMoor 不接管外部进程。可选的[受管连接适配器](docs/15-managed-connectivity.md)支持离线计划，真实网络仍需单独批准。

### Managed inspection / 受管巡检

The default route stays native or operator-managed. On a registered external-overlay host, `network register` previews an existing private TOML and runtime. Saving that preview grants no network access. Use `network provider --host HOST` for local status. Only after independent operational permission, use `network approve --host HOST` and then `doctor --host HOST --refresh --via managed`. Confirm in a local terminal. An already elevated controller requires an additional risk confirmation each time. Use `network revoke --host HOST` to close a pending approval. There is no automatic fallback or unattended start.

[登记、审批及恢复](docs/15-managed-connectivity.md)使用已有私有清单和运行目录。普通批量刷新不会启动受管网络。以下命令只查本地状态及独立受管缓存。每次真实操作仍须单独批准，系统巡检默认不含 GPU。

```powershell
labmoor --home $store network provider --host lab2 --json
labmoor --home $store doctor --host lab2 --via managed --cached --json
labmoor --home $store gpu list --host lab2 --via managed --json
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
