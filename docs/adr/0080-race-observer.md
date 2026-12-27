# ADR-0080 · 只观察一项分轮搜索

状态 proposed，dev23 本机合成根。关联 [0074](0074-plan-watch.md)、[0077](0077-bounded-racing.md)。
研究人员希望交给助手一项仍在推进的搜索，能看见预算和晋级依据，也能只取指定种子
的一条短曲线。原 `watch` 绑定一个固定计划，不随搜索晋级。保留原菜单和签发条件。
新角色 `race` 单独显式签发，无新增依赖和网络，无执行动作。只适用于 controller/1。

## 操作员授权

仅 8011 支持。保留 8001 至 8010 停机备份检查，升级只恢复到新根。旧版拒绝新根。
授权请求为 `grant {role:"race",project,race,digest,seconds,request}`。CLI 对应
`grant --role race --project ID --race ID --digest SHA --seconds N [--request ID]`。
项目、具体搜索 ID 和预览摘要必须一同命中。即便重复批准同一方案也不能跟随另一项搜索。
签发 60 至 86400 秒。可选已结束的历史搜索，重连不续时。与 300 秒晋级期限各自独立。

沿用 grants、GRANT/REVOKED 封存回执、每次请求核对及原子发布。`grant_races` 保存唯一
`grant_id`、`race` 和 `digest`。逻辑授权在标准五字段外只加 `search:{race,digest}`，
role 为 race。必须是原操作员签发、有唯一来源、回执在搜索启动之后且绑定不可改动。
带有多种互斥绑定、未核实的轮次、丢失绑定、篡改签发或撤销记录时拒绝。撤销只关本项
授权，不关闭搜索。恢复时保留授权历史并使全部凭据失效，未结束的搜索仍按 0077 退役。
无论授权何时签发，都包含这一次搜索已有和随后获准的轮次。

GUI 在「分轮搜索」详情单独展示可读字段、全摘要、具体搜索和到期限制。选择期限并确认
后签发。在「Agent 授权」明确列出单搜索角色、所选搜索、期限、复制引用、独立撤销。
不得把原 `watch`、项目角色或报告凭据转换为新角色，不能用项目通用表单签发。

## IPC 与 MCP

新角色仅三个工具。服务端每次从一致性读事务复核原授权并以白名单投影。新内部 IPC
`race-status` 与 `race-curve` 仅对有效 race 授权开放，操作员从原有完整搜索入口操作。
能力名为 `race-observer-1`。`search_ref` 是 `digest(["race-observer-1", race, digest])`，
使用本机规范摘要标识这一次搜索。metric 为 accuracy、f1、uar 或 val_loss。
target 为整数千分数或 null，沿用 0077。所有数组按轮次和原计划保存的既有顺序。

1. `labmoor_controller_health {}`。与 watch 相同的内签范围
   `{api,target:"local-cpu",schema,version,role:"race",controller,instance,build,at,expires,search_ref,metric,goal}`。
   goal 是搜索的 target。通过现有 MCP 包装仅公开 api、target、schema、version、role、
   search_ref、metric、goal 与统一信封里的本次授权到期时间。其余身份只在适配器内部核对。
2. `labmoor_controller_race_status {}`。返回 `{search}`，字段穷尽如下。
3. `labmoor_controller_race_curve {index,seed,rate,after?,limit?}`。限定已入队轮次的组合。
   一至三轮，种子 0 至 999999，学习率千分数 1 至 1000。after 0 至 200 默认 0，
   limit 1 至 50 默认 20。结果 `{curve:{search_ref,metric,index,seed,rate,points:[{epoch,value}],next}}`，
   既有 plan-watch 曲线语义。next 是下一页的 after 或 null。跨页不重写已记录的点。

```text
search = {format:"race-observer-1",search_ref,metric,goal,state,direction,
          max_trials,max_work,used_trials,used_work,rounds:[Round],evidence}
Round = {index,epochs,total,finished,completed_epochs,trials:[Trial],decision}
Trial = {seed,rate,state,epoch,value}
decision = {outcome,direction,groups:[{rate,n,mean,stdev,rank}],selected:[rate]}
```

state 沿用 0077 ACTIVE、COMPLETE、TARGET_MET、TIED、INCOMPLETE、CLOSED、RETIRED、
EXPIRED、INPUT_CHANGED。direction 为 minimize 或 maximize。轮次、进度和决策只取自
`race_history.detail`，含义和上限均沿用 0077。used 为已入队预算，非实耗。进度按
completed_epochs，未成功的 value 为 null。单轮 1 至 16 项，累计至多 28 项、5600 epoch。
outcome 为 WAIT、INCOMPLETE、TARGET_MET、COMPLETE、TIED、PROMOTE。结束搜索不取消
在途任务。末轮仍可出现 PROMOTE，不代表已追加轮次。evidence 是不含自身的 search
规范摘要。读取方复核绑定、结构、页游标、预算、计数、证据和轮间选择。禁止项目名、
搜索及任务标识、原始摘要、路径、日志、异常文本、决策批注、其他指标及通用参数。

测试覆盖相同预览两次批准、未授权轮次与范围拒绝、切换与过期、分页、多客户端、
撤销、服务重启、备份与 8010 共存、混合 GUI 与真实 stdio。授权不修改推进或停止条件。
