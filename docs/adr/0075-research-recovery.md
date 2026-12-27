# ADR-0075 · 离线核对研究任务与预留

状态 proposed，dev19 候选。关联 ADR-0044。仅限原 research 工作台操作员和 CLI，
不扩展 MCP、旧授权、台账、Runner、安装、重接入或核销合同。实际控制根始终由原操作者管理。

## 界面与作用域

新增操作员动作 `recovery`，终端 `research recovery [--run RUN_UUID | --before RUN_UUID] [--limit N]`。
一次调用读取既有 `offline.view` 的同一快照，程序入口 `research.recovery.inspect(home, args)`。
参数省略即默认，显式 null、额外字段、非 UUID、非法游标及布尔数字一律拒绝。
`limit` 为 1 至 25 的整数，默认 10。单项 `run` 不能与 `before` 或 `limit` 混用。
终端用 `recovery` 包装，操作员 API 直接返回以下对象。无按时间不断刷新的连接。
默认按预留的原始顺序倒序展示全根仍预留的 research 尝试，每页使用最后一个 Run 作
排他游标，已转终态的游标仍可继续。新记录和状态变化需回首页刷新。
单项可核对已结束或未发送记录。数据只反映该控制根的研究任务，不含老队列、
其他控制器或其他用户，不作为站点可用容量、准入、批准或存储结算依据。
只呈现总任务数和预留，不从缓存反推空闲。

```text
{format:"research-recovery-1",at:UTC,network:false,scope:"HELD"|"ONE",
 total:int,held:int,cpu:int,memory_mib:int,gpu_slots:int,
 items:Row[],next:UUID|null,evidence:sha256}
Row = {run:UUID,attempt:UUID,node:ref,phase,execution,observation,control,
 created_at,release_at,accepted_at,started_at,observed_at,finished_at,
 held:bool,cpu:int,memory_mib:int,gpu_slots:int,storage_bytes:decimal-string,
 fence:"BEFORE"|"CROSSED"|"UNSENT",
 proof:"NONE"|"RECEIPT"|"TERMINAL"|"REFUSAL"|"ABSENCE"|"UNSENT",
 changes:string[],issues:string[],next_step}
```

记录状态只沿用 `records.describe` 的封闭值和已有观测年龄规则。可空的时间用 null。
节点引用沿用 `ref("node", …)`。正文绝不含原名、项目、位置、地址、账号、路径、
凭据、许可、日志或外部错误文本。`evidence` 为移除自身后的 `digest`，用于核对一次
输出，不授权任何操作。total 为此范围全部研究记录数（列表含已结束，单项为一），
held 和四项资源中的核数、主存、卡位均按此范围仍预留的记录合计，不随分页变化。
卡位按请求数，不去重。行内 CPU、主存和卡位为原申请，存储为 `records.storage_charge`
的逐项毛计费值（未抵扣另行测量，非整节点用量）。不经 JS Number 传输字节。

## 可信边界

重放原计划、状态、历史与预留索引，核验原批准、发送围栏、归档拒绝或可靠缺位证明。
缺行、证据链破损、读失败不得显示成没有预留。重放不出保守结果时整次读取失败。
既有部署与本机原登记、Runner 归档、调查变更的核对独立显示为脱敏闭集。
`changes` 仅 BOOT_CHANGED、NODE_CHANGED、STORAGE_CHANGED、STORAGE_UNVERIFIED，
`issues` 仅 DEPLOYMENT_DRIFT、IDENTITY_REVIEW、RUNNER_REVIEW、SURVEY_REVIEW。
下一步由后端给出，按原始未发、已终态、需核对身份、取消待确认、缺接收依据、
观测不可达或过期、近期运行等情形选取
`CHECK_SENDER | UNSENT | REVIEW_RESULT | REVIEW_REFUSAL | REVIEW_IDENTITY |
VERIFY_CANCEL | RECONCILE_ORIGINAL | OBSERVE`。不能推断取消确认、网络故障导致任务失败
或未接收。即使本地证据完整也不推断当前远端状态，不建议重投或覆盖。
不读取日志、原始数据、模型或私钥，不创建数据库、文件、授权、调用或令牌，
不发送 SSH，不更改原 Attempt、预算、部署、作业、会话或许可。
旧工作台原有查看和写入功能保持既有权限，诊断不授予新动作。

## 部分历史缺失

沿用原始 v3 格式。预留索引同时核对所有 Run 状态决策，即使本机仍只剩
提交回执或后来的观测。与之同名的传输调用使用 32 位十六进制主体，Run 使用
UUID，必须分别解释。按原提交调用的标识、摘要与 Attempt 核对是否仍有原预留。
允许刚写发送围栏尚未来得及创建调用的情况，不能凭缺少调用判定未发送。
每次尝试至多有一个提交调用，必须晚于发送围栏。放弃准备前也要核对此条件。
单项查看仍核对全根预留身份，发送先后与状态重放聚焦所选尝试，避免其他条目的
局部损坏妨碍原任务排查。完整列表、资源准入和显式放弃准备使用全范围核对。
状态缓存与事件重放结果逐字段、按原 JSON 类型比对，
防止浮点数或布尔值冒充字节数。上述检查由原有预留读取及诊断共用。
在离线核对中，预留和发送放行由同一个发送端完成，两条决策的紧邻状态摘要必须
同时存在或同时缺省。早期无摘要的发送可在新版追加带摘要的后续观测。
不能仅根据当前索引或最近一次观测推断原发送端版本。检查能排除相互矛盾的证据，
无法凭空恢复已全部丢失的记录，亦不能证明远端现状。
