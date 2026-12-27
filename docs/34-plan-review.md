# 计划送审、拒绝和撤回批准

适用 [dev15 和 dev16 本机控制器](27-local-controller.md)的合成根 8007 和 8008。
从[参数模板](35-grid-templates.md)创建的新草稿也须独立审阅。登记项目只使用内置分类程序。
如果希望助手提出几组实验供你挑选，签发项目 `prepare` 即可。此角色可以看项目历史、
保存草稿并送审，不能启动任务。送审只在本机登记，没有外部通知。

## 在工作台挑选一份实验

1. 在「项目登记」创建一个试用项目。打开「新建实验」，选择这个项目，输入种子
   `17,23,41`，学习率 `0.05,0.1`，轮数 `40`。保存草稿后查看 6 个组合。
2. 在「草稿与审批」选「送审」，目的选「参数扫描」。如果计划由助手创建，
   也可以让它用自己的授权送审。目的还可以是建立基线、复现实验或后续实验。
3. 按项目和审阅状态「已送审」筛选，或粘贴完整的 32 位计划 ID 查找。
   核对决定版本、目的、提交时间和参数。打开详情，检查程序、来源、优先级、
   依赖和任务数。需要改参数可「拒绝」并选择原因，然后「复制为新草稿」。
   关闭原计划不会删除记录。复制后请重新核对依赖，普通草稿不会延续检查点进度。
4. 确认无误再批准。有效期为 300 秒，只能入队一次。需要先观察队列时，
   在总览暂停调度。若不准备启动，选「撤回批准」。撤回同样会永久关闭计划。
   等待审批到期只会暂停入队，操作员仍能重新批准或撤回。
5. 入队后打开「任务中心」核对实际任务。撤回和入队同时发生时只会有一方成功。
   已入队的任务要逐项处理。需要取消时核对最终状态，发出请求后仍可能先完成。
   调度暂停时，已领取的任务可继续执行。

| 审阅状态 | 此时可以做什么 |
|---|---|
| DRAFT 草稿 | 送审、直接批准或拒绝。来源或环境不再匹配时先核对阻止原因 |
| REQUESTED 已送审 | 操作员按当前版本批准或拒绝。无需先取消送审 |
| APPROVED 已批准 | 入队、撤回，或单独授权助手提交指定的普通计划 |
| EXPIRED 批准已过期 | 操作员复核后重新批准或撤回 |
| CONSUMED 已入队 | 查看原任务。原计划不再接受批准、撤回和第二次入队 |
| DECLINED 已拒绝 | 只保留决定，可另起草稿 |
| WITHDRAWN 已撤回 | 包括原批准期限内也不可再次使用的计划，可另起草稿 |

「服务与诊断」的 `queue.plans` 计数与计划的 `state` 对应。
`requested_reviews` 包含在 DRAFT，`expired_approvals` 包含在 APPROVED。
状态筛选和接口的 `review.status` 将这些子集分别列出。已关闭计划单独计数。
诊断不列出计划 ID、送审目的或关闭原因。

## 用 PowerShell 逐步复核

先按[独立 CLI](27-local-controller.md#独立-cli)配置 `Invoke-LabMoorCandidate`。
下面的示范只送审并拒绝一份草稿。按区块执行，先查看每一步返回。
名字已经登记过时请另选一个新名字。学习率在 CLI 按千分之一填写。

```powershell
$p = (Invoke-LabMoorCandidate register --name 'Review example' | ConvertFrom-Json).project
$d = (Invoke-LabMoorCandidate draft --project $p.id --seeds 17 23 41 --rates 50 100 --epochs 40 | ConvertFrom-Json).plan
$first = (Invoke-LabMoorCandidate plans --plan $d.id --review-state DRAFT | ConvertFrom-Json).items[0]
$first | Format-List
$first.review | Format-List
```

核对草稿后为送审操作生成一次请求 ID。若应答中断，先查当前状态。
重试相同决定时只使用原请求 ID 和原参数。

```powershell
$send = [guid]::NewGuid().ToString('N')
Invoke-LabMoorCandidate review-request --request $send --plan $d.id --digest $d.digest --revision $first.review.revision --intent SWEEP
$pending = (Invoke-LabMoorCandidate plans --plan $d.id --review-state REQUESTED | ConvertFrom-Json).items[0]
$pending.review | Format-List
```

确认不执行这份草稿时才运行以下命令。`PARAMETERS` 表示需调整参数。其他原因为
`CAPACITY`、`DUPLICATE`、`SCOPE`、`OTHER`。两种关闭操作均不可逆。

```powershell
$close = [guid]::NewGuid().ToString('N')
Invoke-LabMoorCandidate review-close --request $close --plan $d.id --digest $d.digest --revision $pending.review.revision --decision DECLINE --reason PARAMETERS
Invoke-LabMoorCandidate plans --plan $d.id
```

另一份已批准、尚未消费的计划可以用 `review-close --decision WITHDRAW`。
同样指定计划 ID、摘要、当时的批准版本和关闭原因。批准已送审计划必须指定
`--revision`。随后重新读取 `plans` 得到批准的版本，入队及签发 `submit`
时可用这个新版本锁定决定。过期后重批会再产生新版本。
看到 `REVIEW_CHANGED`、`REVIEW_REQUIRED` 或 `REVIEW_CONFLICT` 时，
重新查看完整内容并另作决定。旧回执只证明当时的操作，不能用来推断当前权限。

## 让助手送审

按 [MCP 配置示例](28-controller-mcp.md)启动一个 `prepare` 客户端。在工具清单确认
`labmoor_controller_request_review` 存在。以下为可交给助手的示例任务。

> 只在授权的合成项目内操作。先查看服务模式和现有计划。用种子 17、23、41，
> 学习率整数 50、100，40 轮创建一份草稿。只送审，目的为 SWEEP。返回计划 ID、
> 摘要、组合数和最新审阅状态，遇到错误或范围不符就停止写入。

1. `labmoor_controller_draft` 返回计划。用它的 ID 查询 `labmoor_controller_plans`，
   参数为 `plan` 和 `review_state=DRAFT`。从唯一结果的 `review` 取
   `plan`、`digest`、`revision`，保留原值。
2. 将这三个字段、单独的新 `request`（32 位小写十六进制）和 `intent` 交给
   `labmoor_controller_request_review`。目的限 `BASELINE`、`REPLICATION`、`SWEEP`、
   `FOLLOW_UP`。按计划 ID 重查最新状态。筛选先于分页，空页不能证明已拒绝。
3. `prepare` 和 `execute` 只能送审本授权创建的草稿。操作员可以送审项目内草稿。
   任何 Agent 都不能批准、拒绝或撤回。`execute` 仍可消费项目内所有有效的普通批准。
   只允许提交指定计划时请用 `submit`。这两个角色都能读取项目。
   若只分享一份封存报告，使用 `report`。

关闭计划后仍需单独撤销不再需要的授权。停止应用、重开原根保留历史和原有期限。
从[停机备份恢复](30-controller-backup.md)到新根则重置尚未消费的批准，
保留已送审与已关闭的决定，撤销原有授权。服务初始保持停机，启动后调度暂停。
旧 SSH 研究项目、Runner 和既有受托实验沿用原来的审批流程。
