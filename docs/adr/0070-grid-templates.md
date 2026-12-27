# ADR-0070 · 本机合成实验的版本化参数模板

状态 proposed，拟用于 0.1.0.dev16。沿用 controller/1 与 local-cpu，结构 8008。
原研究模式已有自己的模板，不能混用。工作台当前可以复制单份计划，缺少命名、
固定版本重用、从旧版本建立变体与回查改动的方式。拟增加仅本机操作员可管理的
模板，原有授权不增权。无新依赖、外联、任意代码、自动运行或隐式迁移。

## 可用操作

操作员 `health.features` 和 `capabilities.operator_features` 增加 `grid-templates-1`。
命令和服务 action 同名。所有变更沿用 `request` 去重，字段为下列名称，CLI 用
双连字符选项。校验与写入在当前服务的同一事务内完成。

- `template-save` 接受 `{request,plan,digest,revision,name}` 新建。plan、digest、
  revision 为 `plans` 中原计划和审阅版本。name 与登记名遵循同一字符集和长度限制，
  同项目精确唯一。也可用 `{request,plan,digest,revision,template,head}` 在原名称下
  追加新版本。template 是模板 ID，head 是操作者看到的最新版本的完整 SHA-256。
  必须同项目，且参数至少改变一项。不得覆盖任何版本。返回 `{template: row}`。
  允许已入队的普通计划、依赖计划和已关闭的普通计划。续算无法表达为完整的新实验，
  必须先复制为普通草稿。保留原计划 ID 和决定版本供核对，提示不继承前置条件。
- `templates` 只读，可选 `project,template,before,limit`。不指定 template 时按最后
  保存事件逆序返回每个模板的最新版，指定时显示对应模板全部版本，最新在前。
  找不到指定项目或模板时返回空页。先筛项目再分页，limit 默认 20，1 至 50，返回 `{items:[row],next}`。
  next 是下一页的 before 或 null。翻页期间有新增或更新时可刷新首页。
- row 为 `{format,id,project,name,version,previous,plan,plan_digest,revision,source,
  created,seeds,rates,epochs,priority,digest,head,head_version}`，格式 `grid-template-1`。
  id 为 32 位小写十六进制，version 从 1 开始，previous 为前版摘要或 null。
  source 和 created 为内置源码摘要和保存 UTC 时间。digest 为除 digest、head 和
  head_version 外的规范对象摘要。head 及 head_version 对应查询时该模板的最新版。
  每根最多 128 个模板、共 1024 个版本，每个模板至多 32 版。没有删除、改名或跨项目导入。
- `template-apply` 接受 `{request,template,version,digest,head}`，digest 为选中版本
  的摘要，head 为看到的最新版摘要。可另传 seeds、rates、epochs、priority 中任意项
  替换相应字段。沿用现有网格限制和千分之一学习率单位。服务从选中版本取其余字段，
  重新核对登记与当前源码，冻结当前运行环境，创建一份独立普通草稿。没有前置任务、
  检查点、审批、送审或授权。返回 `{plan}`，原有草稿字段上新增
  `template:{id,version,digest,head,changed}`。changed 为相对所选版本的有序变更字段数组，
  次序为 seeds、rates、epochs、priority。新建即视为完整新实验，入队前仍须单独审批。
- 此来源也在操作员 `plans` 与批准回执中可见。原有项目角色只看新实验原本可见的
  参数与审阅结果，不返回模板名称、版本、引用或模板事件。无模板 MCP 工具。
  既有 8006、8007 委托继续使用各自签名服务的原菜单。操作员必须使用配套版本。
- 新错误为 TEMPLATE_EXISTS、TEMPLATE_UNKNOWN、TEMPLATE_CHANGED、TEMPLATE_UNCHANGED、
  TEMPLATE_LIMIT、TEMPLATE_SOURCE（状态 3）与 TEMPLATE_DAMAGED（状态 5）。
  非法字段、网格和名称沿用现有错误。原计划审阅版本已变返回 REVIEW_CHANGED，
  摘要不符返回 INPUT_CHANGED。变更失败不产生草稿、模板、事件或请求记录。

参数数组保留原顺序，换序视为变体。普通计划缺少模板来源字段。旧环境或源码无法直接
批准的普通计划仍可保存参数，创建新草稿时必须核对当前源码。操作员诊断的 storage
包含 templates、template_versions、template_limit、template_versions_limit，8008 的备份计数
增加 templates、template_versions 两项。旧结构的诊断与备份保持原字段。

## 历史与恢复

增加 grid_templates 表和只供操作员查阅的 TEMPLATE_SAVED 事件。事件 subject 为模板
ID，state 为 CREATED 或 UPDATED，evidence 为版本摘要，不含名称，project 与 task
为 null。新草稿来源写入原计划正文，使用原 DRAFT 审计。重读和离线复核必须核对
原计划身份及审阅版本、完整版本链、保存顺序和新实验实际差别。版本上限约束复核成本。
后续新版本不会改变已生成草稿的来源或使其失效。私有明文备份保留模板、引用和历史，
不保留旧请求缓存。支持 8001 至 8008 停机备份，仅恢复至新建的 8008 根，保留原根，
停机、暂停派发、撤销授权、重置未消费批准。旧版无法启动 8008，不修改任何 Runner。

验证覆盖界面与独立 CLI、并发更新、历史版变体、跨项目、网格上限、来源损坏、重试、
权限过滤、两次停机恢复及实际合成任务。旧工作台所用研究模板维持原行为。
