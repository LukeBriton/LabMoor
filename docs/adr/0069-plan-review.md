# ADR-0069 · 草稿送审、明确拒绝和批准撤回

状态 proposed，dev15。现有草稿能获批和入队。操作者很难从多个项目草稿中找到明确
请求审阅的项。若误批，只能等待期限过去或逐个撤销委托。拟保留 controller/1 和
local-cpu，结构 8007，新授权范围仅含项目内的送审动作和进度查询。保留原始 Runner。
不增加依赖，无自动发送、自动批准或启动。离线恢复 8001 至 8007 到全新私有根，
与 dev13、dev14 不共用根。已有审批在恢复时重置，已拒绝、已撤回项永久关闭。
已送审内容可以留待新根操作员决定，不延续原 Agent 的访问权。

## 操作员和委托

- 当操作者 health.features 含 `plan-review-1` 时显示送审、筛选与关闭入口。
  `plans` 保留按创建顺序倒排及 before、limit、project，另接受可选 plan（精确 ID）、
  review_state（下列七值之一）。先限定项目并筛选再分页。无权或不存在的 ID 只返回空页。
  每个计划含 `review`。旧写回执如 draft、approve、enqueue 格式不变。
- review 为 `{plan,project,digest,status,revision,at,expires,requested_at,intent,reason}`。
  前三项绑定计划 ID、项目 ID 和完整计划摘要。revision 为最后一次计划决定的全局事件序号，
  1 至 2^53−1 之间的精确整数。at 为该事件 UTC 时间。expires 与计划一致，缺失为 null。
  requested_at 和 intent 为最近一次送审的 UTC 时间与目的，无送审为 null。
  reason 仅在已关闭时有值。status 为 DRAFT、REQUESTED、APPROVED、EXPIRED、CONSUMED、
  DECLINED、WITHDRAWN。仅持久的 APPROVED 会根据服务端当前时间显示为 EXPIRED。
  对外计划 state 保持 DRAFT（含 REQUESTED）、APPROVED（含 EXPIRED）、CONSUMED，
  已关闭时使用 DECLINED、WITHDRAWN。关闭后 expires 为 null。
- 操作员的 `local-diagnostics-1` 在 `queue.plans` 统计上列对外 state。新字段
  `queue.requested_reviews` 是 DRAFT 中的送审数，`queue.expired_approvals` 仍为
  APPROVED 中到期的数量。二者均不可另加进总量。不含项目、人员、意图或原因明细。
- `review-request` 写入 `{plan,digest,revision,intent,request}`。intent 限 BASELINE、
  REPLICATION、SWEEP、FOLLOW_UP。只允许原 DRAFT，操作员可送审，prepare 和 execute
  仅可送审自己签名创建的草稿。无任意文字或路径。REQUESTED 无执行权。请求成功后
  必须重新读回状态。提交不占队列容量，不创建新计划。已送审不能重复送审。
- `review-close` 写入 `{plan,digest,revision,decision,reason,request}`。仅操作员。
  decision 为 DECLINE（普通草稿或已送审）或 WITHDRAW（批准尚未消费，允许已过期）。
  reason 限 PARAMETERS、CAPACITY、DUPLICATE、SCOPE、OTHER。两种写入都返回
  `{review}`。关闭不可逆，不创建任务。需要再试时可复制参数到独立草稿，另行批准。
  关闭计划不会撤销项目读取。若需终止访问，另行撤销授权。旧 submit 和 execute
  不得对已关闭项目计划入队。入队若先成功，撤回必须失败，既有任务按取消流程处理。
- `approve`、`enqueue` 及 submit 角色 `grant` 支持可选 revision。审批 REQUESTED
  必须带当前 revision。界面对以上三个操作均传递实际看到的 revision。
  仍需核对计划摘要、来源、依赖、运行时、授权和期限。决策过期后不复用旧 revision。
  请求 ID 重试返回当时回执，不恢复历史权力。操作员手工确认后才会实际批准。
- CLI 在 controller 下使用相同连字符命令，字段改成 --plan、--digest、--revision、
  --intent、--decision、--reason、--request。plans 增加 --plan、--review-state。
  控制器 MCP 的 `labmoor_controller_plans` 新增可选 plan、review_state 查询与
  review 投影，`labmoor_controller_request_review` 仅给 prepare 和 execute。
  不向 Agent 提供关闭、批准或其他项目访问。report 仍只有原四个工具。
  新 MCP 可持旧版已签发的委托连接 8006 服务，签名 health.schema
  须和控制根一致，仅沿用旧菜单。8001 至 8005 使用原版客户端。操作员需使用对应版本。
- 新业务错误为 REVIEW_CHANGED（审阅版本已变）、REVIEW_CLOSED（已关闭）、
  REVIEW_CONFLICT（当前阶段不适用）、REVIEW_REQUIRED（缺送审版本），状态 3。
  带 review_blocker 的草稿可关闭，但不能送审或批准。已失效的批准也可撤回。
  其他沿用 INVALID_REQUEST、INPUT_CHANGED、PERMISSION_DENIED、ALREADY_CONSUMED、
  APPROVAL_REQUIRED、APPROVAL_EXPIRED 等。读到不完整的决定或不一致的证据时
  用 REVIEW_DAMAGED 状态 5 拒绝执行。无静默重试。

## 持久证据与核验

- 增加按计划定位事件的索引及 review_actions 附表。每个送审、拒绝或撤回在同一
  写事务中追加事件和一份绑定旧 revision、计划摘要与固定选项的记录。
  事件 kind 为 REVIEW_REQUESTED、REVIEW_DECLINED 或 APPROVAL_WITHDRAWN，
  state 分别为 REQUESTED、DECLINED 和 WITHDRAWN。保留原计划正文、任务和回执。
  审计以决定序列推导有效状态，校验签名主体、项目、引用、事件戳、选择和合法顺序。
  对仍持有的两种新操作回执，核对审阅版本、原事件、主体、固定选项、完整输入摘要和
  当时的返回内容。备份仍排除请求重试表，恢复后不重建旧回执。
  已关闭计划在存储层为未授权的 DRAFT，服务对外投影终态并在所有批准和入队入口拦截。
- 测试覆盖两个受托方、只读角色、报告专属授权、跨项目、重试、过期、重启、
  旧版新根恢复、同版二次恢复、证据缺失、队列竞争和 GUI/CLI/MCP 交错。
  除合成控制根外无实际资源使用。现有研究项目及其委托不变。
