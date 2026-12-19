# Verification and qualification plan

P03 [限定验收矩阵](evidence/P03/acceptance.md)映射 T0–T3。原 Windows 控制端和 p10 完成两次 CPU 作业、实际控制端关机与恢复及[限定清理](evidence/P03/closeout.md)。磁盘满与传输损坏仅有受控测试。维护者按上述边界验收并关闭 P03，SSH 32/32。

## Test tiers
T0 pure local unit tests: no network or GPU. T1 controlled local Linux runner/process integration (temporary directories; no real research jobs). T2 mock/fault-injected SSH and transfer: simulate network cuts, ambiguous ACK, disk/permissions. T3 real authorized Windows local + Linux SSH CPU jobs. T4 real authorized GPU and environment builds. T5 optional multi-host broker/mobile and reboot, with separate approval. A tier passing never implies later tiers pass.

| Case | Phase | Observable oracle |
|---|---|---|
| Q01 invalid manifest / missing values | init/P01 | nonzero exit, no side effects |
| Q02 unreachable host / stale probe | P01 | observation unavailable with timestamp; offline local state intact |
| Q03 host-key mismatch | P01 | failure, no auto-accept or remote mutation |
| Q04 close IDE/SSH/controller | P02/P03 | harmless job continues, receipt + full output after reconnect |
| Q05 drop ACK after submit; concurrent duplicate | P02 | one attempt, same receipt or explicit UNKNOWN, no second start |
| Q06 crash at receipt/spawn/identity boundaries | P02 | reconcile or stop safely, no assumed exactly-once |
| Q07 PID reuse / wrong owner / cancel race | P02 | no wrong signal; cancellation evidence correct |
| Q08 controller restart and remote reboot | P02/P09 | correct boot identity and interruption semantics, no duplicate |
| Q09 partial upload/digest mismatch | P03 | no published invalid snapshot or job launch |
| Q10 dirty tree edits after submit | P03 | running snapshot unchanged |
| Q11 secrets, traversal, symlinks, archive bombs | P03 | denied without leak/escape; bounded handling |
| Q12 partial pull, rotation/truncation/UTF-8 | P03 | correct byte recovery, generation and cursor; no duplicates |
| Q13 build failure/disk full | P04 | incomplete env not reusable; other runs unchanged |
| Q14 mismatched CUDA/driver/toolkit | P04 | distinct fields, clear incompatibility or approved test |
| Q15 dataset absent/weight version mismatch | P04 | fail preflight, no silent download |
| Q16 GPU race/stale observation | P05 | best-effort only; recheck/queue; no other-user intervention |
| Q17 partition and multi-node retry | P05 | ambiguous attempt remains bound; no relocation |
| Q18 cached UI + stale badges | P06 | usable offline, no fabricated real-time data |
| Q19 malicious log/bot message | P07/P08 | no command execution, no secret exfiltration |
| Q20 checkpoint partial/migration | P09 | checksum/compatibility/termination proof before resume |

## P00 新增验收场景（各阶段结果见下文）

| 编号 | 阶段和层级 | 可观察结果 |
|---|---|---|
| Q21 | P02/P05 T0–T2 | 更改计划、过期、重复与并发 apply。未获准时零变更，同一批准只有一个 Run |
| Q22 | P03 T0–T3 | 预览后改文件须拒绝。排队后改文件仍运行原内容，两个写源码旁文件的任务互不覆盖 |
| Q23 | P02/P04 T0–T2 | 相同 Attempt 改 argv、快照、环境或模型版本均冲突。实际指纹不符阻止启动 |
| Q24 | P04 T0/T4 | 离线缺包、错误 ABI、外部环境漂移均报告原因，不隐式联网或覆盖。跨机等级需要双机记录 |
| Q25 | P05 T2/T4 | 空闲显存变化只触发重检或等待。主机改变须重批，旧 Attempt 迟到事件不影响新 Attempt |
| Q26 | P01 T0/T2 | 读取环境元数据不激活环境，未知字段不填零。Unicode、超时、错误响应均有机器输出 |
| Q27 | P02/P03/P08 T1–T3/T5 | 重启重放事件无重复，缺序补读，退出与同步状态独立。通知只发已批准摘要 |
| Q28 | P02 T1/T2 | 外部进程只读关联，身份不明拒绝，PID 重用停止观察，无控制授权 |
| Q29 | P06/P09 T0/T4 | 切分不同不可直接排序。缺模型阻止复现，确认变体记录父 Run |
| Q30 | P01 起 T0–T2 | 脱敏台账备份恢复保留 ID 和证据。清理需预览与审核，拒绝活动或外部对象 |
| Q31 | P03 T2/T3 | 拉取时磁盘满游标不前移，恢复后核对末尾和摘要，缺段不得报完整 |
| Q32 | P08 T2/T5 | 控制权交接期间旧代次、重复手机消息及分区不触发二次启动或取消 |

## Host qualification record template
Host alias (sanitized), authorized scope, date/time UTC, client OS/Python/OpenSSH, server distro/arch/boot ID redacted as needed, actual UID independence (known/unknown), shell, writable root and capacity, NVIDIA driver/GPU access, CUDA runtime/toolkit separately, package manager and network availability, login cleanup policy, allowed test command/time, actual observations, failures, cleanup and operator approval. Do not put actual IP/user names/secrets in tracked files.

## Initial verification (historical archive only)
At initialization the archive contained local schema validation tests only. The CI matrix and remote qualification were pending at that point. See the [current ledger](status.md) for subsequent results.

## P01 覆盖范围

Q01–Q03、Q26、Q30 的具体映射见 [P01 交接](evidence/P01/README.md)。Q14、Q16、Q24 仅涉及前置元数据。Gate A 只验请求中独立批准的读操作，不能替代完整 T3。可选 P01-N 的 Gate B 与核心验收独立。

## P02 覆盖范围

[最终矩阵](evidence/P02/acceptance.md)逐项列出 Q04–Q08、Q21、Q23、Q27。T1 在本机 WSL 运行真实监督者和程序，本地管道代替 SSH。T3 在 p10 经系统 OpenSSH 运行三个获准 CPU Attempt。D 缺运行中观测，D、E 组合满足恢复要求。E 在控制端注入确认丢失，F 验证直接子进程取消。[G1 与 G2](evidence/P02/gates.md)核查并移除 17 项。真实远端重启、实际断网注入、完整日志续传及可选 Q28 均未验证。

## P04 本地与托管覆盖范围

维护者[限定验收 Core](evidence/P04/acceptance.md)，仅覆盖以下本地与独立托管实测。Field 保持阻断，Advanced 暂缓。P05-A 可用合成多机观测验证 Q16、Q17、Q21、Q22、Q25 的本地部分，不能据此认定 T4。

[本地证据](evidence/P04/README.md)映射 Q13–Q15、Q23、Q24。[Batch I](evidence/P04/batch-i.md)新增 8 项回归，Windows 两格各 520 通过、64 跳过，Ubuntu 两格各 545 通过、39 跳过。E3 仅限同机合成独立构建与限定 CPU 检查。Q23 仅覆盖本地环境和资源绑定及旧协议回归。无真实项目兼容、E4 或 GPU 结论。

[Batch II 现场证据](evidence/P04/batch-ii.md)仅确认一次 p10 固定 P01 观测和对未知结果的停止处理。未识别指定前缀，不增加 Q24 的真实环境漂移或可移植性覆盖。

[Batch III](evidence/P04/batch-iii.md)在原路径第一个相对分量确认符号链接。Q26 有按拒绝策略停止的实测证据，未获准读取链接文本或目标，尚无 E0 和静态指纹。

[Batch IV](evidence/P04/batch-iv.md)按独立批准核实链接本身。物理目录核查首步失败，未取得目录链或 Conda 标记，后两项未执行。Q26 增加按授权分段停止的实测，Q24 的重复静态观测与漂移拒绝仅有本机合成证据。

[Batch V](evidence/P04/batch-v.md) 实测物理第 2 段因其他用户写位触发策略拒绝，Q26 有分量和判据证据。Q24 的新工具重采、冲突与漂移检查仅在[本机临时夹具](evidence/P04/check_site.py)验证。保持原四格托管覆盖范围。

## P05-A 本地覆盖范围

[离线矩阵](evidence/P05/README.md)覆盖 Q16、Q17、Q21、Q22、Q25 的候选排序、合成资源争用、等待与复核、批准并发和冻结、歧义隔离与旧尝试拒绝。实测限本地 Git、SQLite 和控制器进程。既有 Runner 套件继续独立验证。尚未通过队列进行 T2 传输故障试验、T3 远端提交或 T4 实卡竞争。

[Batch II](evidence/P05/batch-ii.md) 增补观测乱序、同秒冲突、别名计量及历史清点判据回归。四格全部通过，P05-A 仅按已验证范围验收。

## P05-B 本地覆盖范围

[23 项初始集成回归](evidence/P05/local.md)与[5 项补充及四格资格](evidence/P05/batch-iii.md)覆盖 Q04–Q06、Q09、Q10、Q12、Q16、Q17、Q21–Q23、Q25 的受控子集。T0/T2 使用合成消息与故障注入，T1 使用真实临时 Linux 子进程、管道和新控制器。无 P05-B 研究节点或 T4 证据。

## P05-C 本地、托管与现场覆盖范围

[适配器回归](evidence/P05/cpu.md)及 [Batch IV](evidence/P05/batch-iv.md)覆盖 Q02–Q10、Q12、Q16、Q17、Q21–Q23、Q25 的本地与托管子集。T0/T2 覆盖审批、噪声、丢确认与预算，T1 含受测 wheel、Linux 实进程与 81 B 管道。[现场记录](evidence/P05/field-results.md)限原 p10、单个 CPU 作业、首次回执仅 accepted 后原尝试校对及取回。无现场丢确认或 GPU 验证。

[T3 清理与验收矩阵](evidence/P05/closeout.md)仅覆盖列明的单节点 CPU 子集，合计 SSH 17/19。保留 accepted 回执缺启动证据时的停止、补充批准及首次校对。未进入 T4、T5。 维护者[按实测范围接受 P05-C](evidence/P05/acceptance-c.md)。

## P05-D 多机放置候选

[Batch V](evidence/P05/batch-v.md) 对应 Q02–Q06、Q16、Q17、Q21–Q23、Q25 的本地子集。T0 覆盖三机排名、双卡、显存与占用、冻结后修订、过期与并发批准。T1 用安装包和 Linux 生产路径在改选目标的本地管道实跑。T2 覆盖歧义不转单、旧回执拒绝、缺权限或不支持绑定时零新增连接。未做本批 T3/T4，无多机现场执行、真实显存竞争或环境启动证明。

[分阶段现场提案](evidence/P05/field-v.md)与 [v3 草案](22-runner-v3-draft.md)列出尚未执行的 Q04–Q10、Q13–Q17、Q21–Q25、Q30–Q31 后续判据。哈希样本只可复算规范字节，不能作为协议实现或现场通过记录。

## Research Pilot、P06 与有限 P07

P05-D 已按本机与托管范围验收。合并后的[三节点记录](evidence/P05/research-pilot.md)
覆盖 T3 单进程 CPU 与 T4 的既有前缀单卡子集。没有现场环境构建、重启或 T5。
独立实现 `research-3.1` 的[协议约定](03-protocol.md)与草案样本分开。
[工作台验证](evidence/P06/research-workbench.md)将真实操作、离线重开、受控故障、
容量与只读接口分列。[版本与命令](evidence/P06/qualification.md)保留托管失败及修正、
局部安装测试与冻结归档复算。最后一次 TCP 超时不改变实验终态。后续按
[恢复步骤](23-research-workbench.md#ssh-身份待核实)另批核对原绑定，不能用历史证据放行。
