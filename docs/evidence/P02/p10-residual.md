# P02-Q10 · p10 残留核查与清理申请

**G1 通过。** 2026-12-17 UTC，原控制端核对了全部 5 个目录、12 个普通文件、3 份终态回执和 6 个历史进程身份。唯一一次只读 SSH 后累计 **37/38**，3 次提交及 1 次取消的额度已用完。17 个对象均保留在现场。P02 状态为 **awaiting qualification**。

## 来源、许可与固定输入

- 起始工作树干净，`git rev-parse HEAD refs/remotes/origin/main` 均为 `bde8a28ffc1799211db0bb2374f26ed55d3ccc89`。`git diff --exit-code 839083e -- src .github pyproject.toml` 返回 0。受测版本为 `839083e18a087c396b56af5a3b63dc907f1ebf45`。[原四项 CI 记录](hosted-839083e.md)
- 原 wheel 的 SHA-256 为 `586205e2086a41f0b8d0dd4d07fe7949ff448ed87347471b5144f0a9454f4f45`。工作树、受测 Git 对象、wheel 和原安装目录中的 32 个模块逐字节一致，集合摘要为 `4db548c4b031489ad4837d524e62f7f7c1c7f9a6dbae89994bb82fdadbfb6c21`。Runner p02.1 归档 34612 字节，SHA-256 为 `8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad`，由 C 的回执、Q6 握手及 G1 文件回读交叉确认。本轮未构建、安装或执行该归档。
- 操作者在本轮明确确认原共用账户的协作窗口、节点本地存储、站点许可及本次固定只读核查。控制端另行静态重导入唯一 p10 库存，核对端点、普通账户、凭据引用与文件身份、三条端点公钥记录、完整信任绑定及隔离状态。台账中的操作者与本机令牌相符。GetBestInterfaceEx 与活动路由表均指向原 external-overlay 的非默认直达 EasyTier 接口。非交互登录初始化仍未核实。共用 UID 的权限位不能鉴别自然人。
- 只读打开原 SQLite，完整性检查通过。4 份计划、3 个 Run，逐行摘要与 G1 预存值一致。按原始记录复核 [A](p10-preflight.md)、[B](p10-file.md)、[C](p10-install.md)、[Q6](p10-handshake.md) 及 D/E/F 的 10、10、12 组请求和响应。提交、审批、意图、事件、两流与原 Attempt 绑定相符。原记录均保留。

| G1 材料 | 字节 | 核验身份 |
|---|---:|---|
| [residual.py](residual.py) | 7913 | 工作树等于起始 Git blob，ASCII、LF 含末行，SHA-256 `388c4b4f2cf254f613c7e2351c3f74dee7b47e376d104cb7764abaa380486730` |
| 完整命令 | 7952 | 固定解释器前缀及完整原文的 shlex.quote，SHA-256 `077a76cf886b4c49bc43657678591d161838445b2e388ea96419aa075763930b` |
| 原 stdin | 696 | 私有 review.json 的 input 字段、原 stdin.json 字节、由 A 账户、B/C 四项身份和 D/E/F 提交及事件独立重算的规范 JSON 三者相符。摘要也记录在本轮私有 dispatch.json |
| 实收 stdout | 2761 | 一行规范 ASCII JSON，含末尾 LF。原字节已排他保存、同步并回读，身份记入 G2 私有 review.json 的 g1_response |

## 实机观测

2026-12-17 **18:19:13.022–18:19:13.587 UTC**，单调计时 **557.9633 ms**，系统 OpenSSH 子进程 **1**，退出码 **0**，重试 **0**。`transport.bounded([*client_args(host), command], stdin, timeout=20, request_limit=1024)` 使用原端点、严格验钥、ConnectionAttempts=1、ConnectTimeout=5。实收数据通过 8192 字节上限、规范编码、字段和完整性校验，返回 `ok=true`、`stage=complete`，缺失项为空。

| 对象组 | 实际对象及文件内容 | 原监督者 | 原直接子进程 |
|---|---|---|---|
| B · 2 项 | 原目录及 134 字节 smoke.py，SHA-256 与 B 相同 | — | — |
| C · 2 项 | 原根目录及按内容寻址的 p02.1 归档，长度和摘要与 C 相同 | — | — |
| [D](p10-disconnect.md) · 4 项 | 目录、回执、stdout 19 B、stderr 20 B。SUCCEEDED，退出 0 | absent | absent |
| [E](p10-lost-ack.md) · 4 项 | 目录、回执、stdout 17 B、stderr 18 B。SUCCEEDED，退出 0 | absent | absent |
| [F](p10-cancel.md) · 5 项 | 目录、回执、stdout 15 B、stderr 0 B、空 cancel 标记。CANCELLED，等待结果 -15 | absent | absent |

每项的设备、inode、UID、含类型模式、链接数、大小、ctime_ns 与 mtime_ns 均已私存。17 个 inode 互异，目录 0700，文件 0600 且单硬链接。四个已登记 B/C 身份、原设备和账户均匹配。12 个文件均取得完整 SHA-256。每份回执的原提交和全部事件经独立摘要核对，两流与历史解码字节逐一相符。原 claim 只有格式可核，G1 首次固定包含 claim 的完整回执摘要。六项 absent 仅指当时原 PID 缺席。核查期间没有发信号或删除对象。

## 清理申请

申请在另一次明确批准后，原控制端使用最后 **1 次 SSH** 对上述 17 项逐项清理并在同一连接复核。原操作者和其他共用者需在执行窗口继续遵守不干预约定。绑定本申请的私有 **review.json SHA-256** 为 **`9f3e34c19d80b3527e8edf3b111c8e91330094ada3be0afff22b0406c7b8490c`**。命令、输入和实测清单均已在控制端排他保存并逐字节独立回读。此申请尚未执行。

| G2 材料 | 字节 | 绑定 |
|---|---:|---|
| G1 检查器 | 7913 | 沿用上表的完整原文和 SHA-256 |
| [cleanup.py](cleanup.py) | 7698 | SHA-256 `6c2db983e0324c995e46a3defe118aa1a28bd8da02e94c05b7cb16e8ef2822c2` |
| 固定系统解释器完整命令 | 16033 | SHA-256 `b047aa71c394b034622cfcb85c73cb9e4ddde4acef0c0015fc9765e93409b546`。包含以上两份源码及唯一 stdin 的摘要 |
| stdin.json | 4745 | 原 G1 请求、完整实收报告、17 个精确相对名称。命令在解析前验证原始字节摘要 |
| inventory.json | 3789 | 以实测相对名称索引的 17 条记录，含元数据和各文件摘要。其 SHA-256 与 stdin.json 的 SHA-256 分别固定在私有 review.json 的 artifacts 中 |

1. 复核原控制端、库存、账户、信任、路由和此次批准的材料。用原系统 OpenSSH 和相同 5 秒连接、20 秒客户端上限，零重试。命令或材料变化须重新评审。
2. 工具先重跑固定 G1 核查并严格比对整个报告。账户和 boot、全部名称、元数据、12 个文件摘要、回执和进程观测须一致。以不跟随链接的描述符固定所有对象，再从已打开的三个回执复查六个精确进程身份均缺席，才允许首次变更。
3. 顺序为 F、E、D 的文件和空目录，随后原归档、空 Runner 根、脚本、空测试目录。每次变更前复核剩余名称及持有的对象身份。逐文件 unlink、逐空目录 rmdir，逐步同步父目录。任何额外成员或身份变化即停。未使用通配符、递归删除或进程信号。
4. 响应区分已完成删除系统调用、同步阶段和同连接观察到的逐项残留。成功须核实 17 项全部缺失。部分失败保留原报告，连接中断时结果可能未知，不重发。描述符和逐项复验无法阻止同 UID 在最后一次检查与 unlink 之间替换名称，执行仍依赖协作窗口。

## P02 最终评审草案

维护者已接受 F 的单一直接子进程范围。D 首次恢复时已终结，保留其历史失败结论。D 与 E 的组合证据满足运行中恢复要求。下表供最终裁决。托管证据均来自既有 [49780017772 四项矩阵](hosted-839083e.md)，其中 Linux 测试用本机管道替代 SSH。本轮未调度 CI。

| 要求 / 用例 | p10 已观测 | 本机 Linux、合成或托管证据与边界 |
|---|---|---|
| R05 · Q04 | D 发起端退出后取得回执及完整双流，E 新控制进程观察到 RUNNING 并恢复终态 | Linux 真实子进程的 disconnect_reconnect_output_and_isolation，站点其他登录会话策略仍未知 |
| R04、R07 · Q05 | E 实际 submit 后本机丢弃确认，重复 apply 零 SSH，原 Attempt 只启动一次 | Linux concurrent_duplicate_and_conflict，合成 concurrent_apply_lost_ack_and_restart。E 没有注入真实网络中断 |
| R04、R07 · Q06 | D/F 的 accepted 与后续启动和退出可区分 | fault_windows 等本地故障注入覆盖建回执、启动及落盘窗口。无实机崩溃、断电或恰好一次保证 |
| R06、R19 · Q07 | F 一次独立批准取消，监督者发 SIGTERM，直接子进程等待结果 -15。G1 确认原身份缺席 | Linux 取消及自然退出竞态，合成 no_wrong_signal。p10 未制造 PID 复用，未验证任意进程树 |
| R05、R07 · Q08 | D/E/F 新控制进程按原 boot 校对 | synthetic_boot_and_disappearance 仅模拟 boot 改变，真实远端重启待另批 |
| R21、R23 · Q21 | 原计划审批和消费绑定，E 重复 apply 返回旧 Run | 本机及托管的过期、变更、并发与回滚测试。独立台账间没有全局去重 |
| R04、R23 · Q23 | 原账户、入口、解释器、Runner、提交身份及事件跨连接相符 | Linux 同 Attempt 异内容冲突、入口漂移及符号链接拒绝。快照、环境和模型版本不在本阶段范围 |
| R28 · Q27 | 三组事件和终态跨进程重读，G1 对完整事件、三份回执和六个流重新取证 | 本地重放、缺序、游标、前缀冲突及损坏块测试。完整可恢复日志同步仍未验证 |

[本地测试映射](README.md)和[托管运行](hosted-839083e.md)列出各层具体命令和结果。最终限定范围拟为原 p10 协作共用 UID、节点本地存储、单控制端、既有 CPU 入口和单个直接子进程。保留同 UID 对抗隔离、硬资源配额、完整日志续传、可选外部进程接管 Q28 和受管 EasyTier 实际执行等缺口。

| 待维护者裁决的文件 | 拟采纳的限定表述 |
|---|---|
| [需求](../../01-requirements.md) | R04–R07、R21、R23、R28 是已接受的需求基线，补本表的 P02 实测范围。R27 保留可选 |
| [路线图](../../05-roadmap.md) | 更新仅记载本地实施授权的进度段，链接 p10 分步证据及清理结果。保留 P03 的独立门槛 |
| [架构](../../02-architecture.md) | 若维护者接受，将已有入口候选的适用范围限定到上述单节点模型。源码冻结和调度仍属后续阶段 |
| [协议](../../03-protocol.md) | “获准 SSH CPU 实测待补”已过时。最终评审仅裁决 p02.1 实测操作、编码和证据边界，v0 展望另列 |
| [验证方案](../../06-qualification.md) | 将“T3 未验证”更新为上表的 D/E/F 实测，保留真实重启、完整续传和 Q28 空缺。“Initial verification”属于初始化历史 |
| [ADR-0012](../../adr/0012-existing-run.md) 及 [ADR 索引](../../adr/README.md) | 最终决定须明确协作、存储、直接子进程和未知提交语义。当前状态仍为 proposed，个人 UID 未在本次 p10 验证 |

## 本机验证与提交范围

- Windows 原开发解释器执行 `-I -B -m pytest -q --tb=short -rs`，460 项及 41 个子测试通过，49 项跳过，用时 39.60 秒。Ruff lint 通过，146 个文件格式通过。mypy 严格 Windows 与 Linux 目标各 32 个源文件通过。
- WSL Ubuntu 24.04 普通用户，`/usr/bin/python3.12 -I -S -B -m unittest discover -s tests -p test_residual.py -v` 通过 7 项，0.690 秒。相同命令改用 `test_cleanup.py` 后通过 10 项，1.134 秒。全流程使用本机临时 HOME 和合成输入，实际经 /bin/sh 传递固定命令，核验成功删除、同连接残留、材料变化、链接、进程冲突、中途干预及部分失败。[G2 测试](../../../tests/test_cleanup.py)
- G2 夹具首轮 8 项中有 1 项在建样本阶段失败。旧快照辅助函数枚举目录后将 atime 纳入比较。新夹具改用 G1 实际报告的字段，避免枚举动作影响断言。G1 检查器原文未改动。
- [索引与文档检查](../P01/gb-verification.md)通过，覆盖 161 个文件、31 个需求、32 个用例和 21 个固定版本。生产差异检查和 `git diff --check` 均退出 0。
- 本次变更限 FILES.md、docs/status.md、P02 证据目录内的 README.md、gates.md、p10-residual.md、cleanup.py，以及 tests/test_cleanup.py。协议 v1、ADR-0012 和阶段验收待最终评审。
