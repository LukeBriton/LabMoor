# ADR-0055 · 本机合成研究的持久控制器

状态为 proposed，适用 P08/P09 私有试用。延续 [0040](0040-controller-coexistence.md)
的独立根与版本拒绝、[0028](0028-scoped-local-mcp.md) 的限时最小授权。
既有 CLI、工作台、v1 账本、研究执行器和授权保持独立。维护者尚未验收。

## 选择

- `labmoor controller --home ROOT init` 仅新建隔离本机根，显式标记 local-cpu。
  在 execution/ledger.sqlite3 使用不同的非零 SQLite user_version，旧直接写者拒绝。
  不读入或迁移旧根。停机后可并存使用旧版，不能交叉派发或克隆活动库。
- 同一根由一个持有 OS 写锁的进程控制。事务写入者还须匹配控制器和启动代次。
  先持续保存意向与批准，再原子消费，在本机 CPU 线程执行固定、可复算、有界的
  合成分类算法。只有经审核的内置程序可以运行。无外部命令、用户代码执行、SSH、
  GPU 或隧道。断开客户端不停止服务。崩溃后未领的队项保留，已领取但未封存的
  Attempt 标记中断，不会自动重投。取消请求与确认分开。重试另建草稿并重新审阅。
  系统锁只协调合作方，不防范同一账号蓄意篡改、回滚或管理员干预。
- 服务只监听 127.0.0.1。沿用工作台的私有文件配对、短期会话、精确 Host/Origin、
  CSP、无 CORS、帧和连接上限。CLI 及受托 stdio 进程用单独的本机认证通道，
  校验服务身份与请求身份。每个项目授权独立过期、可撤销。无登录信息进入
  日志、命令参数、导出或构建。共享 UID 下的文件访问权不能由 MCP 限制。
- 暂不引入依赖。远端 Runner、旧工具、科研许可和原工作台仍走原程序。新根
  明示其目标与能力，不能用网络恢复触发任何动作。对不支持的版本拒绝服务。
  采用手动启动、受控后台启动与显式停止，不注册系统服务。

## controller/1 操作约定

以同一服务的 `handle(action, args)` 为准。工作台配对后走现有
`/v1/action`，由服务入口选择工作台模式。CLI 与 stdio 适配层调用
`labmoor.controller.client.call(home: Path, action: str, args: Record, *, grant: str | None = None) -> Record`，
失败抛 `Problem`。所有 ID 均为 32 位小写十六进制，摘要为 64 位。时间为 UTC ISO。
下文的问号表示可选参数。所有写请求额外必填 `request`（32 位小写十六进制，
同一主体同键同输入重放原返回，异内容拒绝）。服务控制指令由操作者独占。

| action | args | result |
|---|---|---|
| health | 空 | api="controller/1", version, build, controller, instance, mode (RUNNING/PAUSED/DRAINING/STOPPING), target="local-cpu", capacity, counts (按状态计数), at, role (operator/read/prepare/execute), project (ID 或 null), expires (或 null) |
| projects | 空 | projects 数组，元素 id, name, source (内置程序摘要), created |
| register | name（1–48 字母、数字、中文、空格及 ._-） | project 对象 |
| draft | project, seeds (1–8 个不重复整数 0–999999), rates (1–4 个不重复整数 1–1000，千分之一), epochs (1–200), priority? (0–9 默认 5), after? (同项目任务 ID)，最多 16 组合 | plan 对象 |
| plans | project?, before?, limit? | items (plan 数组), next (整数或 null) |
| approve | plan (ID), digest | plan 对象，批准精确组合供一次入队 |
| enqueue | plan (ID), digest | tasks (task 数组) |
| tasks | project?, before?, limit? | items (task 数组), next |
| task | task (ID), after? (步号，默认 0), limit? | task 对象, points (epoch, loss, val_loss, accuracy, f1, uar, lr, samples), next, checkpoint (摘要或 null) |
| cancel | task (ID) | task 对象 |
| events | project?, after? (序号，默认 0), limit? | items (seq, at, kind, project, task, state, actor，无关字段为 null), next (最后序号或原游标), more |
| pause / resume / drain / stop | 空 | mode |
| grants | 空 | grants 数组，元素 id, project, role, expires, revoked |
| grant | project, role (read/prepare/execute), seconds (60–86400) | grant 对象，返回公开引用，不返回密钥 |
| revoke | grant (ID) | grant 对象 |

默认每页 20 项，上限 50，plans/tasks 用 before 向前翻页。plan 至少含
id, project, digest, seeds, rates, epochs, priority, after (或 null), source, created,
state (DRAFT/APPROVED/CONSUMED), expires (待批为 null), actor。
task 至少含 id, project, plan, run, attempt, seed, rate, epochs, priority, after,
created, updated, epoch, state (QUEUED/RUNNING/CANCEL_REQUESTED/CANCELLED/SUCCEEDED/
FAILED/INTERRUPTED/BLOCKED), reason (或 null), metrics (最后一条点或 null)。
read 仅查询授权项目和相关计划、任务与事件。prepare 另可建草稿，execute 另可
消费该项目中操作者明确批准的计划。MCP 无审批、授权、服务控制、取消或任意路径能力。

事件接口另支持 latest=true 从末页读取，不能同时传 after。milestones=true
省略逐轮 PROGRESS 事件。compare 按 tasks 中同一登记的 1–16 个任务 ID 返回
report。写入只允许经过身份及角色核对的操作。CLI 和 MCP 通过系统分配的回环端口的
`/controller/1` 认证请求携带 controller、instance、actor、nonce、issued、action 和
args。使用标准库 HMAC-SHA256，方向与 API 分域，每次应答绑定对应请求签名。
30 秒时差、单实例去重、每秒至多 128 个已认证操作、单帧 128 KiB、最多 12 个连接。
本机浏览器只接受同源工作台动作，不支持通过浏览器调用 IPC 端点。隐私及工具
边界见[受托接口](../28-controller-mcp.md)。
