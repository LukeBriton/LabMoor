# Protocol and state contract · P02 v1 / P03 v2 / Research Pilot v3

[controller/1](adr/0055-local-controller.md) 用于独立本机合成任务。
CLI 和受托 stdio 以私有本机凭据核验回环服务请求与应答，浏览器仍使用
一次性配对文件。dev20 的 [工作台回访协议](adr/0079-browser-return.md) 允许用户
在配对后选择由同一浏览器证明后续访问。`POST /v1/session` 限会话管理，操作员
IPC `reopen` 只在已核对的合成服务上选择返回原地址或新建一次性配对文件。
工作台和 MCP 共享下述既有研究协议的客户端代码，
合成控制根不持有 Runner 执行权。

**研究试点 v3 为独立候选**。仅限 [ADR-0020](adr/0020-research-pilot.md)
记录的单机单进程范围。dev6 按 [ADR-0042](adr/0042-resource-capacity.md)、
[ADR-0043](adr/0043-research-runtime.md) 与 [ADR-0045](adr/0045-dual-gpu.md)
的提案识别 research-3.1 至 3.4。
没有自动降级、迁移或替代恢复。
操作说明见[工作台指南](23-research-workbench.md)。v1、v2 仍遵守各自的既有契约。

**[协议 v2 已限定冻结](evidence/P03/protocol-v2.md)**，仅适用于 [P03 验收范围](evidence/P03/acceptance.md)的 p03.1 和显式快照工作流。受测实现 `851b08eae546a8da73e5df45053b2e14453847f2` 沿用 v1 内层提交与事件，外层 protocol_version=2、schema_version=1。独立选择版本，不自动降级。环境与资源绑定不在冻结范围内。

**已冻结，限 P02 已有入口和 Runner p02.1。** 适用范围见[限定验收](evidence/P02/acceptance.md)。以下 v1 章节描述受测实现。末尾 v0 和 P00 提案仅供追溯，快照、产物与完整日志同步见上方 v2。

## v3 研究候选

### 连接和能力

[引导端](../src/labmoor/research/bootstrap.py)从固定命令启动，先处理私有部署头。
部署使用新分配的独占目录，核对目录、归档及节点身份。后续 RPC 固定同一引导命令
和目标。`hello` 的 `versions` 只接受 `[3]`。回应中版本、能力、节点、部署和
安装证明的摘要、Runner 身份和限额须与记录一致。能力为 `direct-python`、`prefix`、
`cuda-uuid`、`indexed-output`、`incremental-read`。3.2 追加 `cpu-capacity`，
3.3 再追加 `available-vram`、`shared-vram` 和 `optional-deadline`，且
`limits.seconds` 为 null。3.4 再追加 `dual-gpu`。各自使用独立版本和归档摘要。握手本身无提交能力。

[帧](../src/labmoor/research/protocol.py)是一行规范 JSON 加 LF，重编码必须逐字节相等。
键为可打印 ASCII，值只允许字符串、绝对值小于 2⁶⁴ 的整数、布尔值、空值、列表和对象。
v3 对象摘要是 SHA-256，输入依次为 ASCII `LabMoor/v3/`、类型标签、单个零字节与规范
JSON 字节，不加换行。源码和封存文件的内容摘要直接计算原字节。每个请求有新的
32 位小写十六进制 `id` 与固定 `op`。握手以外附 `v=3`、`body`。回应有 `id`、
`v`、`ok`、原请求摘要 `request` 和 `body`，失败正文只有 `code`。受损原帧可以没有
合法应答。详细向量和拒绝用例见[协议测试](../tests/test_research_protocol.py)。

| 通道 | 边界 |
|---|---|
| 控制 | 通常单帧至多 65,536 B。非批量传输的 SSH 标准输入上限还包括引导头 |
| 提交 | 源码总计至多 8 MiB，文件 1–256 个，每个至多 2 MiB。清单至多 40,000 B，契约至多 49,152 B。源码拼接后用标准 Base64 编码，含引导头的请求至多 12 MiB |
| 输出读取 | 每轮 1–3 个不同名称，每项最多 512 KiB 原始字节。应答含状态，总长至多 3 MiB。SSH 诊断流独立限制 8,192 B |
| CPU | 3.1 每项 1–2 核。3.2 至 3.4 的 `cpu` 与观测字段同为 1 至 2²⁰ 的整数。实际按节点容量和本机预留准入，远端按进程可见逻辑核复核 |
| 时长 | 3.1 和 3.2 为 1–7200 秒。3.3 和 3.4 的 `inputs.seconds` 为 0 表示不限时，正整数指定时限，最大精确整数为 2⁵³−1 |
| 作业 | 3.1 至 3.3 每项最多一张物理卡，3.4 最多两张同机物理卡。主机内存 64–8192 MiB。每路日志最多 64 MiB，白名单文本产物总额最多 16 MiB。许可和协作额度还可缩小这些范围 |

dev6 的 `research capabilities` 在 `research` 下列出各版的 `cpu_by_runner`、`gpu_by_runner` 和 `seconds_by_runner`。
`gpu_jobs_per_host`、`gpu_jobs_total` 和节点 `budget.gpu_limit` 为 null，表示无固定
作业数上限。节点 `gpu_total` 只统计本机研究账本尚未释放的 GPU 实验。候选
`budget` 保留存储字段及本机 GPU 预留标志，原 `gpu_total`、`gpu_limit`、`extended`
和 `short_seconds` 以 null 保留供旧版详情读取。其他节点的作业计数不参与计划摘要。
旧试点计划要重新评估。发送前须核对 Runner 可见核数能容纳申请及同节点已知预留。

支持 [ADR-0047](adr/0047-storage-budget.md) 的控制端在 `capabilities.research` 返回
`storage_policy=storage-budget-v1` 与 `default_storage_bytes=107374182400`。
`research storage-budget` 仅读写本机审批记录，操作见[节点存储预算](23-research-workbench.md#节点存储预算)。
节点 `budget` 中 `declared` 为部署和历史声明总字节，`storage` 为当前计费字节，
`pending_bytes` 为其中的在途预留，`measured_attempts` 为采用有效目录核算的尝试数。
候选的 `remaining` 为申请前的非负余额，`requested` 为本次完整声明，投影中的
`shortfall` 为容纳此次申请所缺的总字节。计划摘要绑定相关策略修订和生效上限。
提交和安装依照已审阅的 `max_storage` 再核对。旧计划、授权和回执不重写。
新留存核算的本机审阅范围含 `accounting=retained-storage-v1`，仅有效审计和对应
终态摘要都匹配时采用。v3 帧、调查、核算请求和远端程序保持原样。

[占用明细](adr/0053-storage-breakdown.md)与[核算范围](adr/0054-measurement-scope.md)
为本机查询的增量字段。具有相同 `storage_policy` 的早期客户端可能缺少这些字段。
解析时区分字段缺失与数值零。下表中的 CLI 路径均相对于返回对象的 `budget`。

| CLI | 工作台节点 | 含义 |
|---|---|---|
| `limit_bytes`、`limit_source` | `budget.limit`、`budget.limit_source` | 生效值及来源。来源为 `default`、`configured` 或 `related` |
| `charged_bytes`、`remaining_bytes` | `budget.storage`、`budget.remaining` | 当前占用与非负余额。累计原始声明只供对照 |
| `breakdown` | `budget.breakdown` | 各类字节、部署与尝试计数。各类字节之和等于当前占用 |
| `over_limit_bytes`、`base_shortfall_bytes` | `budget` 下同名字段 | 既有超额和新增一项最低申请的总缺口，后者已包含前者 |
| `measurement` | `measurement` | 仅当前部署的终态尝试数、在途数、核算上限和阻断原因。无可核实的范围时为 null |

变更预览中 `next_limit_bytes` 为预计生效值，可能低于本次申请值。`next_remaining_bytes`、
`next_over_limit_bytes`、`next_base_shortfall_bytes` 按该预计值计算。
节点的 `retention.state` 为 `measured`、`legacy` 或 `failed`。旧统计可能只有
`totals.attempts`，失败时 `totals` 为空。以上字段不写入原计划、回执或远端消息。

3.4 的 `contract.gpu` 在双卡时为有序的两个对象，`placement.devices` 顺序相同。
预检、`spawn` 和 `ready` 的 GPU 证据使用相同次序和数量，逐项核对。CPU 仍为
null，单卡仍为一个对象。3.3 和 3.4 的 `contract.runner` 须与各自 Runner 版本
完全一致。3.1 和 3.2 契约不含此字段，也不接受
`gpu.shared`。在同一部署、完整物理 UUID、驱动和总容量均一致且已有确认运行
的可共用预留时，控制端在新契约中写入 `gpu.shared`。其中 `reserved_mib` 是此前
仍持有的预算总和，`capacity_mib` 是保留原外部占用后的可分配总量。两者须为
正整数，且 `reserved_mib + min_free_mib <= capacity_mib <= total_mib`。现场
空闲量仍须独立满足 `min_free_mib`。利用率须为 0–100 的整数，无 `shared` 时
上限为 80%。3.1、3.2 仍按利用率 5% 和已用 1,024 MiB 上限核对回执。

[重接入](adr/0044-node-readmission.md)只为新的安装和握手签发逐次许可，
不修改旧合同或重定向旧 Attempt。[训练追踪](adr/0046-training-progress.md)
复用现有 `read`。本地可选字段 `description` 与 `dataset_label` 绑定计划审批，
不改变远端输入。每个前台跟踪窗口独立核对范围、间隔、轮数和期限。

### 单次发送和接管原记录

1. [本机计划](../src/labmoor/research/planning.py)固定源码、入口、逐项参数、运行时、
   已批准目录引用、资源与输出、候选观测和选择。未就绪计划无提交契约。确认后先冻结
   本机源码，再在同一台账记录 Run、唯一 Attempt、`PREPARING` 和协作预留。
2. `preflight` 独立返回契约摘要和复检值。最后复核计划、输入、端点和期限后，
   [控制端](../src/labmoor/research/control.py)在发出 `submit` 前持久化 `IN_FLIGHT`。
   `submit` 内含 `submission` 和 `source`。前者绑定 Run、Attempt、批准、计划、
   启动许可截止时间与契约。3.3 和 3.4 普通操作员确认的许可为 300 秒。超期不能新启动，
   运行中按 `inputs.seconds` 独立处理，零值合同不得出现 `deadline` 事件。
   同一 Attempt 已存在时 Runner 只允许相同提交取得原回执。
   即便如此，客户端也只发一次。越过围栏后无答复须保留预留并核对原记录。
3. [远端回执](../src/labmoor/research/receipts.py)以引用摘要为起点，事件依次绑定
   序号、前序摘要、UTC 秒、事件类型及数据。最多 20 项。`accepted` 表示已接受，
   `supervisor` 登记监督者，`spawn` 登记子进程与第二次可见的资源复检，`ready`
   核验解释器、导入和设备，`started` 才表明入口获放行。GPU 作业可见设备数须与合同相同。
   逐卡同步 CUDA 整数运算，结果须为 `[4,6]`，核对每个上下文的物理 UUID 和容量，
   双卡检查完成后恢复逻辑设备 0。
4. 原 Attempt 的 `status`、`read`、`cancel` 均需新授权和原部署握手。`ref`
   只含原 Run、Attempt 与提交摘要。[回放](../src/labmoor/research/evidence.py)
   必须保留旧事件前缀，拒绝冲突、错机和旧代次。断连、运行中、请求取消与终态分开。
   `rejected` 或 `exited` 才能证明远端终态。取消还需请求、已核实发信号和对应退出值。
   本机证明从未发送的 `NOT_SENT` 另计。训练退出与结果可用性分别核对。
5. `read` 另带 `reads`，逐项指定名称、偏移、前缀 SHA-256 和文件身份。验证通过
   后在同一事务写入片段和游标。运行时只读日志，终态才能读允许的文本产物。
   完整核对以封存长度、身份和内容摘要为准。检查点只索引远端元数据，不返回正文。
   详见[本机结果校验](../src/labmoor/research/segments.py)及[恢复步骤](23-research-workbench.md#重新连接)。

## 已实施的帧与身份

- [编解码](../src/labmoor/execution/codec.py)采用标准库 JSON，按 Unicode 码点排序键，无空白，紧凑分隔符，ensure_ascii=true，非 ASCII 用小写十六进制转义。字符串不做 Unicode 归一化，禁止重复键、非有限数和浮点字段。摘要是 SHA-256 小写十六进制，对 `["labmoor",1,kind,value]` 的规范字节取散列，不含换行。文件身份直接散列原始字节。单位为秒和字节。时间形如 `2026-12-16T01:02:03+00:00`。
- 跨平台向量为 `{"a":"\u6c34 \ud83d\ude80","z":[1,true,null]}`，原文 a 的值为“水 🚀”。kind 为 vector 时摘要为 `697524d8ad7e1d36b542936948e2b2a93bacddf71836e436524eaf5df261e9c2`。另有 [Windows 和 Linux 共用测试](../tests/test_execution.py)。
- 一次客户端调用只发一个规范对象加 LF 后关闭 stdin，总长至多 65536 字节。stdout 同界，必须精确匹配规范编码。stderr 最多 8192 字节，不解释内容。请求字段恰为 operation、payload、protocol_version=1、request_id、schema_version=1。响应回显 operation 和 request_id，额外含 error，成功为 null，失败为固定代码且 payload 为空。无法解析请求时丢弃不匹配的响应。客户端连接 5 秒，单次进程 20 秒，未得到可信答复的变更只准在原主机校对。
- hello 空对象握手返回 version、runner、uid 和 boot。单独 inspect 只握手一次。每次 Run 联网操作先握手，再执行同一固定摘要的入口。未知版本、UID、调用绑定或摘要不符停止。submit 发送 validate_submission 所列不可变对象。receipt、status、events、reconcile、cancel 发送 run_id、attempt_id、submission_digest。logs 另含 stream、offset、limit，流为 stdout 或 stderr，单次最多 16384 字节，结果含原偏移、流和标准 Base64。
- `plan_digest` 为 plan 类型摘要，覆盖预览主体、五分钟有效期、操作者、代次 1、预算、动作及目标绑定。`input_digest` 以 input 为类型，覆盖 mode=existing、snapshot=null、manifest 类型的 spec 摘要、实际 argv、cwd 和最小环境。`submission_digest` 为 submission 类型摘要，覆盖 run_id、attempt_id、approval_id、plan_digest、binding、runner、input_digest、spec、expires_at。submit 发送这九项及 submission_digest。每次 RPC 的 request_id 独立生成。
- 除 hello 外，成功响应的 payload 含 events、live、boot、cancel_pending，日志另有 log。事件按 Attempt 从 1 递增，含 schema_version=1、唯一 event_id、at、kind、sequence、payload 和三项引用。无任意文本载荷。[重放器](../src/labmoor/execution/evidence.py)校验全量短流，至多 16 项。accepted、supervisor、started 依次证明接受、监督和启动。launch_error 表示未确认启动。控制记录为 cancel_requested 或 deadline、signal_requested、signal_sent 或 signal_unverified。output_error 独立。exited 附退出值、双流长度及截断位。旧前缀、缺口和冲突不推进游标，显式 reconcile 从头补读。
- 错误分协议 INVALID_MESSAGE、INCOMPATIBLE，身份 IDENTITY_MISMATCH、INPUT_CHANGED、APPROVAL_EXPIRED，回执 CONFLICT、MISSING_RECEIPT、INVALID_RECEIPT，运行和存储 PERSISTENCE、UNSUPPORTED_RUNTIME、LOG_UNAVAILABLE、SUPERVISOR_LAUNCH、UNKNOWN。传输、事件缺口和本地错误另报。无自动重试。作业退出值独立于 RPC 成败，具体命令见[操作手册](16-existing-run.md)。

## v1 批准、去重与恢复

[控制端](../src/labmoor/execution/controller.py)在交互确认前后重算预览。[SQLite 台账](../src/labmoor/execution/ledger.py)在同一写事务内核对计划、操作人和有效期，记录批准消费、逻辑 Run、唯一 Attempt 和 submit 意图，提交后才联网。控制端分别生成 plan_id、approval_id、run_id、attempt_id 和 request_id（UUIDv4）。Run 标识逻辑运行，Attempt 标识原节点上的一次执行。重复 apply 返回旧 Run。身份依据原库存、系统客户端参数、入口、信任库摘要和凭据文件标识，每次连接前复核。握手与该次操作返回的 boot 不同则拒收结果。

[Runner](../src/labmoor/execution/runtime.py)按 Attempt 排他建目录，先持久化 accepted，再启动监督者。已有目录只读旧回执并核对引用，同 ID 异提交冲突，回执缺失或损坏即停。receipt.json 为无尾随 LF 的规范对象，恰含 submission、claim 摘要和 events，上限 65536 B。每次追加先重放校验，再同步临时文件、同目录替换并同步目录。依赖节点本地文件系统语义。控制端只接纳与原事件前缀相同且序号连续的历史，事务内更新游标、观测和审计，拒绝终态回退。

| 状态轴 | 证据与转移 |
|---|---|
| execution | 意图初始 UNKNOWN。只有 accepted 且无法确认启动时保持 UNKNOWN。验证监督者存活可见 STARTING，验证已启动的直接子进程存活可见 RUNNING。缺少可验证身份且 boot 相同则为 UNKNOWN。原未终结事件与当前已核实 boot 不同时为 INTERRUPTED。exited 的等待值 0 对应 SUCCEEDED，其他值通常为 FAILED，取消例外见下文 |
| observation | NEVER_OBSERVED 起步，成功记录为 FRESH。读取时观测年龄为负或达到 60 秒显示 STALE。操作失败保留上次执行事实，`SSH_` 前缀的错误记 UNREACHABLE，其他已记录故障记 STALE |
| control | NONE 或 CANCEL_REQUESTED。取消须独立审批并在本地复查 FRESH、RUNNING、NONE，先记录意图。确认远端空标记只证明请求挂起。后续校对保留已记录的取消意图 |

提交或取消答复不明时，保留原 Run 和 Attempt，只向原节点显式校对。连接超时不能判定执行失败。接受与启动、创建子进程与身份落盘之间存在崩溃窗口，无法保证任意故障下恰好执行一次。

## v1 信号、输出与错误

- [监督者](../src/labmoor/execution/supervisor.py)复核落盘提交与事件、claim、boot、UID、PID、启动计数、直接父子关系和未回收状态。只向自己的直接子进程发 TERM。批准升级后，宽限期到再复验并可发 KILL。只有 cancel_requested 触发、signal_sent 成功且等待值为已发送信号的负值时，才判 CANCELLED。期限触发、自然退出和未确认信号按实际退出证据判定。
- 每流保存上限由 output_bytes 指定，取值 1–8388608 B。超限继续排空，分别记录截断。logs 的 offset 为 0–8388608 B，limit 为 1–16384 B。校验流、偏移、规范 Base64 和块长度。已有退出证据时按保存长度核对实际可读字节。退出、输出错误和日志同步独立，分块读取后 logs_synced 仍为 false。
- 上述固定错误码用于 Runner 响应。控制端另报 EVENT_GAP、RECONCILE_FIRST、CANCEL_UNCONFIRMED 等本地错误。CLI 退出码 0 表示操作返回结果，2 表示参数问题，3 表示权限或绑定问题，4 表示服务或传输不可用，5 表示协议、运行、存储或本机故障。程序退出值从回执读取。资格核查和清理工具的专用 JSON 不属于 Runner RPC。

## v0 设计记录（历史，以下内容未冻结）

### Identifiers and submission
`run_id` (UUID) is logical experiment identity; `attempt_id` (UUID) identifies a particular execution on a specific node. `host_id` is local inventory identity, not hostname alone. `request_id` identifies an operation; `manifest_digest` is SHA-256 of explicitly versioned canonical manifest bytes; `snapshot_digest` identifies frozen content. Record `protocol_version`, `schema_version`, `created_at` UTC RFC3339. Use MiB for GPU memory and bytes for files; no floating time for cursor.

提交前先在本地持久记录目标、意图和 Attempt。远端对该 Attempt 加独占创建锁，校验提交摘要并在启动前原子写入持久回执。重复请求返回既有回执，异内容返回 CONFLICT。已创建回执与已启动是两个事实。在进程启动和身份落盘之间崩溃时，先核对监督进程的启动声明与实际身份。无法证明则保持 UNKNOWN 并交由人工核查。不得承诺任意崩溃下恰好执行一次。不得把静默当成终止证据。

### P00 补充提案 · 绑定与校对

[计划](11-execution-planning.md)与提交身份分开。各摘要使用带类型和版本的确定性编码，排序字段、显式单位和缺省值，禁止重复键与非有限值。P02 须给出跨平台字节向量、帧上限及持久化假设后才能冻结协议。

| 标识 | 覆盖范围 | 不可混入 |
|---|---|---|
| plan_digest | 预览主体、候选证据、动作、预算、目标、失效条件 | 审批本身、后续观测 |
| approval_id | 绑定主体、控制权代次、plan_digest、有效期和许可动作，消费与 Run 记录同事务 | 无限制重放权限 |
| input_digest | manifest_digest、argv、cwd、来源模式与 snapshot_digest 或已有入口身份、环境约束摘要、数据和模型版本 | 运行中的指标 |
| submission_digest | run_id、attempt_id、host_id、input_digest、批准引用、解析后的环境指纹和资源映射、分配设备身份及执行策略 | 每次 RPC 的超时、重新采样的空闲显存 |
| receipt | submission_digest、远端实际核对值、启动身份、事件序号、最终退出证据 | 用计划值填补缺失的实测数据 |

字段按版本区分不适用、未知、已验证。P02 未启用快照的已有入口必须显式记录。必要身份未知则拒绝。相同 Attempt 的去重比较 submission_digest，异内容即使只改环境也须冲突。因条件变化需要新绑定时须确认旧尝试未执行或已终止。已确认的重复 apply 只返回旧结果，不重新消费批准。

P02 起事件带 schema、event_id、run_id、attempt_id、节点内递增序号、UTC、种类和脱敏结果。状态与相关事件一起持久化，按 Attempt 和序号重放去重，迟到的旧 Attempt 不能覆盖新尝试。序号缺口触发补读。退出、日志收齐和通知送达各自独立。取消请求与自然退出竞态以退出证据为准。

### State axes
Execution: `CREATED`, `STAGING`, `QUEUED`, `STARTING`, `RUNNING`, `SUCCEEDED`, `FAILED`, `CANCELLED`, `INTERRUPTED`, `UNKNOWN`. Observation: `FRESH`, `STALE`, `UNREACHABLE`, `NEVER_OBSERVED`. Control intent: `NONE`, `CANCEL_REQUESTED` (separate axis). State transition and evidence must be written together; terminal execution states never revert within an attempt. A new attempt uses a new ID. `UNKNOWN` is not terminal and may reconcile to any evidence-supported state. Local observations include last successful timestamp and reason. For a disconnected host retain last known state plus stale observation, not a fabricated failure.

Terminal evidence: supervisor exit receipt (exit code or signal); verified boot identity change or process disappearance with adequate evidence for interruption; cancel receipt after confirmed termination. Cancellation targets verified process identity (UID + process start time + boot identity + supervisor/job token, not PID only), attempts graceful signal and bounded escalation per policy, never unrelated PIDs. Failed identity validation => no signal.

### Storage and transfer
Snapshot manifest: relative normalized paths, content SHA-256, mode as required; deterministic ordering, explicit include/exclude; no absolute paths, traversal, unsafe symlinks, case collisions or secrets. Stage to temporary directory, verify all bytes, publish atomically on same filesystem. State writes use atomic rename + durability strategy; declare filesystem assumptions and fsync limitations. Logs are byte streams: stream identity/generation, byte offset, length and digest; rotate/truncate starts new generation. Client advances cursor only after durable write; duplicate chunks verified; preserve partial UTF-8 until display. Artifact metadata includes digest, size, path, generation, transfer state. Verify completed files, never treat partially written checkpoint as restorable.

### Envelope (illustrative)
```json
{"protocol_version":1,"request_id":"<uuid>","operation":"status","payload":{"attempt_id":"<uuid>"}}
```
Response: same request_id, protocol_version, `ok`, either `result` or structured `error` (`code`, `message`, `retryable`, `details` sanitized). stdout reserved for framed protocol; stderr diagnostic, never parsed as instruction. Negotiate version before mutating operations; reject incompatible major versions. Define exact encoding/framing, maximum size, timeout, exit codes and schema tests at P02.

### Recovery policy
- Query same node on ambiguous submit/cancel; do not change IDs during network retries.
- Reconcile local and remote evidence after restart; detect ledger conflicts, expose operator decision.
- Distinguish transport error, missing receipt, permission denial, protocol mismatch, stale data, program nonzero exit and verified interruption.
- Remote pending queue autonomy not guaranteed in initial mode; only accepted/running jobs survive controller outage as specified and qualified.
