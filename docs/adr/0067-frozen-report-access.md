# ADR-0067 · 单份封存报告的限时只读授权

状态 proposed，dev13 候选。承接 [0059](0059-offline-maintenance.md)、[0063](0063-paired-report.md)
与 [0064](0064-approved-plan-grant.md)。操作者希望让本机助手分析一份已确认的
合成报告，无需暴露整个项目、后续实验、原始文件、任务标识或提交权限。

## 决策

- controller/1、local-cpu，schema 8006。新表 grant_reports 按 grant_id 唯一记录
  report 与 sha256，不改变既有表和旧事件。8001–8005 只允许旧应用启动。停机导出，
  在新目录预演和恢复后旧授权全部撤销，报告和历史保留。未知结构拒绝。
  本版不改变 Runner、研究模式或导入文件可见性，不增加依赖。
- 在历史报告详情核对授权，或用操作员 `grant` 传 `project role seconds report digest`。
  新角色 `report` 不适用于普通项目授权表单。期限 60–86400 秒。验证报告登记、
  原始摘要、封存事件和证据后签发。操作员响应仍有 id、role、project、expires、
  revoked，另有 `snapshot={report,sha256}`。只允许签发给一份明确的报告。
  绑定与单计划许可互斥。底表存为 read，签发、撤销事件对完整逻辑范围做摘要。
  每次在服务端核对事件、绑定、撤销、期限与凭据，缺少绑定不得退回项目 read。
- 既有 read、prepare、execute、submit 不能调用以下三个报告操作。
  report 仅允许 health 和三个只读操作。health 只含 api、schema、target、version、
  build、controller、instance、at、role、expires、report_sha256。
  不得返回项目或队列状态。MCP 不展示 controller、instance、build。
  读取均只访问授权内封存证据，不接受任意报告 ID、项目、任务 ID、路径或外部输入。
  读取过程不写入台账，受托访问没有逐次读取日志。授权和撤销留有审计证据。
  本机同一账号的其他应用可以直接读取本机文件，接口权限不提供系统级隔离。

## 接口

每个响应均含 `report_sha256`。MCP 名称为 `labmoor_controller_health` 及
`labmoor_controller_shared_summary`、`labmoor_controller_shared_series`、
`labmoor_controller_shared_paired`。由客户端按既有惯例附加 as_of、expires、
source、untrusted。标明本机合成数据，学习率为 rate / 1000，缺失不记零。
可按摘要与操作者在原应用独立核对。工具返回前再核对同一实例、范围、期限及摘要。

| 签名 RPC | 参数 | 顶层响应另含 |
|---|---|---|
| shared-summary | 无 | created、total、n、missing、warnings、samples、groups |
| shared-series | sample，选填 after 和 limit | sample、points、next |
| shared-paired | epochs、baseline、candidate | epochs、baseline、candidate、direction、total、n、missing、pairs、excluded、ignored、metrics、warnings |

- samples 按报告内固定顺序从 1 编号，至多 16 项。每项仅有 sample、seed、rate、
  epochs、state、epoch、metrics（末点或 null）。points 使用原报告 8 个数值字段。
  after 为上次读到的轮次，默认 0，limit 为 1–20，默认 20，next 是下一次的 after
  或 null。旧记录不足、复用前缀或未完成都不得补齐。groups 按 analysis.compare
  从封存试验重算，保留 rate、epochs、seeds、used_seeds、n、missing、metrics。
  这些描述统计由当前运行环境计算，历史原字节不改动。
- 同种子配对沿用 0063。pairs 只含 seed、delta。excluded 只含 seed、baseline、
  candidate，后两项为对应的排除原因或 null。ignored 为未选试验的计数。
  metrics 是 loss、val_loss、accuracy、f1、uar 各自的 mean 与样本 stdev。
  所有响应均按字段白名单重建，不输出自由文本、项目/计划/任务引用、检查点或运行环境。
- 授权上限仍为 512。为避免大批授权超出 128 KiB 帧，操作员 `grants` 新增
  可选 before、limit（1–50），按 rowid 倒序，返回 grants 和 next。无参数时保留
  原响应，超限时明确提示分页。GUI 使用分页查看与撤销，旧结构保留原请求。

## 核验

验证项目与摘要不符、篡改与缺失绑定、同项目其他报告、查询越权、重放、独立撤销、
到期、重启、旧客户端拒绝、恢复后关闭权限。对比单份报告、逐轮游标和配对数值。
实测两端安装与浏览器、多个 stdio 进程和本机 Codex 客户端。未进行现场验证。

## 写入故障与读取边界

- 签发前将随机凭据仅在本次写事务的内存里暂存。签发、逻辑范围、事件和请求回执均
  写入后，在独占新文件落盘并核对，再提交数据库。若确认回滚，仅处理本次确已创建、
  文件身份和实际写入字节均相符、原数据库无授权记录的文件。提交已生效而回执丢失时
  保留凭据。文件替换、内容变化、回滚或目录同步无法确认时不报告清理成功。
  文件系统和 SQLite 没有跨介质原子性，硬中断仍可能留下无台账记录的文件。
  不自动扫描或清除这类文件。单个文件不构成可用授权。
- 运行时逐项核对 GRANT 和相应 REPORT 事件及其前一项摘要，拒绝异常游标，
  停机和启动核对全链。分页上界为安全整数，须能到达所有授权。旧版本结构及
  旧授权摘要不重写。新增角色计数仅出现在 8006 的操作员诊断中。
