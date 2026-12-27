# ADR-0074 · 单个已入队网格的限时观察和目标核对

状态 proposed，dev18 候选。延续 [0064](0064-approved-plan-grant.md)、
[0067](0067-frozen-report-access.md) 和 [0071](0071-report-screening.md)。
研究者希望在不分享整个项目时让助手跟踪一组实验。单份报告只能在实验结束后分享。
新增角色仅可观察，达到目标也不改变后台任务。

## 签发与存储

controller/1、local-cpu、schema 8009。加入按 grant_id 唯一的 grant_watches，列
`grant_id,plan,digest,metric,threshold`。保留之前表、事件及请求格式。
旧根 8001 至 8008 仍用原应用启动，停机导出再另选新根恢复。所有旧授权关闭，
保留历史。8009 不向下就地迁移。无环境、依赖、Runner 或研究模式变更。

操作员先调用只读 `plan-watch`，给出 `plan,digest,metric,threshold`。
仅支持已入队 CONSUMED 的内置直接训练网格，拒绝续算。指定的唯一主指标
`accuracy,f1,uar` 越高越好，`val_loss` 越低越好。threshold 为整数千分数，
比例取 0–1000，损失取 0–1000000。例如准确率门槛 0.825 传 825。
可在任务进行中或结束后查看，门槛可在看到部分结果之后设定，不能视作实验预注册。

操作员核对后另行 `grant`，给出 `project,role=watch,seconds,plan,digest,metric,threshold`
和请求标识。有效期 60–86400 秒。核对计划摘要、项目、完整参数网格、唯一在先的
CONSUMED 事件及任务身份。签发回执加 `watch={plan,digest,metric,threshold}`。
沿用授权底表 read，和 permit、snapshot 互斥。依据完整的逻辑范围校验签发、
撤销及重放证据。始终由服务核验绑定、事件、期限、撤销与凭据，损坏不能降级为 read。
不改变老授权的权限和工具表。不新增长连接、轮询或逐次读取事件。

## 读取与边界

仅 watch 角色可调用 `health`、`watch-status`、`watch-curve`，不能读项目、
计划、任务标识、事件、其他指标、其他实验、报告、导入文件、检查点和模板，
不能提交、送审或修改。health 仅含 api、schema、target、version、build、
controller、instance、at、role、expires、plan_digest、metric、threshold。
MCP 不显示 build、controller、instance，仅提供 `controller_health`、
`controller_watch_status` 和 `controller_watch_curve`，调用前后核对范围。
操作员只读 `plan-watch` 和 watch 的无参数 `watch-status` 同一实现，返回 `{watch}`。
只有操作员另外持有计划和任务 ID，沿用原详情、报告与审批入口。服务端每次在
同一事务重新核对任务组合、计划、状态变化与最新数值来源，不能静默跳过缺失组合。
操作员的 `tasks` 增加可选 `plan` 精确过滤，可与项目、状态、暂缓及游标取交集。
用于按种子和学习率进入原任务或全选一份计划进行比较。无匹配返回空页。
受托方不增加筛选参数。观察响应始终不带原任务编号。

- watch 字段为 `format=plan-watch-1,plan_digest,metric,threshold,direction,epochs,
  total,finished,succeeded,held,completed_epochs,total_epochs,verdict,next_step,
  groups,trials,evidence`。direction 为 maximize 或 minimize。finished 包括所有终态。
  completed_epochs 为已记录轮数之和，total_epochs 为计划总轮数，取消不补齐进度。
  evidence 是除自身外上述响应的规范摘要，不含时间。状态变化时重新读取。
- trials 按 rate、seed 升序，每项仅含 `rate,seed,state,epoch,held,value`。
  value 为该组合最新轮指定指标，尚无记录则为空。held 为当前是否人工暂缓。
  groups 按 rate 升序，仅含 `rate,n,mean,stdev,reached`。n 为该档成功组数。
  仅当全部成功、运行时可核验且每档至少两个种子时提供均值、样本标准差及
  reached 布尔值，否则三者为空。仅用最终轮，比较未舍入均值，等于门槛算达标。
- verdict 和 next_step 依次判断。仍有在途为 IN_PROGRESS 和 WAIT，有暂缓时改为
  REVIEW_HOLDS。终态含任一未成功为 INCOMPLETE 和 CHECK_TRIALS。
  缺运行时凭证为 UNVERIFIED 和 CHECK_RUNTIME。种子不足为 INSUFFICIENT_SEEDS 和
  ADD_SEEDS。至少一档达标为 MET 和 REVIEW_RESULTS，全部未达为 MISSED 和
  REVISIT_GRID。只提供描述性建议，不推断显著性，不触发早停、重试或新实验。
- `watch-curve` 接受 `seed,rate` 和可选 `after,limit`，从 0 起读取后面的轮次，
  默认 20、最多 50。只返回 `{curve:{plan_digest,metric,seed,rate,points,next}}`，
  points 为 epoch、value，末页 next 为空。无此组合拒绝。按页复核授权、
  进度和完整历史。不会把所有数值轨迹塞入一次请求。
- 无效字段或范围 INVALID_REQUEST，计划未入队或为续算 WATCH_UNAVAILABLE，
  摘要不符 INPUT_CHANGED，证据缺损 WATCH_CHANGED 或原有核验错误。
  角色范围不符 PERMISSION_DENIED，MCP 不能以错误详情探查其他对象。

以断开重连、暂缓/取消、混合客户端、过期撤销、备份与历史恢复、授权篡改、
多种子与临界值检验新能力。角色启用、工具菜单及兼容性按实际服务结构选择。
已有应用不能启动 8009。跨版本同一控制根只允许离线读取或恢复到新目录。
