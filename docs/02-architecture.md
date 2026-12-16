# Architecture / 架构

维护者接受[路线 D](evidence/P00/strategy.md)。在本地清单和 P01 接入巡检之上，[P02 候选](16-existing-run.md)实现了已有入口、SQLite 意图和单次监督。图中源码冻结、传输和调度仍属后续阶段。

P01 分为四条职责边界。inventory 处理不可信清单、手动配置与导入。端点沿用操作系统已有网络，模式只描述路径来源。transport 负责隔离系统 OpenSSH 与固定只读探测，state 记录批准、校验结果和缓存。未来编排不得由探测或网络成功隐式触发。见 [ADR-0007](adr/0007-connectivity.md)。

```mermaid
flowchart TD
  IDE[Local IDE / Codex] --> CLI[CLI / future MCP]
  UI[Future dashboard / bot] --> CORE[Controller core]
  CLI --> CORE
  CORE --> DB[(Local SQLite + snapshot store)]
  CORE --> P[Inspect and plan]
  P -->|Read only| T[OpenSSH / SFTP]
  P --> G[Approve and freeze inputs]
  G --> D[Dispatch and reconcile]
  D --> DB
  D --> T
  T --> H[Read-only host probe]
  T --> A[Linux runner on selected host]
  A --> R[(Attempt receipts and logs)]
```

## 核心职责与边界

- 控制端以私有主机清单和本地意图台账为准。巡检结果带采样源、时间和有效期。计划器只读这些证据及用户允许的输入，列出无法确定的条件。
- 审批与输入冻结是所有变更的共同入口。队列只消费已批准的固定输入。用户级锁只能协调合作方，派发器须重新检查实际资源。详见[计划](11-execution-planning.md)和[协议](03-protocol.md)。
- SSH 使用可信固定入口，参数走结构化数据。P01 只读探测不依赖预装 Runner。P02 以后远端监督进程对启动、退出和日志负责。控制端只对意图有最终解释权，远端回执提供执行证据。
- 本地优先考虑 SQLite 串行写入、版本化迁移和备份恢复。主机私有配置在 Git 外。运行记录、产物缓存和快照存储分离。控制权交接见[部署模式](12-deployment-modes.md)。
- 环境管理比较实际指纹和声明，传输层按文件清单校验内容。UI、MCP 和通知适配器调用相同核心操作，不拥有调度权。组件边界优先保持简单，第二个实现出现后再抽象通用接口。

## 存储候选

本地将私有主机清单和状态保存在仓库外，项目清单可纳入 Git。远端在用户获准根目录下分开存放执行器、快照、环境、运行记录和缓存。按 Run 与 Attempt 分目录，默认限制访问，校验所有路径分量。数据和模型路径在快照外解析。见[文件规则](10-file-lifecycle.md)。

## 故障域

本地崩溃后从台账恢复意图并与原节点校对。网络分区冻结未知操作。Runner 崩溃后无证据则保持 UNKNOWN。主机重启或管理员政策清理作业须用证据确认中断。磁盘满时保留最后可信回执，报告无法持久化的部分。共享 UID 和管理员权限限制见[安全边界](04-security.md)。
