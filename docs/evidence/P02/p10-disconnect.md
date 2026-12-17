# P02-Q7 · p10 首次断开与重连

2026-12-17 UTC。**程序退出 0，Gate D 未通过。** 原提交连接和发起终端退出后，唯一一次启动的程序完成了 45 秒负载。新进程两次校对同一 Attempt，均只见终态。本地临时核验脚本出错，错过了运行中恢复窗口。没有取得独立的 `FRESH / RUNNING / NONE` 观测，不能从事后回执补推这一项。未补投，未追加连接。

维护者接受 [A](p10-preflight.md)、[B](p10-file.md)、[C 安装](p10-install.md)及 [Q6 生产握手](p10-handshake.md)。P00 保持 accepted，P01 已关闭，P02 保持 **awaiting qualification**。协议 v1 和 [ADR-0012](../../adr/0012-existing-run.md) 仍为候选。

## 实际范围和离线复核

- 原操作者独立确认有权用 p10 原共用普通账户直接执行这一次短时脱离会话的 CPU 程序，站点允许且无需强制使用调度器。节点本地存储和总计 2 MiB 额度仍适用，只有原控制端操作，已协调其他使用者不干预。操作者继续接受同 UID 无隔离及非交互登录初始化未核实的风险，要求本人在真实 PowerShell 中逐项确认。
- 起始工作树干净。HEAD 和 origin/main 均为 `240f28e370cabf6dfd5de1d00f3e6b500b11d3f1`。对照 [49780017772 受测版本](hosted-839083e.md) `839083e18a087c396b56af5a3b63dc907f1ebf45`，src、.github 和 pyproject.toml 无变化。复核 [Q6 身份表](p10-handshake.md)的每项原值。Git、工作树、原 wheel 和原安装版 32 个模块逐字节一致，集合摘要为 `4db548c4b031489ad4837d524e62f7f7c1c7f9a6dbae89994bb82fdadbfb6c21`。原 0.1.0.dev0 wheel 的 SHA-256 为 `586205e2086a41f0b8d0dd4d07fe7949ff448ed87347471b5144f0a9454f4f45`，原启动器与 RECORD 一致。未重复托管 CI、构建或安装。
- 重新核对私有 A/B/C/Q6 的版本、固定命令、输入和结果绑定。原 Windows 操作者、唯一 p10 库存、静态重导入、账户、端点、凭据引用与文件身份、精确端点三条已知主机公钥、完整信任文件摘要和历史绑定一致，无隔离阻断。未读私钥。GetBestInterfaceEx 和活动路由均指向原 external-overlay 的非默认直达 EasyTier 接口。未启动受管网络或另作 inspect。
- 继续使用 C 的 p02.1 包 34612 字节，SHA-256 为 `8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad`。A 的原系统 Python 3.12.3 以 `-I -S -B -u` 执行 B 的原 134 字节 smoke.py，SHA-256 为 `fd655600a8de56840df9aeb69ee7bcab2ae9b33a88bbe6c26f9935392a8dc062`。cwd 为入口父目录，唯一参数 `disconnect`。原固定环境，OMP_NUM_THREADS=1，CUDA_VISIBLE_DEVICES 为空。睡眠 45 秒，期限 90 秒，TERM 宽限 3 秒，只允许对已核验直接子进程升级，双流各 4096 字节。没有修改脚本、环境或服务，未使用 GPU、Conda、依赖安装、数据或训练。
- 原 SQLite 完整性检查通过。事前只有 Q6 的握手和预览记录，零 Run、零 Attempt。保留 12:48:51 至 12:53:51 的原过期计划，未消费。核对同一私有声明的原始字节后，于 **13:17:37** 生成唯一新计划，**13:22:37** 到期。两个计划的规范摘要各自通过 `codec.fingerprint("plan", plan)` 复算，新计划与生产 proposal 一致。仅计划 ID、生成和到期时间变更。操作者、目标绑定、解释器、入口、参数及限制均相同。事后仍只有这两份计划和一条新 Run。
- 完整计划和摘要、审批记录、Run 与 Attempt ID、submission_digest、请求 ID、进程标识、UID、boot、路径、凭据引用和原始响应均留在原控制端私有记录。本文按连接序号和事件序号关联，不公开可重用确认材料。

## 真实交互与控制端计时

[本机审计适配器](disconnect_audit.py)的 SHA-256 为 `a65aefbe951f74ecc508119177b5389b9e30b92b28dc5f4d387210247aa5b1c7`。仅在五个指定联网 CLI 进程通过私有 sitecustomize 加载，复用 [Q6 核验](hello_audit.py)。在 Popen 前检查真实 stdin、stderr 终端、生产调用链、原完整 SSH 参数和环境、固定启动命令、规范帧、目标和预算。独占新建分派记录并同步，单次调用限 hello 和对应动作。仅观察本次 transport.bounded 返回时的退出码、响应及单调计时。没有改写授权、请求或返回值。完整 CLI 输出私存，确认输入未截取、代填或模拟。

控制端预先打开两个可见的 PowerShell 窗口，共使用四个不同终端进程。五次联网操作各有独立生产 CLI 和本人交互确认。记录证明真实终端通过了确认流程，无法单凭记录独立鉴别键入者的自然人身份。

| 控制端 UTC | 观察结果 |
|---|---|
| 13:17:34.832 至 13:17:37 | B 先开，A 于 13:17:35.517 打开，B 于 13:17:35.699 就绪。A 离线 plan，显示完整新预览，操作者审阅并确认唯一一次 apply |
| 13:17:50 | SQLite 已提交审批消费和唯一的 submit INTENT。首次 SSH 创建前，第二个只读连接看到原操作者、有效期内一次消费、同一计划摘要、Run、Attempt、提交和目标绑定，尚无回执 |
| 13:17:51 | submit 答复仅有序号 1 的 accepted，live=false。生产台账为 FRESH / UNKNOWN / NONE，原因 START_UNVERIFIED。此时尚无启动证明 |
| 13:17:52.022 至 13:17:52.049 | 两个 SSH 均已退出且禁用复用。apply CLI 退出 0，B 等待并确认终端 A 进程已结束 |
| 13:17:52.244 至 13:17:52.404 | B 用原台账离线 runs list 和 status，找到同一 Run、Attempt 和提交引用 |
| 13:17:52.565 至 13:17:52.585 | 临时本地核验脚本抛出 KeyError，B 退出 5。此时累计只有 apply 的两次 SSH，尚未发起第一次 reconcile |
| 13:19:32.181 至 13:19:47.746 | 新恢复窗口核对原提交后，操作者首次确认 reconcile。CLI 于 13:19:47.722 退出，窗口随后关闭。首次已见 FRESH / SUCCEEDED / NONE，退出 0 |
| 13:20:23.269 至 13:20:36.027 | 再开新窗口和新 CLI，独立确认第二次 reconcile。同一台账、同一原始 Attempt，仍为 FRESH / SUCCEEDED / NONE，退出 0 |
| 13:20:36.169 至 13:21:06.087 | 离线 receipt 和 events 先后完成。分别确认 stdout、stderr 的 logs，CLI 于 13:20:52.664 和 13:21:03.906 退出。最后窗口退出 0 |

**错过窗口的原因**

我写的临时离线核验脚本从 `fresh["plan"]` 内取 `plan_digest`，该字段实际位于 `fresh["plan_digest"]`。原脚本也未覆盖仅有 accepted 时的 UNKNOWN。事前演练覆盖了审计适配器，遗漏了这一步的完整输入和状态。保留原始失败记录，只在单独的本地恢复脚本中更正取值并核验 START_UNVERIFIED，复核原始身份及分派数后继续。未改动生产实现、审计适配器、原计划或提交。

按控制端单调时钟，A 关闭至恢复窗口打开为 **100.135 秒**，submit 传输返回至首次 reconcile 目标传输开始为 **115.037 秒**。首次校对未达到 started 后约 30 秒内的目标。此时已收到 exited，第二次校对也晚于预定的 started 后约 50 秒。没有用终态或本地缓存替代实时进程验证。

## 逐次传输

系统 OpenSSH 走原端点，严格验钥，禁用代理、转发、信任更新、ControlMaster、ControlPath 和 ControlPersist。连接上限 5 秒，客户端上限 20 秒，ConnectionAttempts=1，零重试。下表为控制端创建子进程前至 bounded 返回的 UTC 记录和单调时长，字节数为请求和响应帧。每行均对应一个已退出的 SSH 进程。

| 次序 | 所属操作 | UTC 开始至结束 | 单调时长 ms | 请求 / 响应 B | 退出码 |
|---|---|---|---:|---:|---:|
| 1 | apply · hello | 13:17:50.583–13:17:51.253 | 669.4574 | 127 / 290 | 0 |
| 2 | submit | 13:17:51.270–13:17:51.979 | 708.6223 | 1177 / 793 | 0 |
| 3 | 首次校对 · hello | 13:19:46.317–13:19:46.996 | 678.1533 | 127 / 290 | 0 |
| 4 | reconcile | 13:19:47.015–13:19:47.697 | 681.9325 | 317 / 1980 | 0 |
| 5 | 二次校对 · hello | 13:20:34.642–13:20:35.320 | 678.4364 | 127 / 290 | 0 |
| 6 | reconcile | 13:20:35.335–13:20:35.983 | 648.1037 | 317 / 1980 | 0 |
| 7 | stdout · hello | 13:20:51.287–13:20:51.951 | 663.9446 | 127 / 290 | 0 |
| 8 | logs · stdout | 13:20:51.964–13:20:52.638 | 673.8934 | 354 / 2052 | 0 |
| 9 | stderr · hello | 13:21:02.522–13:21:03.179 | 656.8704 | 127 / 290 | 0 |
| 10 | logs · stderr | 13:21:03.196–13:21:03.867 | 669.9629 | 354 / 2052 | 0 |

事后按原计划、提交引用和操作复算十组规范帧，检查长度、SHA-256、互异请求 ID、操作对应和协议响应。五次 hello 的 p02.1、包摘要、UID 和 boot 均匹配 A/C/Q6。五个目标响应均与同一主机、同一 boot、唯一 Run、Attempt 和提交摘要一致。未收到取消请求，未发信号，未重复提交或启动。

## 远端回执与输出

远端事件取 Runner 自己的 UTC 整秒时间。两端未校准，跨端先后以请求、响应与持久事件前缀为据，不用两侧钟面相减。第 2 次 SSH 收到的 accepted 由后四个目标响应原样保留。两次 reconcile、离线 receipt、events、两次 logs 及最终台账均给出同一有序事件序列，序号连续，事件 ID 唯一。

| 序号 | 远端 UTC | 事件 | 核验 |
|---|---|---|---|
| 1 | 13:17:53 | accepted | 原 UID、boot、解释器和入口 SHA-256 匹配，跨进程回读保留原事件 |
| 2 | 13:17:53 | supervisor | 一个监督者，原 UID、有效 PID 和正的 procfs 启动计数 |
| 3 | 13:17:53 | started | 一次直接子进程启动，原 UID、独立 PID 和正的启动计数，引用同一提交 |
| 4 | 13:18:38 | exited | 与 started 相隔 45 秒，code=0，两流未截断，无持久化错误 |

监督者和子进程的身份来自持久回执。两次校对都在退出后，无运行时的进程存活观测。此次连接退出后仍取得完整的正常退出证据，不能推断 p10 的通用登出政策、同 UID 对抗场景、其他会话、p9、p11、多进程训练或其他工作负载的行为。

两个日志操作均为 offset=0、limit=4096。私下严格解码 Base64，逐字节核对原 Attempt、流、偏移、终态长度和末尾 LF。

| 流 | 精确字节表示 | 实收 | 结果 |
|---|---|---:|---|
| stdout | `b"started disconnect\n"` | 19 B | 相同 |
| stderr | `b"finished disconnect\n"` | 20 B | 相同 |

`logs_synced=false`。两次有界读取只验证本次输出，完整可恢复同步属于 P03。

## 需求、检查及交接

| 需求与用例 | 本次支持的结论及缺口 |
|---|---|
| R02 · Q03 | 原严格验钥、凭据及目标绑定，五组生产握手一致。未在实机制造密钥冲突 |
| R04、R07 · Q05、Q06 | 单次批准、意图先落盘、仅 accepted 时保留 UNKNOWN，同一 Attempt 校对至终态。未做确认丢失、并发重复或崩溃注入 |
| R05 · Q04、Q08 | 原连接和控制端退出后完成，独立进程恢复退出码及双流。**缺运行中恢复**。未重启远端 |
| R06 · Q07 | 已核验回执中的进程身份，控制状态 NONE。未测 PID 重用、取消或信号竞态 |
| R28 · Q27 | 新进程重读序号 1–4，前缀一致，无重复。未实测缺序补读或日志续传 |

实际生产 CLI 使用 [分步命令](gates.md) 中的原安装版和同一私有库存。A 用 `plan`、`apply`，B 用 `runs list`、`status`，恢复窗口用 `reconcile`，最后窗口用 `reconcile`、`receipt`、`events` 和两次 `logs`。上表只计五个联网动作的十次连接，未执行独立刷新。下列为本机离线检查。

```powershell
git diff --exit-code 839083e -- src .github pyproject.toml
$python = (Resolve-Path '.venv/p00q-dev/Scripts/python.exe').Path
& $python -I -B -m pytest -q --tb=short tests/test_gate_d.py tests/test_gate_c_hello.py
& $python -I -B -m pytest -q --tb=short -rs
& $python -I -B -m mypy --strict src
& $python -I -B -m mypy --strict --platform linux src
& $python -I -B -m labmoor validate examples/experiment.toml --json
& $python -I -B -m ruff check .
& $python -I -B -m ruff format --check .
git diff --check
git diff --cached --exit-code
git status --short --branch --untracked-files=all
```

- 实机前，[审计测试](../../../tests/test_gate_d.py)和 [Q6 测试](../../../tests/test_gate_c_hello.py)合计 7 项通过，用时 0.78 秒。覆盖旧、新计划身份，已提交意图，操作顺序，原 Attempt 绑定，请求、响应和额度。离线演练初次因 Windows 临时目录短路径别名被拒绝，改用规范化的测试目录后通过。用本机 Python 回显子进程验证十次 bounded 返回和计时，第十一次被拒绝，未联网。加载适配器的原安装版 `runner bundle --json` 仍给出原身份。
- 实机后新增一项合成回归，覆盖顶层摘要、仅 accepted 时的真实台账状态、同一引用和摘要不符拒绝。定向 8 项通过，用时 0.76 秒。测试使用临时台账，不重放私有交互脚本，不替代缺失的实机观测。
- Windows 全量 453 项通过、41 个子测试通过、33 项 Linux 专用测试跳过，用时 35.19 秒。两种严格类型检查各 32 个生产文件通过。示例清单为 execution=not_submitted。Ruff 检查通过，136 个文件格式通过。[索引与文档检查](../P01/gb-verification.md)覆盖 148 个文件、31 个需求、32 个用例及 21 个固定版本。生产差异、工作树空白和暂存区检查通过。

D 用完 **10/10 次 SSH**，含一次提交、零取消。合计 **14/38**，余下 24 次仅为规划。原对象、回执和输出保留，未清理。待维护者处理 D 的证据缺口。[下一步 E 的独立申请草案](gates.md)仅拟在本机模拟一次 lost-ack，最多 10 次 SSH。未生成 E 计划，未进入 E、F 或收尾。

以下为 Q7 实机交接时的工作树快照。当时尚未暂存、提交或推送。

```text
## main...origin/main
 M FILES.md
 M docs/evidence/P02/README.md
 M docs/evidence/P02/gates.md
 M docs/status.md
?? docs/evidence/P02/disconnect_audit.py
?? docs/evidence/P02/p10-disconnect.md
?? tests/test_gate_d.py
```
