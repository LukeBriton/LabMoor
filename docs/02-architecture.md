# Architecture / 架构

维护者接受[路线 D](evidence/P00/strategy.md)。[P02 限定验收](evidence/P02/acceptance.md)覆盖原 Windows 控制端经既有覆盖网连接 p10 的单节点已有 CPU 入口。[P03 单节点工作流](17-snapshot-run.md)通过固定 SSH 帧完成源码冻结后的传输与取回。当前[研究试点](23-research-workbench.md)另有多节点规划和单机生产执行候选，沿用原库存、信任、SSH 传输和台账。

P01 分为四条职责边界。inventory 处理不可信清单、手动配置与导入。端点沿用操作系统已有网络，模式只描述路径来源。transport 负责隔离系统 OpenSSH 与固定只读探测，state 记录批准、校验结果和缓存。未来编排不得由探测或网络成功隐式触发。见 [ADR-0007](adr/0007-connectivity.md)。

```mermaid
flowchart TD
  IDE[Local projects] --> CLI[Local CLI]
  UI[Paired loopback workbench] --> CORE[Controller core]
  CLI --> CORE
  CORE --> DB[(Local SQLite + snapshot store)]
  CORE --> P[Inspect and plan]
  P -->|Approved observation| T[System OpenSSH]
  P --> G[Approve and freeze inputs]
  G --> D[Dispatch and reconcile]
  D --> DB
  D --> T
  T --> H[Read-only host probe]
  T --> A[Linux runner on selected host]
  A --> R[(Attempt receipts and logs)]
  CORE -->|Reviewed local export| B[Expiring static brief]
  B --> M[Read-only stdio MCP]
```

## 核心职责与边界

研究试点按[ADR-0020](adr/0020-research-pilot.md)实现。桌面浏览器和命令行可
在同一本机根中查看计划、回执与结果。只启动一个工作台服务。任务离线期间没有
隐式调度、故障转移或持续拉取。工作台只发类型明确的请求，`research` 核心负责
输入核验、放置和消费许可，远端只接收固定引导命令与版本化的帧。项目环境和数据
保留在原位置。每次执行有独立的源码副本、产物路径、监督者和回执。

- 控制端以私有主机清单和本地意图台账为准。巡检结果带采样源、时间和有效期。计划器只读这些证据及用户允许的输入，列出无法确定的条件。
- [P02](16-existing-run.md) 绑定已有入口、参数和环境声明，程序树仍可变。单一控制端在 SQLite 同一事务消费批准、创建 Run 与指定主机的 Attempt、记录提交意图。未知提交只校对原尝试。后续队列只消费已批准的固定输入。用户级锁只能协调合作方，派发器须重新检查实际资源。后续阶段的冻结和排队见[计划](11-execution-planning.md)和[协议](03-protocol.md)。
- SSH 使用可信固定入口，参数走结构化数据。P01 只读探测不依赖预装 Runner。P02 以后远端监督进程对启动、退出和日志负责。控制端只对意图有最终解释权，远端回执提供执行证据。
- 本地优先考虑 SQLite 串行写入、版本化迁移和备份恢复。主机私有配置在 Git 外。运行记录、产物缓存和快照存储分离。控制权交接见[部署模式](12-deployment-modes.md)。
- [P05-A 本地队列](19-local-queue.md)沿用同一事务、审计、快照和批准界面。独立队项在既有台账中保存来源、固定输入、预留与本地 Attempt，不进入现有上传或提交路径。见 [ADR-0015](adr/0015-local-queue.md)。
- 环境管理比较实际指纹和声明，传输层按文件清单校验内容。UI 无调度权。[P07 局部候选](24-local-agent.md)只读取经核准的本机静态摘要，未开放实验台账、运行动作或通知适配器。

## 执行存储与后续候选

P02 的本地台账保留审批、提交、事件及最后观测。远端节点本地存储按 Attempt 分目录，监督者将回执原子替换，分别保存有界 stdout 和 stderr。独立获批的清理可移除远端对象，历史终态仍可离线读取。快照采用[已验收布局](17-snapshot-run.md)。环境缓存另行设计。

本地将私有主机清单和状态保存在仓库外，项目清单可纳入 Git。远端在用户获准根目录下分开存放执行器、快照、环境、运行记录和缓存。按 Run 与 Attempt 分目录，默认限制访问，校验所有路径分量。数据和模型路径在快照外解析。见[文件规则](10-file-lifecycle.md)。

## 故障域

本地崩溃后从台账恢复意图并与原节点校对。网络分区冻结未知操作。Runner 崩溃后无证据则保持 UNKNOWN。主机重启或管理员政策清理作业须用证据确认中断。磁盘满时保留最后可信回执，报告无法持久化的部分。共享 UID 和管理员权限限制见[安全边界](04-security.md)。
