# Architectural decision records

依据 [P00 验收](../evidence/P00/acceptance.md)。已接受的决策变更须另作记录。

| ADR | 状态 | 生效范围 |
|---|---|---|
| [0001](0001-local-first.md) | accepted | 本地优先、单一写者 |
| [0002](0002-stack.md) | accepted in part | 本地 Python、打包和依赖政策 |
| [0003](0003-runner-transport.md) | accepted in part | P01 系统 OpenSSH 巡检与 P02 固定入口、结构化帧及单次监督。文件传输及替代后端待定 |
| [0004](0004-license.md) | proposed | 保持私有，未选公开许可 |
| [0005](0005-language.md) | accepted | 开发与文档语言 |
| [0006](0006-plan-and-identity.md) | accepted in part | P00 计划和身份原则，P02 已有入口摘要、原子消费和原 Attempt 校对 |
| [0007](0007-connectivity.md) | proposed | 接入分层和可替换连接端点的实现边界 |
| [0008](0008-managed-easytier.md) | accepted in part | 限已验证的一次 Windows 单目标系统巡检架构 |
| [0009](0009-managed-windows-policy.md) | accepted in part | 普通权限优先，Gate B 限单次已提升控制端实测，逐次另批 |
| [0010](0010-route-evidence.md) | accepted in part | 诊断及巡检独立，受信覆盖网一次两跳无地址中继实测 |
| [0011](0011-managed-integration.md) | accepted in scope | P01-N-I 限实测的 Windows 已提升控制端、固定网络、交互审批与撤销、两次 CLI 巡检及独立缓存 |
| [0012](0012-existing-run.md) | accepted in scope | 原控制端与 p10，协作共享 UID、节点本地存储、已有 CPU 入口、直接子进程、台账及回执。个人 UID 未实测 |
| [0013](0013-snapshot-workflow.md) | accepted in scope | P03 单节点快照、独立协议 2 和按 Attempt 核验输入及回收。限 p10 单写者与顺序 CPU 作业，协议 2 限定冻结 |
| [0014](0014-local-environments.md) | accepted in scope | [P04 Core](../evidence/P04/acceptance.md) 本地已验证能力。Field 受阻，Advanced 另审 |
| [0015](0015-local-queue.md) | accepted in scope | [P05-A 限定验收](../evidence/P05/batch-ii.md)，仅离线选择、不可变队列与本机协作预留 |
| [0016](0016-queue-execution.md) | accepted in scope | [受控 CPU 夹具](../evidence/P05/batch-iii.md)、台账衔接、意图和恢复 |
| [0017](0017-queue-cpu.md) | accepted in scope | 单控制端、协作共享账户、[单节点生产 CPU](../evidence/P05/acceptance-c.md) |
| [0018](0018-placement.md) | accepted in scope | P05-D 本机与托管显式修订、重批与占用 |
| [0019](0019-execution-modes.md) | approved in principle | 单独版本的执行器，按 0020 修订，未冻结 |
| [0020](0020-research-pilot.md) | accepted in scope | 限原试点已验证的协作前缀、放置、执行与本机工作台，一次性权限已结束 |
| [0021](0021-local-agent-briefs.md) | candidate | P07 限时、本机、只读的脱敏实验摘要 |
| [0022](0022-local-tensorboard.md) | candidate | 仅从已核验的本机报告导出 TensorBoard 标量 |
| [0023](0023-research-connectivity.md) | candidate | 本机连接依赖与故障时间，第二条实机路径另审 |
| [0024](0024-offline-input-review.md) | proposed | P06 断线时的本机登记与原实验输入核对，静态观测另列 |
| [0025](0025-local-research-management.md) | proposed | 仅本机的草稿、整理与同步视图，显式重新评估 |
| [0026](0026-selected-object-transfer.md) | proposed | 已封存对象的分段取回、本机续传与发布 |
| [0027](0027-research-source-preparation.md) | proposed | 本机选源、Git 核对与分类头验证 |
| [0028](0028-scoped-local-mcp.md) | proposed | P07 本机 stdio 的按对象共享、撤销和独立审批 |
| [0029](0029-recovery-evidence.md) | proposed | 系统巡检、硬件、研究传输与原部署回执的分层诊断 |
| [0030](0030-recovery-routes.md) | proposed | 原部署的独立 SSH 路线登记与一次只读恢复 |
| [0031](0031-local-upgrade.md) | proposed | 版本隔离、控制器绑定和只读备份核验 |
| [0032](0032-input-review.md) | proposed | 输入清单与候选节点条件的本机核对 |
| [0033](0033-queue-window.md) | proposed | 全队列筛选和分页 |
| [0034](0034-checkpoint-source-digest.md) | proposed | 同一 Attempt 生成方摘要与检查点副本比对 |
| [0035](0035-sync-selection.md) | proposed | 按 Run 筛选和有限多文件取回 |
| [0036](0036-known-deployment-drift.md) | proposed | 已证实部署身份变化的本机拦截 |
| [0037](0037-reviewed-study.md) | proposed | 操作员精确授权的串行 CPU 对照、核对、分析和撤销 |
| [0038](0038-process-context.md) | proposed | 单个获准进程的即时目录关系 |
| [0039](0039-resource-book.md) | proposed | 本机资源用途、版本、身份基线及真实使用关联 |
| [0040](0040-controller-coexistence.md) | proposed | 并列版本、控制器写入前检查和兼容性发现 |
| [0041](0041-project-registration.md) | proposed | 项目登记历史、跨项目查看与共享准备边界 |
| [0042](0042-resource-capacity.md) | proposed | 按物理卡并行、节点 CPU 余量和原部署恢复 |
| [0043](0043-research-runtime.md) | proposed | 按显存预算共用物理卡、可选运行时限和原部署恢复 |
| [0044](0044-node-readmission.md) | proposed | 重启身份变化后的离线诊断、站点复核与独立部署 |
| [0045](0045-dual-gpu.md) | proposed | 同机双卡放置、逐卡复核和单进程训练 |
| [0046](0046-training-progress.md) | proposed | 实验说明、数据集标签和运行中训练追踪 |
| [0047](0047-storage-budget.md) | proposed | 研究节点的存储预算、终态核算和留存证据 |
| [0048](0048-submit-refusal.md) | proposed | 从原提交的准入拒绝回包核对未决预留 |
| [0049](0049-handshake-absence.md) | proposed | 原提交握手失败、批准过期与原站点未受理的联合核验 |
| [0050](0050-reconciliation-evidence.md) | proposed | 核销前后复核完整状态查询、撤销时序和原始证据 |
| [0051](0051-offline-settlement.md) | proposed | 导出恢复记录前复核本机许可、调用及关闭审计 |
| [0052](0052-storage-identity.md) | proposed | 重启及别名变更后统一核算旧部署和存储上限 |
| [0053](0053-storage-breakdown.md) | proposed | 离线查看节点存储上限的来源、占用构成和基础缺口 |
| [0054](0054-measurement-scope.md) | proposed | 区分当前部署的核算范围与节点总占用，兼容旧统计 |
| [0055](0055-local-controller.md) | proposed | 独立本机根、唯一写者与持久合成研究任务 |
| [0056](0056-historical-report.md) | proposed | 补同步后的历史快照与导出 |
| [0057](0057-candidate-install.md) | proposed | 独立试用包、安装绑定和本机发行范围 |
| [0058](0058-registration-comparison.md) | proposed | 同名项目登记、比较可比性和历史报告 v3 |
| [0059](0059-offline-maintenance.md) | proposed | 本机控制器的离线恢复、独立续算与可复核报告 |
| [0060](0060-storage-numbers.md) | proposed | 超出 JavaScript 安全整数范围的研究存储及传输字节 |
| [0061](0061-local-executor.md) | proposed | 单项本机计算的直接子进程、校验与退出证据 |
| [0062](0062-controller-scheduling.md) | proposed | 逐项暂缓、调整优先级和公平领取，合成根 8003 |
| [0063](0063-paired-report.md) | proposed | 封存报告内两档学习率的按种子配对与排除依据 |
| [0064](0064-approved-plan-grant.md) | proposed | 读取一项登记项目并只提交一次指定的审批，合成根 8004 |
| [0065](0065-local-measurements.md) | proposed | 本机 CSV 与 JSONL 资料、恢复、来源和曲线，只供操作员，8005 |
| [0066](0066-local-maintenance-center.md) | proposed | 绑定合成根的桌面维护、同构建控制和停机备份预演，复用 8005 |
| [0067](0067-frozen-report-access.md) | proposed | 单份封存报告的只读数值授权、MCP 工具、授权分页及凭据回滚，8006 |
| [0068](0068-measurement-comparison.md) | proposed | 两份已核验指标资料按步对齐、来源复核和本机导出 |
| [0069](0069-plan-review.md) | proposed | 按版本送审计划、拒绝和撤回未入队的批准，合成根 8007 |
| [0070](0070-grid-templates.md) | proposed | 操作员按版本保存、核对、复用参数模板，变体独立审批，合成根 8008 |
| [0071](0071-report-screening.md) | proposed | 按共同种子对封存实验筛选学习率，另行审阅独立复验草稿 |
| [0072](0072-trainer-history.md) | proposed | 本机转换 Trainer 历史并保留行号和记录序号 |
| [0073](0073-reproducible-builds.md) | proposed | 以提交时间规范源码包，复核成员和内容，复建离线 ZIP |
| [0074](0074-plan-watch.md) | proposed | 已入队网格的目标核对与单指标限时观察，合成根 8009 |
| [0075](0075-research-recovery.md) | proposed | 在原研究根离线重放发送记录、预留、观测与核销依据 |
| [0076](0076-measurement-cohorts.md) | proposed | 操作员按共同种子或折号核对本机测量资料、排除项和配对差异 |
| [0077](0077-bounded-racing.md) | proposed | 本机合成分类器按统一种子逐轮筛选学习率、在审定预算内自动入队、恢复退役，8010 |
| [0078](0078-transfer-review.md) | proposed | 研究文件的原始与分析进度、按尝试推荐下一批和单对象离线核对 |
| [0079](0079-browser-return.md) | proposed | 可选记住个人浏览器、短会话更新、主动重新配对与本机入口 |
| [0080](0080-race-observer.md) | proposed | 只授权一次搜索的状态、晋级依据和单指标分页曲线，独立撤销和恢复退役，8011 |
| [0081](0081-revisit.md) | proposed | 只返回已记住的本机工作台，不重配现有页面 |
| [0082](0082-lightning-csv.md) | proposed | 从 Lightning CSV 保留稀疏记录的原列、物理行和重复步依据，离线转换与复验 |
| [0083](0083-file-preview.md) | proposed | 操作员限时预检整份指标文件，确认后单独登记，沿用 8011 |
| [0084](0084-research-matrix.md) | proposed | 研究 v1 从冻结草稿生成两轴参数矩阵，原子保存、回执复核与逐项历史 |
| [0094](0094-closed-read-history.md) | proposed | 停机备份识别已撤销的历史重启检查，不增加执行权限 |
| [0095](0095-adjustable-limits.md) | proposed | 本机分根资源上限、搜索预算和兼容旧归档的 research-3.5 |
