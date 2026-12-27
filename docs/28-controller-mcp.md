# 本机合成研究的 MCP 协作

[controller/1](adr/0055-local-controller.md) 的 MCP 委托限于独立候选根上的内置 CPU 分类实验。
[手工导入的指标资料](32-local-measurements.md)及其[比较结果](33-measurement-comparison.md)仅供本机操作员使用。
七种 MCP 角色均不能列举或读取这些内容。
每个 stdio 进程使用一份限时的本机授权，范围为一个项目、一份封存报告、一份已入队网格的一个指标或一次分轮搜索。
工作台、CLI 和这些进程使用同一控制器。
旧版[静态摘要与限时共享](24-local-agent.md)和[受托单机实验](25-reviewed-studies.md)
保留原命令和原权限，不能用作本接口的授权。

## 操作员配置

在本机启动隔离候选控制器并登记合成项目。下例假设 `$Python` 是候选安装中 Python
的绝对路径，`$Root` 是该控制器的私有根。先核对 `target` 为 `local-cpu`，再选择
登记 ID。若要让两个客户端独立撤销，请分别签发。

```powershell
& $Python -I -B -m labmoor controller --home $Root health
& $Python -I -B -m labmoor controller --home $Root projects
& $Python -I -B -m labmoor controller --home $Root grant --project PROJECT_ID --role read --seconds 900
```

签发后，将 `grant.id` 填入可信客户端的**私有**配置。此公开引用用于在本机定位凭据。
不要复制凭据文件、浏览器配对文件或控制器到客户端目录或其他机器。同一系统账号的
其他程序可能自行读取本机文件。工具约束只覆盖这个 MCP 通道。启用前应确认模型
提供方可以接收下述信息。LabMoor 不会替用户配置模型或发送会话。

以下为 Codex 0.177.4 的本机配置示例，Windows 可用正斜线写绝对路径。按需放行
已授权的工具。去掉某项客户端限制不会扩大服务端权限。

```toml
[mcp_servers.labmoor_controller]
command = "PRIVATE_INSTALLED_PYTHON"
args = ["-I", "-B", "-m", "labmoor", "controller", "--home", "PRIVATE_CANDIDATE_ROOT", "mcp", "--grant", "GRANT_ID", "--legacy"]
startup_timeout_sec = 25
tool_timeout_sec = 30
```

默认沿用现有 stdio 的 `2026-07-28` 逐请求协商，以及 `2025-11-25`、
`2025-06-18`、`2025-03-26` 三个初始化版本。最后一版仅返回 JSON 文本。
本机 Windows 实测 Codex 0.177.4 将 `server/discover` 的回复识别为工具结果，
启动失败。显式 `--legacy` 让发现请求得到 `-32601`，拒绝逐请求模式，
该客户端随后使用 `initialize` 协商到 `2025-06-18`。支持逐请求模式的客户端
可以省略此选项。不会根据客户端名字自动降低协议版本。

## 权限与结果

| 角色 | 可执行的动作 |
|---|---|
| `read` | 读取本项目的所有合成计划、任务、事件、指标和对比结果 |
| `prepare` | 可向本项目起草，从 dev15 起可送审本人草稿，每份授权最多创建 64 个草稿 |
| `execute` | 可读取、起草、送审本人草稿（dev15 起）和提交此项目中任意已批准且未过期的普通计划 |
| `submit` | 可读取整个项目，仅能提交一份已指定且未过期的普通计划，没有起草权限 |
| `report` | 从 dev13 起，只读一份已封存报告的数值、曲线及配对结果。无项目读取权限 |
| `watch` | 从 dev18 起，限[一个已入队网格和一个指标](38-plan-watch.md)。只读曲线、进度、目标结果，无项目读取权限 |
| `race` | 从 dev23 起，[只观察一次分轮搜索](43-race-observation.md)的进度、预算、晋级依据和该指标曲线，无项目读取权限 |

申请时长为 60 至 86,400 秒。`submit` 还受本次审批期限约束，实际剩余时间可能更短。
客户端不能自行批准、续期、签发、改项目、停止服务、
取消任务、切换运行目标、选择文件或执行命令。若多个执行者不应互相消费批准，
应使用不同项目或只给其中一个客户端 `execute`。共用授权也会共用撤销、写入预算和请求键。

单项暂缓、调度优先级、续算、保存和导出报告及本机诊断由操作员管理。
dev17 的报告筛选和本机 Trainer 转换同样仅限操作员。dev19 的[研究预留核对](39-research-recovery.md)也不增加任何 MCP 工具。
dev20 的[本机多组比较](40-measurement-cohorts.md)同样只对操作员开放。
dev21 的[分轮搜索](41-bounded-racing.md)由操作员单独审阅。原项目权限仍可读取
本项目的普通计划、任务和已授权进度。四种项目角色都不能查看搜索决定，所有角色都不能启动、晋级或关闭搜索。
dev22 的[单对象核对与批次建议](42-transfer-review.md)仍由原研究工作台或操作员终端发起。
四种项目角色均不能访问封存报告或报告内的配对结果。
受托签名调用以及 MCP 均不返回队列明细 `dispatch`、`queue`、运行环境摘要、
续算血缘、排程和报告事件。已授予的项目仍能读取审批优先级与任务原状态。
任务在 QUEUED 状态停留时，联系操作员核对依赖、单项暂缓和服务模式。
续算任务仍在所属项目提供已授权的进度和指标，
不能用原 execute 权限发起或消费续算。恢复工具不会将原授权转到新控制器。

dev16、dev17 的 stdio 可凭各自的原有授权连接 8006、8007、8008 服务。8006 沿用旧工具和参数，不提供送审或新筛选。
dev18 至 dev20 的 stdio 支持 8006 至 8009。dev21、dev22 的 stdio 支持 8006 至 8010。
dev23 和 dev24 的 stdio 支持 8006 至 8011。8009 至 8011 服务支持 `watch`，只有 8011 支持 `race`。
8007 至 8011 的项目角色工具相同。
[参数模板](35-grid-templates.md)由操作员管理。
项目角色可以按原权限查看新草稿的参数，无法获取模板名称、版本、引用或保存事件。
8001 至 8005 请使用原版适配器。始终按对应安装的工具清单调用。

所有工具名均带 `labmoor_controller_` 前缀。每次 `tools/list` 都复核服务与授权。
客户端启动时根或授权无效会退出，运行中撤销会阻止后续调用。下表只适用于项目角色。

| 后缀 | 参数 | 结果或用途 |
|---|---|---|
| `health` | `{}` | 服务和启动实例标识的前 16 位、包版本、构建摘要、角色、项目、过期时间、容量和服务状态 |
| `projects` | `{}` | 授权项目的 ID、内置程序摘要和登记时间 |
| `plans` | 可选 `before`、`limit`。从 8007 起增加可选 `plan`、`review_state` | 按新到旧查看参数、摘要、批准状态和有效期，从 8007 起返回 `review` |
| `request_review` | `request`、`plan`、`digest`、`revision`、`intent` | 仅 8007 至 8011 的 prepare、execute。向操作员[送审自己起草的计划](34-plan-review.md)，无批准权 |
| `tasks` | 可选 `before`、`limit` | 合成任务、Run、Attempt、计划、参数、依赖、进度、最后指标和状态 |
| `task` | `task`，可选 `after`、`limit` | 从指定 epoch 之后读取训练点及本机检查点摘要 |
| `events` | 可选 `after`、`limit` | 从全局序号之后读取可见事件。跨项目过滤会使序号不连续 |
| `compare` | `tasks` 为 1 至 16 个任务 ID | 按学习率与轮数分组，保留缺失、实际 seed 数、均值、样本标准差和证据摘要 |
| `draft` | `request`、`seeds`、`rates`、`epochs`，可选 `priority`、`after` | 保存本机合成实验的精确参数网格。此处 `after` 是必须先成功的同项目任务 ID |
| `enqueue` | `request`、`plan`、`digest`。从 8007 起还可指定当前批准的 `revision` | 一次性消费批准，短请求返回队列任务 ID。计算由服务继续执行 |

`plans` 和 `tasks` 每页上限 20，`task` 和 `events` 上限 50。将 `next` 作为下次的
`before` 或 `after`。查询历史时 `next=null` 表示本次读完。事件流用 `more` 判断是否
还有这一批的后续页，记住最后的 `next` 供重连。单行请求最多 16 KiB，响应最多
64 KiB。返回内容有 `untrusted=true`。项目名、授权 ID、操作者标识、文件路径、
原始日志和任何凭据均不会作为工具结果发给模型。合成标识、参数和数值可关联同一项目
的其他记录，已经披露的信息无法通过撤销收回。

在「Agent 授权」按页核对，或使用 `grants --limit 20`，再将非空 `next` 传给
`grants --limit 20 --before N`。8006 至 8011 保留无参数的小列表，过大时提示
`PAGINATION_REQUIRED`。一份控制根最多保留 512 份授权，撤销或过期不重置计数。
凭据写入失败、收到 `GRANT_ROLLBACK_UNCONFIRMED` 或丢失响应时，先核对原根、
授权列表与事件。请勿手改 credentials 目录或用新的请求值重签。相同请求的历史
回执不能证明授权现在有效。异常断电可能留下没有台账记录的文件，本机接口不会接受它。

## 仅观察一份网格

操作员先核对参数、计划摘要、指标和阈值，再按[计划观察](38-plan-watch.md)签发 `watch`。
这种角色不能读任务列表、项目、其他指标，也不能变更服务或计划。有效时只有三个工具。

| 完整工具名 | 输入与返回 |
|---|---|
| `labmoor_controller_health` | 空对象，返回授权范围、控制器契约、版本和到期时间 |
| `labmoor_controller_watch_status` | 空对象，返回同一计划的参数、当前进度、暂缓状态、目标与证据摘要 |
| `labmoor_controller_watch_curve` | `seed`、`rate` 指定一项，`after` 为上页的 `next`，`limit` 为 1 至 50，返回逐轮值 |

权限在读取前后均须有效。没有新的记录时不要循环发送请求，服务中断后先核对原根。

## 仅观察一次搜索

使用单独的 `race` 授权。它跟随同一次批准的后续轮次，不能跨到相同参数的另一次批准。
工具仅有 `labmoor_controller_health`、`labmoor_controller_race_status` 和
`labmoor_controller_race_curve`。先核对 `search_ref`，再指定已存在的轮次、种子与学习率。
[授权、配置和分页示例](43-race-observation.md)说明如何复核晋级依据和撤销访问。
关闭搜索、停止服务、授权过期是三件不同的事。

## 仅共享一份封存报告

适用 dev13 至 dev24，schema 8006 至 8011。若只需复核一份[历史报告](31-controller-reports.md)，
选择 `report`。项目 `read` 还会披露后续任务和任务标识。需要分别撤销时，请分别签发。

在「历史报告」中查看已保存的报告，在「仅共享这份报告」中填写 1 至 1440 分钟，
点击「核对共享范围」。核对项目、报告 ID、完整 SHA-256、样本数、计入与缺失、
有效期，再「签发只读授权」。在「Agent 授权」中取授权引用，使用上方私有配置。

也可在 CLI 先查列表和报告，核对 `report.project`、`report.id` 和 `report.sha256`。
将这三个值分别填入最后一条命令。不要用输入或 CSV 摘要替代完整报告摘要。

```powershell
& $Python -I -B -m labmoor controller --home $Root reports --project PROJECT_ID
& $Python -I -B -m labmoor controller --home $Root report --report REPORT_ID
$Issue = [guid]::NewGuid().ToString('N')
& $Python -I -B -m labmoor controller --home $Root grant --role report --project PROJECT_ID --report REPORT_ID --digest REPORT_SHA256 --seconds 900 --request $Issue
```

核对 `grant.snapshot` 后，给客户端配置 `grant.id`。只有以下四个工具，均无需传入
授权、项目、报告或任务 ID。每次读取都应核对 `report_sha256` 和 `expires`。
只有操作者拿到原报告，工具返回的摘要可供双方核对，不能据此重建或验证原文件。

| 工具后缀 | 参数示例 | 读法 |
|---|---|---|
| `health` | `{}` | 核对角色、版本、目标和报告摘要。无项目、控制器标识、构建摘要或队列状态 |
| `shared_summary` | `{}` | 查看保存时间、终态、末点和分组统计。`sample` 从 1 编号，只在这份报告中有效 |
| `shared_series` | `{"sample":1,"limit":2}` | 读取完整或部分曲线。可选 `limit` 为 1 至 20，默认 20。下页把 `next` 作为 `after`，直至 `null` |
| `shared_paired` | `{"epochs":3,"baseline":40,"candidate":80}` | 选同一目标轮次、两种不同学习率。按种子列出候选减基线的差值和未配对原因 |

先查看分组再替换示例参数。学习率为 `rate / 1000`，40 表示 0.04。
曲线保留续算时复用的前缀，未记录的轮次不补值。分组仅计成功终态的末轮。
配对还要求两侧均为运行环境可核对的直接训练。差值中的损失单位为 nat，
准确率、F1 和 UAR 使用比例。缺失不计零，少于两对时样本标准差为 `null`。
统计由当前应用按封存证据计算，仅用于描述这份合成报告。

授权和撤销留有记录，每次读取不会单独记账。撤销后其他独立授权仍然有效。
摘要和数值可能与已知实验关联，已披露的数据无法撤回。详见
[单份报告授权提案](adr/0067-frozen-report-access.md)。

## 仅委托一份计划

在「草稿与审批」核对一份普通网格并批准。不要先把它入队。选择「委托入队」，
核对项目读取范围、计划摘要和截止时间，签发后从「Agent 授权」复制引用。使用
上方配置，将 GRANT_ID 替换为该引用。需要审查项目读取范围时逐项目分别授权。
同一项目中其他已有 execute 权限的客户端仍能先提交，只有一方会消费成功。

也可以使用 CLI。先在输出中检查计划为 APPROVED，核对项目、计划、digest、
expires、种子、学习率和目标轮数。替换示例中的值，并在请求发送前保存请求键。
`--approved-until` 可防止在操作期间发生的重新审批被当作原批准。

```powershell
& $Python -I -B -m labmoor controller --home $Root plans --project PROJECT_ID
$Issue = [guid]::NewGuid().ToString('N')
& $Python -I -B -m labmoor controller --home $Root grant --role submit --project PROJECT_ID --plan PLAN_ID --digest PLAN_SHA256 --approved-until APPROVAL_EXPIRY --seconds 180 --request $Issue
```

本角色的 `health.permit` 返回 plan、digest、approved_until 和审批事件号
approval。Agent 先在 plans 核对组合范围、状态和期限，再使用 permit 的两个精确
值调用 enqueue。若计划被别人消费则会拒绝。收到原始回执后，立刻保存任务 ID
用于查询。补交不同计划、创建草稿、发起续训均不在此角色权限内。撤销和到期
先于相同请求的回执读取。若需继续观察可另行签发只读授权。参见
[单计划授权提案](adr/0064-approved-plan-grant.md)。

## 项目协作工作流

1. 通过 `health` 核对自己的角色、项目和过期时间。用 `projects` 查看内置程序摘要。
2. 让准备客户端调用 `labmoor_controller_draft`。每个写入意图使用新的 32 位小写
   十六进制 `request`，示例中的占位符需替换。每个学习率为千分之一单位的整数，
   例如 50 对应 0.05。下例创建四个组合。

   ```json
   {"request":"NEW_32_HEX","seeds":[3,7],"rates":[50,70],"epochs":3}
   ```

3. 操作员在可信工作台或 CLI 独立核对项目 ID、内置代码摘要、草稿来源、参数、
   资源和依赖，确认整个网格是否可以执行。批准仅对指定的计划和摘要生效。批准前
   调用 `enqueue` 返回 `APPROVAL_REQUIRED`，到期后须操作员重新核对。
4. 执行客户端用 `plans` 取得已批准的计划和摘要，再调用 `labmoor_controller_enqueue`。
   同一项目内的多个客户端可以竞争，只有一次消费能形成这一批任务。保留原
   `request`、`plan` 和 `digest`。同一授权、同键、同参数返回原回执，不能用原回执
   判断当前执行状态。异内容同键返回 `REQUEST_CONFLICT`。
5. 用 `tasks`、`task` 和 `events` 跟踪原任务。若连接中断、响应不完整或授权变化，
   先在原控制器上检查计划和任务，勿用新键或另一控制器补交。服务重启后核对
   `controller_tag` 未变、`instance_tag` 已变，再查看原 Attempt。授权撤销不会
   中止已经入队的工作。记录缺失、服务不可用和任务终态是不同情况。
6. 用 `compare` 汇总。仅成功终态的最终 epoch 计入统计。样本数不足时标准差为
   `null`，留意不完整、单 seed、轮数不同及 seed 不配对的提示。合成结果不代表
   实际科研任务的效果。完成后由操作员撤销，并移除不再使用的客户端配置。

```powershell
& $Python -I -B -m labmoor controller --home $Root revoke --grant GRANT_ID
```

## 复验

在仓库根用已安装候选的 Python 运行下列脚本。它新建临时控制根和两个合成项目，
启动四个真实 stdio 进程，检查竞争消费、去重、越权、停机重开、独立撤销、
增量进度及四项实际 CPU 任务的结果。可选的 `--codex` 使用隔离目录、临时只读
线程和本机不可用的模型地址。不会发起模型回合，也不修改日常配置。

```powershell
& $Python -I -B tools/check-controller-mcp.py --require-wheel --codex (Get-Command codex.exe).Source
& $Python -I -B tools/check-report-mcp.py --require-wheel --codex (Get-Command codex.exe).Source
```

Windows 开发解释器已用 Codex 0.177.4 分别调用 execute 的九个工具和 submit 的
八个工具，新增一项真实的合成 CPU 任务。错误计划、重复消费和撤销后访问被拒绝。测试不涉及真实研究服务器、外部模型或生产控制根。

第二条命令另建临时控制根，核对同项目两份报告、两个独立 stdio 进程、重开与撤销。
可省去 `--codex` 及其参数。见[四个报告工具的实测记录](evidence/P08/report-share-mcp.md)。
