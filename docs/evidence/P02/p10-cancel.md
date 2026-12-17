# P02-Q9 · p10 直接子进程取消

2026-12-17 UTC。**Gate F 通过。** 原控制端仅提交一个新 Attempt，独立核验运行身份后请求取消一次。取消答复仍为 RUNNING，标记已建立。后续独立校对取得监督者发送 SIGTERM 的持久事件和直接子进程的等待结果 -15。最终执行状态 CANCELLED，控制状态 CANCEL_REQUESTED。stdout 15 字节，stderr 为空。没有第二次提交、第二次取消、轮询或清理。

维护者接受 [E](p10-lost-ack.md) 在本机注入确认丢失模型下的证据。[D](p10-disconnect.md) 仍未通过。D、E 合并满足运行中恢复要求。P00 保持 accepted，P01 已关闭，P02 仍为 **awaiting qualification**。协议 v1 和 [ADR-0012](../../adr/0012-existing-run.md) 仍为候选，未进入 P03。

## 独立授权、来源与输入

- 操作者为 F 独立确认有权在原 p10 共用普通账户上直接运行这一次短时脱离会话 CPU 程序，并取消本次 LabMoor 自己创建的 Attempt。站点允许且无需强制调度器。节点本地存储和含 D、E 留存物的 2 MiB 总额度仍适用。仅原控制端操作，其他使用者已协调不干预。继续接受共享 UID 及非交互登录初始化未核实的风险。
- 初始工作树干净。HEAD 和 origin/main 同为 `ce19349b6ad5ea9f321b3e56aae6c84d2c6add88`。生产源码、工作流及 pyproject.toml 与 [49780017772 受测版本](hosted-839083e.md) `839083e18a087c396b56af5a3b63dc907f1ebf45` 无差异。原 wheel、原安装目录、Git 与工作树的 32 个模块逐字节一致，原启动器与 RECORD 对应。未重跑托管 CI、构建发行物、重装 Runner 或单独 inspect。
- 原控制端离线复核 [A](p10-preflight.md)、[B](p10-file.md)、[C](p10-install.md)、[Q6](p10-handshake.md) 的命令、输入和私有回执，重验 D、E 通信及终态记录。唯一 p10 库存、静态重导入、Windows 操作者、端点、账户、凭据引用及文件身份、三条端点主机公钥、完整信任摘要和隔离状态均通过。未读取私钥。GetBestInterfaceEx 和路由表均指向原 external-overlay 的非默认 EasyTier 直达路径。未更改网络。
- 只将 E 的例次从 `lost-ack` 换为 `cancel`。原系统 Python 3.12.3 以 `-I -S -B -u` 和原入口绝对路径执行，cwd 为入口父目录。原 45 秒睡眠、90 秒期限、3 秒 TERM 宽限、只对核验通过的直接子进程允许升级、两流各 4096 字节、OMP_NUM_THREADS=1、空 CUDA_VISIBLE_DEVICES。无 GPU、训练、依赖安装、环境激活或脚本改动。

| 核验材料 | SHA-256 |
|---|---|
| 原 0.1.0.dev0 wheel | `586205e2086a41f0b8d0dd4d07fe7949ff448ed87347471b5144f0a9454f4f45` |
| [32 个模块集合](verification.md) | `4db548c4b031489ad4837d524e62f7f7c1c7f9a6dbae89994bb82fdadbfb6c21` |
| 原 p02.1，34612 字节 | `8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad` |
| B 的 smoke.py，134 字节 | `fd655600a8de56840df9aeb69ee7bcab2ae9b33a88bbe6c26f9935392a8dc062` |
| [F 核验工具](cancel_trial.py)，12967 字节 | `541c966ee6a17b7a948d633e39092cd256c46a94b0d3c9da20dfdb9552f2a5e2` |
| [F 窗口交接](cancel_trial.ps1)，4590 字节 | `281ac6c19ee9a96e1d6157d6e0610807292d12291527d2c37e26e87abd69757a` |
| [复用的 E 记录与进程检查](lost_ack.py)，14638 字节 | `1308f2e22296fe611f0d5cf29edcc71d48d20599c41061627fb1f922a0d48fd8` |
| [F 合成测试](../../../tests/test_gate_f.py)，10309 字节 | `7f72bc6c609b17f58b0a4198a26806ec5470ba7389a8866fbb12eb5a1a7cd4b3` |

## 事前演练与计时决策

1. 从 [E](lost_ack.py) 复用记录读写、台账摘要、进程创建检查和观察器初始化。F 自行核对六次操作的顺序和控制状态，未调用 E 的响应丢弃逻辑。原封转交请求及答复。用独立只读 SQLite 连接按计划 ID 唯一选择 Run，校验顶层 plan_digest、审批、提交摘要、Attempt 和意图顺序。实机前逐字节审阅、私下固定声明及工具，各窗口验证同一清单。
2. 原安装版在合成库存和本地管道下通过 2 项工作流及证据测试，用时 6.03 秒。临时台账含过期未消费的 Q6 计划、正常完成的 D、E、F 的新计划和已消费审批。每步新进程调用实际核验工具和生产 CLI。仅在测试中替换交互确认和客户端参数，禁止启动夹具以外的传输程序。覆盖仅 accepted、实时 RUNNING、标记已确认但未终止、取消终态、回执与两流。另验合成的 TERM 后 KILL 序列。
3. 拒绝错误 Run、Attempt、计划或提交摘要、boot 不符、非运行或过期观测、已有取消意图、自然退出、缺信号、信号与等待结果冲突、只有取消答复、重复提交或取消、额外子进程及错误输出。终态保留 CANCEL_REQUESTED。实机没有为了验证升级而强制发送 KILL。
4. 三个本机 PowerShell 进程另行演练交接。临时副本仅把调用指向隔离测试入口，该入口运行同字节 F 工具和原安装版，走 9 个 CLI 进程、12 次本机管道响应，零 SSH。从模拟 submit 返回至首次校对及取消响应分别为 620.8122 ms、1223.9267 ms。后四次相关管道传输共 705.9855 ms，余下本地交接、进程启动与核验约 517.9412 ms。
5. E 实机首次恢复用时 8.536400 秒。按 E 的较慢交互为两次人工确认各留约 10 秒，四次 SSH 按每次约 0.8 秒，加约 0.52 秒本机开销，估算约 24 秒。保留 45 秒原脚本，目标约 30 秒内完成取消。网络和人工耗时无保证，四次客户端上限合计已超过睡眠时间。未创建 70 秒版本，未延长期限。

## 实机交接与证据

三个可见的 PowerShell 窗口先准备 C、B、A。每个步骤以原安装版 Python 的隔离模式运行 [F 工具](cancel_trial.py)，逐次调用 labmoor.cli.main。具体命令参数见 arguments 和[调用顺序](cancel_trial.ps1)。六个联网动作分别保留生产 CLI 预览、原终端 stdin 和 stderr，操作者逐项键入确认。未模拟终端、代填或拦截确认输入。终端审计只能验证真实交互流程，不能独立鉴别自然人身份。

| 控制端 UTC | 操作与核验 |
|---|---|
| 14:02:33.645–14:02:35.087 | C、B、A 依次打开。C 已等待 B，B 已等待 A。随后 A 离线生成唯一的新计划，核对规范摘要、原绑定、声明、操作者及生产 proposal。有效期 14:02:35 至 14:07:35 |
| 14:02:40 | 本人确认 apply 后，台账已提交一次审批消费和唯一的 submit INTENT。首个 hello 和 submit 创建前均已通过独立读连接核验，原始状态尚无回执 |
| 14:02:41.381–14:02:41.447 | apply CLI 退出 0。只有 accepted，live=false，FRESH / UNKNOWN / NONE，原因为 START_UNVERIFIED。两个 SSH 进程均退出。B 等待并核实 A 已退出 |
| 14:02:41.587–14:02:49.168 | B 在新进程中独立确认首次 reconcile，取得 FRESH / RUNNING / NONE，live=true，cancel_pending=false。核实原端点、boot、提交和两个存活进程后才显示取消预览 |
| 14:02:49.312–14:02:54.666 | B 在另一进程复核最新本地视图与首次校对一致，操作者独立确认原 Run 的 cancel。14:02:53 已提交唯一 cancel INTENT。答复保留前三个事件，live=true、cancel_pending=true，仍为 RUNNING / CANCEL_REQUESTED |
| 14:02:54.712–14:03:05.820 | C 观察到 B 退出，等待 5 秒，覆盖 3 秒宽限。14:02:59.870 启动新进程，仅一次终态 reconcile。实收 FRESH / CANCELLED / CANCEL_REQUESTED，live=false，退出值 -15 |
| 14:03:06.001、14:03:06.181 | 离线 receipt 和 events 分别完成 |
| 14:03:12.294、14:03:20.745 | 独立确认的 stdout、stderr 读取分别完成，C 于 14:03:20.806 关闭 |

控制端单调计时，从 submit 传输返回至首次校对、取消答复和终态校对返回分别为 **7.782937 秒、13.2785455 秒、24.4386937 秒**。远端采用 Runner 本机 UTC 整秒，两侧未校准，未用跨端时差推断因果。

### 逐次 SSH

原控制端使用系统 OpenSSH 严格验钥，禁用代理、转发、信任更新与复用。连接上限 5 秒，客户端上限 20 秒，ConnectionAttempts=1，零自动重试。表中区间为控制端分派至返回记录，单调时长从分派标记至 bounded 返回，包含本机标记写入。每行一个 SSH 子进程。

| 次序 | 动作 | 控制端 UTC | 单调时长 ms | 请求 / 响应 B | 退出码 |
|---|---|---|---:|---:|---:|
| 1 | apply · hello | 14:02:40.015–14:02:40.685 | 669.2473 | 127 / 290 | 0 |
| 2 | submit | 14:02:40.691–14:02:41.373 | 681.7305 | 1173 / 793 | 0 |
| 3 | 首次校对 · hello | 14:02:47.831–14:02:48.503 | 671.6190 | 127 / 290 | 0 |
| 4 | reconcile | 14:02:48.509–14:02:49.155 | 646.1384 | 317 / 1552 | 0 |
| 5 | cancel · hello | 14:02:53.269–14:02:53.965 | 696.4541 | 127 / 290 | 0 |
| 6 | cancel | 14:02:53.979–14:02:54.651 | 672.3026 | 314 / 1548 | 0 |
| 7 | 终态校对 · hello | 14:03:04.438–14:03:05.125 | 686.5473 | 127 / 290 | 0 |
| 8 | reconcile | 14:03:05.136–14:03:05.811 | 674.8868 | 317 / 3026 | 0 |
| 9 | stdout · hello | 14:03:10.931–14:03:11.612 | 680.2603 | 127 / 290 | 0 |
| 10 | logs · stdout | 14:03:11.622–14:03:12.281 | 658.7360 | 354 / 3090 | 0 |
| 11 | stderr · hello | 14:03:19.353–14:03:20.049 | 695.9557 | 127 / 290 | 0 |
| 12 | logs · stderr | 14:03:20.065–14:03:20.728 | 662.7676 | 354 / 3070 | 0 |

事后离线复算 12 组规范请求和响应，逐组核对操作、互异请求 ID、长度、摘要、意图顺序和进程退出。六次 hello 均匹配 p02.1、原包、UID 与 boot。所有目标操作均绑定同一 Run、Attempt 和提交。SQLite 完整性检查通过，共四份计划、三个 Run 和三个 Attempt，含 Q6 的未消费旧计划。排除唯一 F 计划及其 Run 和相应审计行，台账逐行摘要与事前一致。D、E 两个私有目录的文件名称和内容摘要均未变。真实 ID、路径、主机信息、授权材料、提交摘要、进程身份和原始记录只在原控制端保存。

### 远端持久事件与输出

| 序号 | 远端 UTC | 事件 | 证据 |
|---|---|---|---|
| 1 | 14:02:42 | accepted | 原 UID、boot、解释器和入口摘要 |
| 2 | 14:02:43 | supervisor | 一个监督者，原 UID、有效 PID 和正启动计数 |
| 3 | 14:02:43 | started | 唯一直接子进程，独立 PID 和正启动计数 |
| 4 | 14:02:56 | cancel_requested | 监督者处理本次标记 |
| 5 | 14:02:56 | signal_requested | 请求 SIGTERM，signal=15 |
| 6 | 14:02:56 | signal_sent | 身份复验通过，发送 15 成功 |
| 7 | 14:02:56 | exited | 监督者取得子进程等待结果 -15，无截断和持久化错误 |

[运行时](../../../src/labmoor/execution/runtime.py)核对 boot、监督者及子进程的 UID、PID、procfs 启动计数、非僵尸状态和直接父子关系。真实首次校对及取消操作均返回 live=true。控制器只经生产接口请求取消。远端请求处理程序建立空标记并同步。[监督者](../../../src/labmoor/execution/supervisor.py)在发送前复核磁盘提交、事件、持有凭据、boot、自身及尚未回收的直接子进程身份。由监督者发送并等待，未手动创建标记或直接发信号。没有 SIGKILL、期限事件、第二次启动或额外信号。

原始 accepted 前缀、首次校对和取消答复的前三项均与终态对应位置相同。终态校对、离线 receipt、events、两流响应及台账的七个事件完全一致，序号连续且事件 ID 互异。[重放器](../../../src/labmoor/execution/evidence.py)核对取消触发、请求、成功发送及相符的负退出码。[台账](../../../src/labmoor/execution/ledger.py)保留控制意图 CANCEL_REQUESTED。

两次 logs 均为 offset=0、limit=4096。私下严格解码 Base64 并逐字节比对原 Attempt、流、偏移、退出事件长度和实际内容。stdout 为 `b"started cancel\n"`，含 LF 共 **15 B**。stderr 为 `b""`，**0 B**。logs_synced=false，未验证完整可恢复日志同步。

## 要求与验证边界

| 需求与用例 | 本次证据与限制 |
|---|---|
| R02、R21、R23 · Q03、Q21、Q23 | 原账户、目标、审批身份、精确计划及逐操作确认。未在实机制造身份冲突 |
| R04、R07 · Q05、Q06 | 单次提交，先记录本地意图，accepted 后保留 UNKNOWN，独立校对同一尝试。未重做 E 或注入崩溃 |
| R05 · Q04、Q08 | 新控制进程验证实时运行。未重启节点，不能推断通用登出政策 |
| R06 · Q07 | 已验证本次直接子进程的取消、SIGTERM 与等待结果。自然退出和异常证据拒绝为合成测试。未实机制造 PID 复用或强制升级 |
| R28 · Q27 | 事件和回执跨进程重读，前缀一致。未实测缺序补读或日志续传 |

结论只适用于本次协作共享 UID、原控制端、单一直接子进程。相同 UID 的其他使用者仍可能干预。没有独立内核层面的信号因果证明，不能推及任意进程树、对抗性隔离、硬配额或普遍可靠性。

## 本机检查与交接

```powershell
git diff --exit-code 839083e -- src .github pyproject.toml
$wheel=(Resolve-Path '.venv/p02-wheel/Scripts/python.exe').Path
@'
from pathlib import Path
import sys,labmoor
assert Path(labmoor.__file__).resolve().is_relative_to(Path(sys.prefix))
sys.path.append(str(Path('.venv/p00q-dev/Lib/site-packages').resolve()))
import pytest
sys.exit(pytest.main(["-q","--tb=short","tests/test_gate_f.py","-x"]))
'@ | & $wheel -I -B -
wsl.exe --distribution Ubuntu-24.04 --exec /usr/bin/env -i PATH=/usr/bin:/bin LC_ALL=C.UTF-8 /usr/bin/python3.12 -I -S -B -m unittest discover -s tests -p test_residual.py -v
$python=(Resolve-Path '.venv/p00q-dev/Scripts/python.exe').Path
& $python -I -B -m pytest -q --tb=short -rs
& $python -I -B -m mypy --strict src
& $python -I -B -m mypy --strict --platform linux src
& $python -I -B -m labmoor validate examples/experiment.toml --json
& $python -I -B -m ruff check .
& $python -I -B -m ruff format --check .
git diff --check
git diff --cached --check
git status --short --branch --untracked-files=all
```

- Windows 全量通过 460 项、41 个子测试，39 项 Linux 专用测试跳过，用时 57.36 秒。两种严格类型检查各 32 个生产文件通过。示例清单为 execution=not_submitted。Ruff 检查和格式通过。[索引及文档检查](../P01/gb-verification.md)覆盖 158 个文件、31 个需求、32 个用例及 21 个固定版本。
- [只读核查夹具](../../../tests/test_residual.py)在本机 WSL Ubuntu 24.04 临时 HOME 中通过 7 项，用时 0.717 秒。包含实际固定 shell 命令、合成的三组记录、额外项、链接、权限、回执摘要冲突和测试自身的进程身份。未在 p10 运行该工具。
- 仅变更 FILES.md、docs/status.md、docs/evidence/P02 下的 README.md、gates.md、cancel_trial.py、cancel_trial.ps1、residual.py、本文及 tests 下的 test_gate_f.py、test_residual.py。最终提交和 Git 状态见交接消息。

**F 已用完 12/12 次 SSH，累计 36/38。** 已准备[下一步一次只读核查的独立申请](gates.md)，固定工具 7913 字节，固定命令 7952 字节。原控制端排他保存并回读核验 696 字节精确输入及其摘要，以及 5 个目录、12 个文件的清理候选清单。核查未执行，当前尚无这些运行对象的实机 inode 和完整文件摘要。清理须在实际核查后另行批准。没有动用余下两次连接。
