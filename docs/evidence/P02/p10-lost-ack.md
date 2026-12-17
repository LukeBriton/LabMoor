# P02-Q8 · p10 提交确认丢失与运行中恢复

2026-12-17 UTC。**Gate E 通过，范围限于成功收到真实 submit 响应后在本机丢弃一次答复。** 生产控制器从已落盘的意图恢复了原 Run 和 Attempt。重复 apply 未发起 SSH。提交响应返回后约 8.536 秒，新进程取得 FRESH / RUNNING / NONE，随后另一进程取得退出 0 和完整事件，双流逐字节匹配。

维护者接受 [Gate D 的正面证据](p10-disconnect.md)，保留其未通过结论。D 证明原发起连接和终端退出后程序顺利完成，首次校对时已是终态。E 独立取得运行中的实时观测。依 Q8 裁决，**D 与 E 合并满足 P02 的运行中恢复要求**。未重做 D，未更改 D 的观测或结论。P00 保持 accepted，P01 已关闭，P02 保持 **awaiting qualification**。协议 v1 与 [ADR-0012](../../adr/0012-existing-run.md) 仍为候选。

## 基线与本次授权

- 起始工作树干净。HEAD 与 origin/main 均为 `8eaeccf92afe9b635f20ab01d26ebfde5f5fdc8c`。生产源码、工作流和 pyproject.toml 与 [托管受测版本](hosted-839083e.md) `839083e18a087c396b56af5a3b63dc907f1ebf45` 相同。核对 Git、工作树、原 wheel 和原安装版的 32 个 Python 模块，逐字节一致。未重复托管 CI、构建、部署或独立 inspect。
- 在原 Windows 控制端复核 [A](p10-preflight.md)、[B](p10-file.md)、[C](p10-install.md)、[Q6](p10-handshake.md) 的私有记录、版本、命令、输入与回执绑定，复验 D 的十组通信摘要、事件和两流。原 Windows 操作者、唯一 p10 库存、静态导入、共用账户、端点、凭据文件标识、三条已知主机公钥、信任文件摘要和执行绑定匹配，无隔离阻断。未读私钥。GetBestInterfaceEx 与活动路由均匹配原 EasyTier 非默认直达路径，未改网络。
- 操作者为 E 单独确认有权直接执行这一次 45 秒的普通用户 CPU 脱离会话试验，站点允许且不强制调度器。节点本地存储和含 D 留存物在内的 2 MiB 总额度适用，只有原控制端操作，其他共用账户使用者已协调不干预。操作者接受同 UID 无隔离和非交互登录初始化未核实的风险。
- 原计划声明只把参数从 `disconnect` 换为 `lost-ack`。复核原系统 Python 3.12.3 路径和摘要、`-I -S -B -u`、原入口及父目录 cwd。睡眠 45 秒，期限 90 秒，TERM 宽限 3 秒，仅直接子进程允许按原策略升级。每流上限 4096 字节，OMP_NUM_THREADS=1，CUDA_VISIBLE_DEVICES 为空。无 GPU、训练、Conda、依赖安装、取消、远端改包、改脚本或清理。

| 实际核验对象 | SHA-256 |
|---|---|
| 原 0.1.0.dev0 wheel | `586205e2086a41f0b8d0dd4d07fe7949ff448ed87347471b5144f0a9454f4f45` |
| [32 个模块的集合摘要](verification.md) | `4db548c4b031489ad4837d524e62f7f7c1c7f9a6dbae89994bb82fdadbfb6c21` |
| 原 p02.1，34612 字节 | `8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad` |
| 原 smoke.py，134 字节 | `fd655600a8de56840df9aeb69ee7bcab2ae9b33a88bbe6c26f9935392a8dc062` |
| [恢复工具及注入适配器](lost_ack.py)，14638 字节 | `1308f2e22296fe611f0d5cf29edcc71d48d20599c41061627fb1f922a0d48fd8` |
| [窗口交接脚本](lost_ack.ps1)，3950 字节 | `d8ec66bf3a30aef57b30159bea96b557db84fa3273e9f19791653ae14fd47f1c` |
| [合成测试](../../../tests/test_gate_e.py)，9146 字节 | `fb9283d7816a4e568ca5b86ff331a44a4e4fb9afbb1c2d5222546d403e9a652d` |

## 事前演练与工具边界

1. 用临时库存、伪端点和真实 SQLite 实现构造过期未消费计划、已完成的 D、待审批的 E。每步在独立 Python 进程运行同一份工具与生产 CLI。合成测试只在夹具内替换确认和客户端参数，子进程白名单仅允许本地 Python 管道响应器。没有连接真实主机。读取顶层 `preview["plan_digest"]`，用 `WHERE plan=?` 唯一选择 Run，通过 ledger.load、审批、Attempt 和提交摘要校验，避免按全表数量或顺序猜测。
2. 初版演练拦截了审批消费时间字段名不一致、分派记录的参数重名。修正后原安装版 4 项测试通过，用时 11.23 秒。覆盖正常恢复、首次校对过晚、传输非零退出、答复 ID 不符。前两项均完成意图落盘、丢弃一次答复、UNKNOWN / UNREACHABLE、同计划重复 apply、两次校对、离线回执和两流读取。验证额外提交和重复操作被拒，失败或答非所问时不注入。另验摘要不符被拒及旧行被改能检出。
3. 另用三个本机 PowerShell 进程演练 A、B、C 交接。仅在临时副本把 Python 调用指向上述合成入口，保留交接、等待、退出和逐项调用顺序。执行同字节 Python 工具，9 个 CLI 进程、10 个本机管道响应，零 SSH。从模拟提交返回到首次校对响应为 867.25 ms，不含真实人工确认或网络时间。
4. 实机前审阅并对照上表原始字节，排他创建控制端私有工作目录。每个窗口检查清单、两个工具、绑定和声明。原安装环境的 Python 以 `-I -B` 调用工具，每次只执行一个 `labmoor.cli.main`。保留原 stdin、stderr 及生产确认逻辑，JSON 输出私存。五个联网动作分别在真实可见窗口由操作者审阅和输入。未预填、截取输入或模拟 TTY。终端审计本身不能独立鉴别键入者的自然人身份。
5. 工具逐步独占创建并同步本机记录，按动作顺序和上一步完成标记限制调用。核对生产调用者、原严格验钥 argv 摘要、固定命令、环境、请求帧、审批及提交身份。只允许指定五个动作各派生两个系统 SSH。重复 apply 及离线步骤禁止创建子进程。保留每次响应摘要和长度，丢弃的原始 submit 答复未转交控制器。

## 三类实机证据

### 1. 真实提交与执行

B 于 13:43:28.599 打开。A 于 13:43:29.228 打开，B 于 13:43:29.411 就绪。此时才生成独立五分钟计划，有效期为 **13:43:29 至 13:48:29**。计划规范摘要、生产 proposal、操作者、执行绑定、原解释器和入口一致。计划 ID 区别于 D。操作者核对生产预览并亲自确认一次 apply。

13:43:38，原台账完成一次审批消费并提交唯一的 submit INTENT。首个 SSH 启动前及实际 submit 前，独立只读 SQLite 连接均已观察到原审批、唯一 Run、Attempt 和提交身份，尚无远端回执。第 2 次 SSH 退出 0，transport.bounded 在 13:43:39.514 成功返回 793 字节。答复仅含一条 accepted，随后由独立校对取得实际启动证据。

### 2. 仅本机注入确认丢失

适配器原样调用生产 transport.bounded。只在第 2 次传输成功、退出码、请求 ID、操作、规范响应、boot 和接受事件均验证后，于 **13:43:39.516** 记录一次注入及接受前缀摘要，向生产控制器抛出 `Problem("SSH_TIMEOUT", 4)`。没有断开网络或终止 SSH 服务。其余九次响应照常返回。

13:43:39.523，生产 apply CLI 返回 4，错误 SSH_TIMEOUT、retryable=false。台账为 **UNREACHABLE / UNKNOWN / NONE**，原因 SUBMISSION_UNCONFIRMED，receipt 为空，cursor=0。该错误仅说明控制器没有收到确认。窗口工具核验了预期错误后正常结束。两次 SSH 子进程及发起 CLI 均已退出，B 于 13:43:39.613 确认 A 终端关闭，无 SSH 复用。

### 3. 从原始意图恢复

| 控制端 UTC | 操作与实际结果 |
|---|---|
| 13:43:39.768–13:43:39.792 | B 在新 CLI 用完全相同的计划 ID 和顶层摘要重复 apply。返回 0，repeated=true，Run、Attempt、提交及状态完整一致。进程创建计数 0，前后台账所有行摘要相同，无新审批或提交 |
| 13:43:39.937–13:43:48.068 | B 随即在另一进程由本人确认首次 reconcile。实收 live=true，**FRESH / RUNNING / NONE**，原 boot、原提交、监督者和直接子进程均匹配。B 于 13:43:48.121 关闭 |
| 13:44:31.036–13:44:42.013 | 新窗口 C 由本人确认第二次 reconcile。**FRESH / SUCCEEDED / NONE**，退出 0，无信号、取消、持久化错误或截断 |
| 13:44:42.170、13:44:42.318 | 离线 receipt 及 events 完成，原事件前缀完整 |
| 13:44:49.969、13:44:56.336 | 分别确认并完成 stdout、stderr 单次有界读取。C 于 13:44:56.383 关闭 |

控制端单调计时从真实 submit 返回至两次 reconcile 返回分别为 **8.536400 秒、62.488051 秒**。两端时钟未校准，远端事件使用 Runner 自己的 UTC 整秒时间。运行中结论依据原始 live 标志及身份检查，未用跨端时间差替代。

## SSH 逐次计量

系统 OpenSSH 仅访问原端点，连接上限 5 秒、客户端上限 20 秒、ConnectionAttempts=1，严格验钥，关闭代理、转发、信任更新和连接复用。没有自动重试。UTC 覆盖本机分派记录到返回记录，单调计时从分派标记至 bounded 返回，含本机标记写入。每行均为独立 SSH 子进程。

| 次序 | 动作 | 控制端 UTC | 单调时长 ms | 请求 / 响应 B | 退出码 |
|---|---|---|---:|---:|---:|
| 1 | apply · hello | 13:43:38.058–13:43:38.828 | 770.1762 | 127 / 290 | 0 |
| 2 | submit | 13:43:38.837–13:43:39.514 | 677.2216 | 1175 / 793 | 0 |
| 3 | 首次校对 · hello | 13:43:46.688–13:43:47.369 | 681.3211 | 127 / 290 | 0 |
| 4 | reconcile | 13:43:47.381–13:43:48.051 | 669.8524 | 317 / 1552 | 0 |
| 5 | 二次校对 · hello | 13:44:40.616–13:44:41.293 | 676.7562 | 127 / 290 | 0 |
| 6 | reconcile | 13:44:41.304–13:44:42.002 | 698.6744 | 317 / 1980 | 0 |
| 7 | stdout · hello | 13:44:48.587–13:44:49.271 | 684.5805 | 127 / 290 | 0 |
| 8 | logs · stdout | 13:44:49.284–13:44:49.956 | 671.6130 | 354 / 2048 | 0 |
| 9 | stderr · hello | 13:44:54.925–13:44:55.617 | 692.3073 | 127 / 290 | 0 |
| 10 | logs · stderr | 13:44:55.635–13:44:56.322 | 686.4654 | 354 / 2048 | 0 |

事后只读复算十组规范帧，长度和 SHA-256 逐一匹配，十个请求 ID 互异。五次 hello 的版本、包、UID、boot 均匹配。通过首次校对保留的 accepted 事件和原请求 ID 重建被丢弃的响应，摘要与实际返回及注入记录相同。每个目标操作均绑定同一提交。

## 持久证据及原记录保护

| 序号 | 远端 UTC | 事件与核对 |
|---|---|---|
| 1 | 13:43:41 | accepted，原 UID、boot、真实解释器及原脚本摘要 |
| 2 | 13:43:41 | supervisor，原 UID、有效 PID 及正启动计数 |
| 3 | 13:43:41 | started，唯一直接子进程，原 UID、独立 PID 及正启动计数 |
| 4 | 13:44:26 | exited，与 started 相隔 45 秒，code=0，两流未截断 |

首次校对返回 1–3。[运行时](../../../src/labmoor/execution/runtime.py)在原 boot 上核对两进程身份、活动状态和直接父子关系后报告 live。[重放器](../../../src/labmoor/execution/evidence.py)与本机台账均确认为 RUNNING。第二次校对返回 1–4，原前缀不变。离线 receipt、events、两次日志附带的事件和最终台账一致。两次日志均为 offset=0、limit=4096。严格解码 Base64 并核对提交、流、偏移、退出事件长度及末尾 LF。

| 流 | 精确输出 | 实收 |
|---|---|---:|
| stdout | `b"started lost-ack\n"` | 17 B |
| stderr | `b"finished lost-ack\n"` | 18 B |

最终 logs_synced=false。此处仅验证两个有界读取，可恢复日志同步留给 P03。

原 D 私有目录下所有文件的相对名称和内容摘要前后一致。按原行号与列值核对 SQLite，排除 E 的计划、对应 Run 和两者审计行后，其余行与试验前摘要相同。完整性检查通过。最终共三份计划、两个 Run、两个 Attempt，含一份未消费的 Q6 过期计划。D、E 各一次提交，零取消。真实目录、主机地址、凭据引用、审批及计划材料、各类私有标识和原始输出仅留在原控制端。

## 需求与验证

| 需求与用例 | 本次结论与边界 |
|---|---|
| R02、R21、R23 · Q03、Q21、Q23 | 实际身份、预览、审批及意图在分派前核对，逐项确认，单独计量。未实机制造验钥冲突 |
| R04、R07 · Q05、Q06 | 本地丢弃成功答复一次。重复 apply 只读既有记录，无新审批或远端启动。未制造真实网络中断、并发重复提交或其他崩溃 |
| R05 · Q04、Q08 | D 和 E 合并取得原连接退出、运行中恢复及持久终态证据。未重启远端，不推断通用登出策略、其他主机或多进程训练行为 |
| R06 · Q07 | E 已观察到存活的监督者与直接子进程，未做取消、PID 复用或信号竞态试验 |
| R28 · Q27 | 跨进程前缀一致，序号连续，单次启动和退出。未实测事件缺失补读或完整日志续传 |

实机命令参数及其顺序见[窗口脚本](lost_ack.ps1)和 [arguments、execute](lost_ack.py)。A 为 plan、apply，B 为同计划 apply、首次 reconcile，C 为二次 reconcile、receipt、events 和双流 logs。下列为本地检查。原安装版演练由测试入口将开发环境里的 pytest 加入本机父进程搜索路径，九个控制器进程均使用原安装解释器的隔离模式。

```powershell
git diff --exit-code 839083e -- src .github pyproject.toml
git diff --exit-code 8eaeccf -- docs/evidence/P02/p10-disconnect.md docs/evidence/P02/disconnect_audit.py tests/test_gate_d.py
$wheel=(Resolve-Path '.venv/p02-wheel/Scripts/python.exe').Path
@'
from pathlib import Path
import sys,labmoor
assert Path(labmoor.__file__).resolve().is_relative_to(Path(sys.prefix))
sys.path.append(str(Path('.venv/p00q-dev/Lib/site-packages').resolve()))
import pytest
sys.exit(pytest.main(["-q","--tb=short","tests/test_gate_e.py","-x"]))
'@ | & $wheel -I -B -
$python = (Resolve-Path '.venv/p00q-dev/Scripts/python.exe').Path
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

Windows 全量 457 项通过、41 个子测试通过，33 项 Linux 专用测试跳过，用时 34.57 秒。两个严格类型目标各 32 个生产文件通过。示例清单返回 execution=not_submitted。Ruff 检查和格式通过。[索引与文档检查](../P01/gb-verification.md)核对 152 个文件、31 个需求、32 个用例与 21 个固定版本。生产实现及 D 证据没有改动。

仅变更 FILES.md、docs/status.md、docs/evidence/P02 下的 README.md、gates.md、lost_ack.py、lost_ack.ps1、本文及 tests/test_gate_e.py。最终提交和 Git 状态见交接消息。

## 停止边界

E 用完 **10/10 次 SSH**，一次真实提交，零次取消。累计 **24/38**，余下 14 次仅为规划。[F 独立申请草案](gates.md)拟在原账户和预算下另行批准一次 cancel 例次，先核验运行中的原 Attempt，另行交互批准一次取消，再核验信号、实际退出和两流，至多 12 次 SSH。余下两次为另批收尾。未生成 F 计划、未取消、未清理。
