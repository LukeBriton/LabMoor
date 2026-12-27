# 项目台账

| 阶段 | 状态 | 依据与下一步 |
|---|---|---|
| P00 | accepted | [维护者验收](evidence/P00/acceptance.md)，含 [P00-Q](evidence/P00/p00-q.md) |
| P01 Core | accepted | [维护者验收](evidence/P01/acceptance.md)限于已验证的 0f4b712 范围。A2 可另批 |
| P01-N · Gate B | accepted in scope | 维护者接受[受信覆盖网实测](evidence/P01/trusted-overlay.md)的单次 Windows 提升模式 p10 系统巡检及清理。保留[首次未解释的系统路由差异](evidence/P01/gate-b-operation.md)及[独立路由诊断](evidence/P01/route-diagnostics.md) |
| P01-N-I · 生产 CLI 集成 | accepted in scope | [维护者限定验收](evidence/P01/integration-acceptance.md)。fd78e48 [四项托管验证](evidence/P01/integration-qualification.md)通过。p10 一次撤销、两次独立巡检、清理及离线核验通过。范围见 [ADR-0011](adr/0011-managed-integration.md) |
| P01 | closed | 2026-12-16 按当前已验证的产品范围关闭。保留 [p9 NVIDIA 故障](evidence/P01/nvidia-incident.md)及首次 Windows 路由差异。每次真实操作仍须独立授权 |
| P02 | accepted and closed in scope | 2026-12-17 UTC [维护者限定验收](evidence/P02/acceptance.md)。原 Windows 控制端、p10 协作共享 UID、节点本地存储、既有覆盖网、CPU 直接子进程。D 仍未通过，D 与 E 合并满足运行中恢复，F 在直接子进程范围通过。[G1 核查](evidence/P02/p10-residual.md)及 [G2 清理](evidence/P02/gates.md)完成，SSH 38/38，17 项均已移除。[协议 v1](03-protocol.md) 限定冻结，[ADR-0012](adr/0012-existing-run.md) 按实测范围通过 |
| P03 | accepted and closed in scope | 2026-12-18 UTC [限定验收矩阵](evidence/P03/acceptance.md)经维护者批准。保留[Q2 失败与 Q3 修正](evidence/P03/q3.md)。[Q4 复验](evidence/P03/q4.md)、[A/B 与控制端关机恢复](evidence/P03/field-matrix.md)通过。[清点](evidence/P03/inspection.md)及[清理](evidence/P03/closeout.md)完成，33 项均缺位，SSH 32/32。[ADR-0013](adr/0013-snapshot-workflow.md) 限定通过，[协议 v2](evidence/P03/protocol-v2.md) 限定冻结 |
| P04 Core | accepted and closed in scope | [维护者限定验收](evidence/P04/acceptance.md)与 [ADR-0014](adr/0014-local-environments.md) 限 `be380e7` 的本机外部关联、可信 CPU 检查、受限离线构建与同机复建、逻辑资源映射和证据边界 |
| P04 Field · 原严格策略 | blocked | [Batch V](evidence/P04/batch-v.md) 物理基目录 `other_write`，累计 SSH 5 次，无剩余许可。本轮既有前缀的协作模式另列 |
| P04 Advanced | deferred | 通用 Conda 复建、完整模型复现与 E4 仍未验证 |
| P05-A | accepted in scope | [Batch II](evidence/P05/batch-ii.md)，`d7bccac` 四格通过，[ADR-0015](adr/0015-local-queue.md) 限本地规划、不可变队列和协作预留 |
| P05-B Local | accepted in scope | [Batch III](evidence/P05/batch-iii.md)，`713f531` 四格通过。[ADR-0016](adr/0016-queue-execution.md) 限受控 CPU 夹具、台账衔接、独立批准与恢复 |
| P05-C | accepted in scope | [维护者裁决](evidence/P05/acceptance-c.md)与 [ADR-0017](adr/0017-queue-cpu.md) 限 `b35d804` 单节点生产 CPU，首份回执仅 accepted，校对原 Attempt 后确认成功。SSH 17/19，16 项均缺位，无后续许可。P05 仍开放 |
| P05-D | accepted in scope | 维护者接受 `06e28ac` [本机与托管四格](evidence/P05/batch-v.md)及 [ADR-0018](adr/0018-placement.md) 已验证的放置修订，未包含现场多机执行 |
| Research Pilot · P04 Field / P05-D Field / P05-E | accepted in scope | [维护者限定验收](evidence/P06/pilot-acceptance.md)，[独立 v3 原则批准](adr/0019-execution-modes.md)，[ADR-0020](adr/0020-research-pilot.md) 限[已验证的协作前缀、双候选放置和短单卡任务](evidence/P05/research-pilot.md)。P05 开放 |
| P06 · 现有工作台 | accepted in scope | [维护者限定验收](evidence/P06/pilot-acceptance.md)，[浏览器提交、重开、续读和需求映射](evidence/P06/research-workbench.md)，[版本核验与限制](evidence/P06/qualification.md)，[操作手册](23-research-workbench.md)。仅受信单控制端 |
| P05 / P06 · 日常管理增量 | candidate | [范围与复核](evidence/P06/sprint-20261219.md)。本地冻结草稿、队列、同步、配置、版本管理、实际分类头 CPU 验证与分段检查点 |
| P07 · 本机接口 | candidate | [静态摘要和限时共享](24-local-agent.md)与[受托试验](25-reviewed-studies.md)独立授权。本机 Codex 客户端经 MCP 操作四项真实合成 CPU 任务，未调用外部模型 |
| P08–P09 · 本机合成模式 | candidate-released（本机） | [dev7](evidence/P09/dev7.md)、[dev8](evidence/P09/dev8.md)、[dev9](evidence/P09/dev9.md)、[dev10](evidence/P09/dev10.md)、[dev11](evidence/P09/dev11.md)、[dev12](evidence/P09/dev12.md)、[dev13](evidence/P09/dev13.md)、[dev14](evidence/P09/dev14.md)、[dev15](evidence/P09/dev15.md)、[dev16](evidence/P09/dev16.md)已交付。dev16 新增[版本化参数模板](35-grid-templates.md)，已验证[升级与回退](26-version-coexistence.md#回退到旧版本)，保留[送审、拒绝与撤回批准](34-plan-review.md)，保留[按步比较](33-measurement-comparison.md)，保留[单份报告授权和分页](adr/0067-frozen-report-access.md)，支持[维护窗口](adr/0066-local-maintenance-center.md)，保留[指标文件](32-local-measurements.md)断点接收与逐行核验，保留[独立续算](29-local-experiment.md)、[历史报告](31-controller-reports.md)、[离线备份和恢复](30-controller-backup.md)。见[启动指南](27-local-controller.md)和[本轮证据](evidence/P08/journal.md)。仅本机安装包通过验证，未切换生产、上传发行资产或变更许可 |
| P08–P09 · dev17 | candidate-released（本机） | [安装与复验](evidence/P09/dev17.md)。与 dev16 同为 8008。[筛选与复验](36-report-screening.md)、[Trainer 历史](37-trainer-history.md)和同环境可重建离线包。现场只读核对与未核销预留见[本轮日志](evidence/P08/journal.md)，未运行现场合成任务 |
| P08–P09 · dev18 | candidate-released（本机） | [安装与复验](evidence/P09/dev18.md)。[观察一份已入队计划](38-plan-watch.md)与单指标限时授权。8009，旧根经[停机备份](30-controller-backup.md)恢复到新目录。离线手册不依赖脚本 |
| P08–P09 · dev34 | implemented（本机候选） | [资源上限](54-resource-directories.md#调整资源上限)覆盖研究作业、目录、本机并发、搜索、MCP 额度和高负载共享。保留旧归档，新增 research-3.5。无现场部署或 GPU 实测 |
| P08–P09 · dev28 | implemented（待安装验证） | [复核已保存的研究报告](48-research-report-library.md)。在原研究根查阅历史目录、曲线和原行，文件变更后停止展示 |
| P08–P09 · dev27 | candidate-released（本机） | [安装与复验](evidence/P09/dev27.md)。 [先按验证集选步](47-validation-selection.md)。在原训练分段按验证指标选点，同步核对同一步的测试值和配对差值，不执行训练或补齐缺失测试数据 |
| P08–P09 · dev26 | candidate-released（本机） | [安装与复验](evidence/P09/dev26.md)。 [TensorBoard 标量核验](46-tensorboard-scalars.md)。本机 CPU 工作台和离线 CLI 支持一个已停止写入的事件文件，检查标签和来源，生成数值后单独批准导入 |
| P08–P09 · dev25 | candidate-released（本机） | [安装与复验](evidence/P09/dev25.md)。 [研究参数矩阵](45-research-matrix.md)。冻结的离线草稿可展开两档参数与 2–8 个 seed 或 fold，不自动分配资源或提交实验 |
| P08–P09 · dev24 | candidate-released（本机） | [安装与复验](evidence/P09/dev24.md)。 [日志预检和 Lightning 转换](44-file-preview.md)。合成根 8011，预检不落库，单独批准后才登记，来源索引另存 |
| P08–P09 · dev23 | candidate-released（本机） | [安装与复验](evidence/P09/dev23.md)。 [单次搜索观察](43-race-observation.md)。合成根 8011，按搜索 ID 和方案摘要限时授予三项只读工具。旧研究根 v1 不迁移 |
| P08–P09 · dev22 | candidate-released（本机） | [安装与复验](evidence/P09/dev22.md)。 [研究文件核对](42-transfer-review.md)、[浏览器回访](adr/0081-revisit.md)。与 dev21 同为 8010。研究台账 v1 不迁移，未切换现有服务 |
| P08–P09 · dev21 | candidate-released（本机） | [安装与复验](evidence/P09/dev21.md)。[分轮搜索](41-bounded-racing.md)与[恢复](30-controller-backup.md)。合成根 8010，旧结构只停机恢复到新根。旧 MCP 角色不增加权限 |
| P08–P09 · dev20 | candidate-released（本机） | [安装与验证](evidence/P09/dev20.md)。 [共同种子或折号比较](40-measurement-cohorts.md)与[可选浏览器回访](adr/0079-browser-return.md)，两种工作台均支持。合成根 8009，研究根结构不变 |
| P08–P09 · dev19 | candidate-released（本机） | [安装与复验](evidence/P09/dev19.md)。 [离线核对](39-research-recovery.md)限原研究根操作员。核对旧记录和提交调用，拒绝矛盾的未发送释放。合成根沿用 8009，见[开发记录](evidence/P08/journal.md) |
| 本机版本共存与研究工作流 | candidate | 原基线为 dev1，实际使用版本以各控制器为准。[dev2 与 dev3 记录](evidence/P06/coexistence.md)含共存、项目登记筛选和跨项目预留明细。dev3 源码为 `124c0f0`。[共存说明](26-version-coexistence.md)列明边界。已支持保留历史报告和受限跨登记比较。旧报告格式和研究控制根独立于本机合成模式 |
| P05 · 按设备与核数准入 | candidate | dev4 `33bdb39` 取消试点单机、全局 GPU 数量和长任务累计限制。原 3.1 可按卡并发，超过两核需 3.2。[本地验证](evidence/P06/coexistence.md#dev4-按可用容量调度)与[升级边界](23-research-workbench.md#多核与多项单卡实验)。未升级生产安装，真实多卡并行与现场多核仍待另行验证 |
| P05 · 同卡预算与可选时限 | candidate | dev5 `fcdfc51` 配合 research-3.3 使用剩余显存和同卡预算，普通任务默认不限时。无可共用预留时启动利用率上限 80%，与本控制器已确认运行的任务共用时为 100%。[本地验证与限制](evidence/P06/coexistence.md#dev5-同卡显存预算与可选时限)及[操作说明](23-research-workbench.md#多核与多项单卡实验)。没有变更既有安装或部署，现场 GPU 共用和长时训练未验证 |
| P05 · 重接入、同机双卡与训练追踪 | candidate | dev6 本地开发快照。新增原节点重启变化的只读诊断和独立重接入流程，research-3.4 支持单进程双卡，工作台与 CLI 可读取运行日志中的时间、进度与评测指标。[操作步骤](23-research-workbench.md#训练追踪)和[本地检查](evidence/P05/training.md)。未切换现用安装，未进行远端重接入或真实双卡训练 |
| P05 · 节点存储预算 | candidate | [ADR-0047](adr/0047-storage-budget.md) 提议本机默认 100 GiB，按节点调整，按终态证据和另批的留存核算更新占用。[操作步骤](23-research-workbench.md#节点存储预算)、[本地检查](evidence/P05/storage-budget.md)、[重启后的别名核算](evidence/P05/storage-identity.md)与[离线查看占用构成](evidence/P05/storage-breakdown.md)。未切换现用控制端或更改站点配额 |
| P05 · 留存核算范围 | candidate | [ADR-0054](adr/0054-measurement-scope.md) 将当前关联部署的核算范围和节点总费用分开，离线显示在途、次数与阻断原因。[兼容性与边界检查](evidence/P05/measurement-scope.md)。未对现场发起测量 |
| P05 · 长期实验的计划核算 | candidate | 在同一次评估内从已核验的历史同时计算存储与计算预留。[读取次数和回归结果](evidence/P05/plan-replay.md)。各次审批和发送复核仍独立读取 |
| P05 · 本机核销证据 | candidate | 已有[显卡准入拒绝](evidence/P05/submit-refusal.md)和[握手中断](evidence/P05/handshake-absence.md)两份历史验证记录。[本轮离线复核](evidence/P05/reconciliation-evidence.md)覆盖状态调用、核销凭据、重新准入和工作台提示。未在现用控制端办理新核销 |

**2026-12-26 本机复核**　[备份前检查](evidence/P05/offline-settlement.md)覆盖关闭许可和原调用，保留原始传输的独立保管要求。下列早期现场数字仅适用于记录日期。

**2026-12-19 UTC 现场快照**　[原通道复核](evidence/P05/connection-recheck.md)、
[分类头验证](evidence/P05/classifier-head-field.md)、[受托实验和目录核验](evidence/P05/study-field.md)。
本轮含追加授权共 90 次 SSH 发起，86 次传输成功。3 次超时及 1 次本机客户端
异常均保留独立核对证据。三台系统巡检恢复，两台原部署通过，另一台启动和存储身份
改变，保留历史记录并阻止恢复。4 个环境和 3 个登记目录已核对。原控制器共 17 条
Run，15 成功、1 历史失败、1 未发送。无在途任务。48 份完整文件共 71,397 字节，
两份旧检查点仅有索引。全部临时现场和受托权限关闭。新操作须按当前状态另审。

继续私有开发。[ADR 裁决](adr/README.md)按范围生效。
