# 多节点离线规划与本地队列

P05-B 在独立的[受控 CPU 夹具接口](20-queue-execution.md)中验证执行状态。P05-A 的队列操作不授予远端提交权。[P05-C 接口](21-queue-cpu.md)另行处理生产批准与恢复。

`labmoor queue` 复用私有 `--home`、[本机 Git 快照](17-snapshot-run.md)、授权确认与 SQLite 台账。[ADR-0015](adr/0015-local-queue.md)已按本地范围通过。P05-A 只做离线判断、冻结和协作预留。没有后台调度、网络刷新或提交入口。`dispatch_eligible` 恒为 false。`ELIGIBLE` 仅表示在检查时满足本地资源条件。

## 快速试用

在现有 LabMoor CLI 所在的 Windows 终端从仓库根执行。示例创建独立临时 Git 项目，命令不执行其入口。示例观测日期刻意固定，演示时仅在临时副本中生成当前合成时间。不得改写真实缓存时间。

```powershell
$demo = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString())
$project = Join-Path $demo 'project'
$store = Join-Path $demo 'private'
$obs = Join-Path $demo 'nodes.json'
New-Item -ItemType Directory -Path $project -Force | Out-Null
Copy-Item examples/queue.toml -Destination $project
[IO.File]::WriteAllText((Join-Path $project 'main.py'), 'print("demo")')
git -C $project init -q
git -C $project add main.py
$fixture = Get-Content -Raw examples/queue.synthetic.json
$utc = [DateTime]::UtcNow.ToString("yyyy-MM-dd'T'HH:mm:ss'+00:00'")
[IO.File]::WriteAllText($obs, $fixture.Replace('2026-01-01T00:00:00+00:00', $utc))
$p = labmoor --home $store queue plan "$project/queue.toml" --observations $obs --json | ConvertFrom-Json
labmoor --home $store queue explain $p.plan.plan_id
$q = labmoor --home $store queue enqueue $p.plan.plan_id --confirm $p.plan_digest --json | ConvertFrom-Json
labmoor --home $store queue list
labmoor --home $store queue show $q.run_id --json
labmoor --home $store queue reconcile $q.run_id --json
labmoor --home $store queue reserve $q.run_id --number 1 --confirm $p.plan_digest --json
```

核对计划的来源、主机、设备、参数、文件、时间和上限后，按终端提示手工确认。enqueue 的交互需要 stdin 与 stderr 都是 TTY。初始 alpha 偏好较高但显存不足，beta 符合要求。若到预留时观测已过期，命令报告 WAITING，不消耗名额。可以在五分钟批准期内重新生成上述合成副本，再对原 Run 做本地校对。Linux 同样使用 `labmoor --home STORE queue ...`，路径按本机规则填写。

## 声明与来源

- [TOML](../examples/queue.toml) 至多 16 KiB。`project` 为绝对路径或相对声明文件的目录，不含上级段。需有真实 .git 目录。与私有存储分开。`tracked` 和 `untracked` 是精确文件列表，拒绝缺失和被忽略项。限 64 个小文本文件，单件 256 KiB，总量 1 MiB，沿用 P03 拒绝敏感文件、链接与路径碰撞的规则。`entry` 必须是已选 .py 文件。`argv` 为至多 64 个独立字符串，不拼 shell。私有计划和 JSON 可能含路径和参数，禁止传入凭据或公开原始输出。
- 指定 1–32 个 `hosts`。硬约束为 `cpu` 正整数核心数、`memory_mib` 正整数、`gpu_count` 0–32 和每卡 `min_free_mib`。CPU 任务将两个 GPU 值设为 0。可选 `gpu_uuids` 为空或列出准确数量的唯一 GPU UUID。`preferred_hosts` 必须是声明主机子集。`max_attempts` 为 1–16，含首次。`max_age_seconds` 为 1–300，默认 60。有效期上界不含等号。
- 省略 `--observations` 时仅读取已登记直接连接的 P01 私有缓存。复核原范围许可、信任摘要、凭据文件身份、profile 和两类隔离标记。观测来源为 `p01-cache`，不读取私钥或访问网络。reachable 仅反映上次缓存的成败。CPU 和内存是观测到的容量，未验证实时空闲量。缺失或失败不得假定正常。当前不导入受管路径。没有巡检权限时拒绝该候选。
- 显式 `--observations` 仅接收[合成 JSON](../examples/queue.synthetic.json)，至多 256 KiB、32 个节点、每节点 32 卡。`source` 固定 synthetic，profile 为 64 位小写十六进制，身份、信任、隔离、授权与网络均为模拟。时间采用 UTC 秒精度 `+00:00`。可缺少或给 null 的资源值按未知处理。相同私有目录内两种来源分别核算预留，合成不能替代库存或转为提交。
- 可选环境约束 `environment` 为指纹 SHA-256，合成观测对应字段为 `{"fingerprint":"…","verified":true}`。`resources` 至多 32 个包含 kind（dataset 或 model）、id、version、sha256 的记录，按 kind 和 id 唯一。只比较明示值。缓存没有此种可执行证明。缺项、错版、指纹或兼容性不符均拒绝。即使合成值完全匹配，仍报告 `ENVIRONMENT_BINDING_UNSUPPORTED`、`RESOURCE_BINDING_UNSUPPORTED` 或 `GPU_BINDING_UNSUPPORTED` 等适用的 Runner 缺口。[P04 Core](evidence/P04/acceptance.md) 不授予远端执行能力。

## 解释与状态转换

`--json` 返回 `schema_version=1`、成功操作的 `queue_version=1` 和 `execution=not_submitted`。`ok` 表示操作本身完成。先看计划的 `selected`、`selection_reason` 及每台的 `status`、`blocked`、`waiting`、`observed`、`available`、`reservations` 和 `rank`。无可绑定候选时 selected 为 null，保留原因。结构或输入错误沿用 CLI 的 error.code，审批或状态冲突通常退出 3，存储和完整性错误通常退出 5。 有生产意图的单项视图另含 `queue_cpu` 并报告对应 `execution`。列表顶层仅说明本地命令本身。

1. 候选顺序为 ELIGIBLE、WAITING、BLOCKED。同级按偏好列表位置、所选卡最低可用显存降序、扣除本地预留后的 CPU 和内存降序、host ID 升序。选卡优先未预留、已知且显存高者，同分按 UUID。暂缺可用显存、观测过时、网络不可用或合作预留冲突可等待。不可用的主机身份、信任、许可、设备集合、兼容条件或容量不足不能作为有效选择。缺少足够可绑定 UUID 的等待节点不能入队。
2. `plan` 在本地保存预览，`explain PLAN` 读取原始决策，不表示当前资源。`enqueue PLAN --confirm DIGEST` 仅确认一次本地冻结及限额内手工预留。批准前后重读工作区和声明，选定主机变化、输入改变、确认错误或超期拒绝。按快照摘要发布并复读校验，随后在同一 SQLite 写事务消费批准、入队与审计。重复消费返回已有 Run。冻结后独立于工作区。
3. `list` 和 `show RUN` 返回上次检查和当前时间窗口，不主动刷新。`reconcile RUN` 重验本地快照、固定目标和观察源。`reserve RUN --number N --confirm DIGEST` 在事务内重查，不重排、换卡或换机。可用时创建唯一未发送的本地 Attempt 和合作占用。次数从 1 递增，重复号不重占。WAITING、BLOCKED 均不分配。状态为 RESERVED 时仍需看 `resource_state` 和 `approval_in_window`，不得据占位推断资源仍满足。
4. 交互执行 `release RUN --attempt UUID` 仅释放已知未发送的当前预留，不返还次数，达到上限进入 EXHAUSTED。批准过期禁止新预留，不隐式释放已有占用。`cancel RUN` 仅取消未提交的排队或预留项。`hold RUN --attempt UUID` 用于保守隔离可能已发送的当前 Attempt，进入 AMBIGUOUS。它不能证明曾经提交。该状态保留原主机、设备与占用，禁止取消、释放和重试。校对只提示原尝试，须另行查明回执。没有伪造终态或改派接口。
5. 预览与队项分别存入原 `execution/ledger.sqlite3` 的 queue_plans、queue_runs，审计沿用 audit。旧 plans、runs 无新增远端提交记录。备份可信私有目录及 snapshots，禁止单独回滚批准。单控制端，SQLite 串行写，无跨控制端排它保证。摘要检测意外损坏，不能防同账户篡改或伪造。

## 观测顺序与别名

同一计划只接受原来源、主机、profile、模式及授权绑定的可信观测。P05-D 在 `queue_order` 按 Run 和端点绑定保留时间与样本摘要，兼读原入队计划的旧记录，合并队项内的复检记录。即使 GPU 更换、容量不足或兼容性失败也更新顺序。更早的样本以 `OBSERVATION_ROLLBACK` 拒绝。同秒内容不一致标记 `OBSERVATION_CONFLICT`，须等严格更新的可信观测。旧队项若只有时间而无摘要，同样要求更新。缺时间、未来、非可信、隔离或绑定不符不得推进。只读展示不采样。不同 Run 的顺序独立。

主机 ID 忽略大小写判重，批准仍按原值匹配。直接库存中相同规范地址保守合计 CPU 和内存，不因端口、账号或别名重复分配。旧预留缺地址时保守计入该来源全部主机。合成来源用相同 profile 归组。两种来源分别核算，同一来源中 GPU UUID 跨主机忽略大小写占用。不会解析 DNS 或推断不同地址是否同机，真实别名关系须由操作者核实。

## P05-D · 修订冻结队项的放置

[ADR-0018 提案](adr/0018-placement.md)限更换本机队列中的决定。原主机不可达不触发转单。操作步骤如下。

1. `queue show RUN --json` 查看原决定。只允许 QUEUED、未花连接、有剩余次数、从未创建执行意图的队项。已知未发的手工预留需先单独释放，消耗照计。AMBIGUOUS、PREPARING、IN_FLIGHT 和有过上传或提交意图的历史均阻止修订。
2. `queue replan RUN --host HOST --json` 指明原声明内的主机，读取冻结字节、原来源的当前本地观测及协作占用。原声明与工作树可以已移除。可明确选择排名较低的合格主机。也可在同一主机复选自动分配的卡，必须得到不同目标。声明指定的 UUID 不可改。无变化返回 `NO_ELIGIBLE_CHANGE`，不合格返回首个拒绝或等待原因。
3. `queue explain PLAN --json` 核对新旧目标、完整输入、候选、时效、前版和消耗。`queue revise RUN --confirm DIGEST --json` 使用**新** plan_digest，私有终端输入 `REVISE RUN`（替换实际编号）。新批准独立于已消费的入队批准，窗口至多 300 秒，受选中样本时限约束。交互前后重算整份提案，任何差异均须重新预览。修订在写事务内归档前版与旧授权，清空当前执行预览和能力，保留 Run、原快照、尝试和计量。`placement_history` 列出旧计划号，可逐个 explain。旧版客户端不得混写。
4. 预留使用新摘要与下一编号。[生产 CPU](21-queue-cpu.md) 须独立重新授权、预览与批准。之前核定的连接上限不得上调。此处无 SSH 或自动刷新。`ELIGIBLE` 不能代替 GPU、环境或数据执行合同。

GPU 以完整物理 UUID 规划，不接收 CUDA 序号。直接 P01 需具备 GPU 范围，缺总容量等待。声明范围内不同地址组报告同 UUID，或别名对同一 UUID 同时报告矛盾容量时，相关候选均被 `GPU_IDENTITY_CONFLICT` 阻止。预留时重新检查，不因资源减少自行替换卡。缓存只记录采样瞬间，协作占用不约束其他进程。
