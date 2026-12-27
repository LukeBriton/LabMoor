# ADR-0087 · 在研究工作台查阅保存过的报告

状态 proposed，dev28。能力 `research.report_library` 为 `research-report-library-1`。关联 [0022](0022-local-tensorboard.md)、[0056](0056-historical-report.md)、
[0025](0025-local-research-management.md)。原报告生成后只能立即确认下一步或自行保管摘要。
为原 research v1 操作员增加离线查找、按原报告核验、逐行回查和曲线。保留 v1、v2、v3
的原字节、原来源与比较口径。无数据库迁移、目录创建、自动重建、隐式同步或新 MCP 权限。

## 发现

`labmoor --home ROOT research report-list [--after SHA] [--limit N]` 和配对工作台同名动作，
字段 `{after?:SHA, limit?:int}`，limit 1–12，默认 6。CLI 输出 `reports`，
工作台直接返回下列投影。均为 `research-report-library-1`。所有 ID 与时间按原协议，
报告、文件、来源 SHA 为小写 64 位十六进制。未知字段、布尔数字、任意路径拒绝。

```text
{format,items:[{sha256,state,schema,rows,experiments:[{run,execution,finished_at}]}],
 total:int,skipped:int,next:SHA|null}
state = FILES_ONLY | UNAVAILABLE
```

只在已存在的 research 根中枚举固定目录 `research/reports`，不创建缺失目录。
拒绝目录链链接、重解析点、文件硬链接和类型错误。扫描上限 4096 项，超额整页报
`REPORT_INDEX_LIMIT`，仍可按已知摘要打开。其它名称仅统计 skipped，绝不回显。
按小写摘要升序，after 为排除式下界，不指称保存次序。一次枚举时根目录身份或内容变化则报 REPORT_INDEX_UNAVAILABLE。total 含摘要形状正确的异常项。
只查看当前页。常规文件以现有安全读法核对 report.json 身份和摘要（目录页单份
文档最多 512 KiB），检查原声明的 CSV 存在、文件类型与大小、报告版本和必要头字段。
FILES_ONLY 表示尚未验证历史来源和 CSV 内容。不可读取、格式异常、文件不全时标记
UNAVAILABLE，保留摘要，schema 和 rows 为 null，experiments 为空。两类均允许
操作者按完整摘要另行复核。所有目录信息只作定位，不能授权、补写或用于计算。

## 复核与查阅

每次读取凭完整摘要重新调用 `reporting.restore`，在同一次只读台账快照中核对原报告的
运行、Attempt、源码、归档、终态、指标与完整历史投影，逐字节比较原 JSON、CSV。
沿用其费用上限、REPORT_HISTORY_UNAVAILABLE、REPORT_FILE_CHANGED、REPORT_CHANGED 等失败。
不拿当前值补旧表。未核验不返回任何图表或行。操作仅作用于由原 home 和摘要决定的文件。
所有响应限制为 120 KiB，过大报 REPORT_LIMIT。CLI 和已配对工作台使用相同操作名与参数。
工作台直接返回对象，CLI 分别包在 `report`、`rows`、`curve` 中。

```text
report-show {report:SHA}
 -> {format,verified:true,sha256,schema,legacy:bool,csv:{bytes,rows,sha256},
     experiments:[{index,run,attempt,execution,exit_code,approved_at,started_at,finished_at,
       plan,origin,snapshot,environment_sha256,runner_version,runner_sha256,
       metrics:null|{format,origin,sha256,limited,warnings,values,history_rows,file_index,fields}}],
     comparison:null|{baseline,warnings,snapshots_match,environments_match,rows}}
report-rows {report:SHA,experiment:int,after?:int,limit?:int}
 -> {format,verified:true,sha256,experiment,csv_sha256,total:int,
     items:[{section,row,line,offset,length,sha256,values}],next:int|null}
report-curve {report:SHA,experiment:int,field:str}
 -> {format,verified:true,sha256,experiment,csv_sha256,field,limited:bool,
     total:int,n:int,values:[number|null]}
```

- 使用子命令后同名 `--report`、`--experiment`、`--field`、`--after`、`--limit`。
  experiment 为报告内序号，从 1 开始，最多 4。找不到实验为 UNKNOWN_EXPERIMENT。
  schema 为原 `labmoor-research-report-v1`、v2 或 v3。legacy 为 v1/v2，
  如果有比较，不把当时的同名判定当成同一登记的证明。保留原 comparison 的行及警告，
  UI 明示历史口径，旧版不突出差值，不自行补算排名或比较。终态时刻不能当保存时刻。
  只返回声明字段，不回显文件名、路径、任意文本、启动参数、资源名或原始日志。
  values 使用原 telemetry 白名单，metrics.fields 为对应 history 中出现过的数值列名升序。
- report-rows 只取指定实验，after 为已读条数，默认 0。limit 1–32，默认 12。
  total 包括该实验的 history 和可能的 summary。按 CSV 原序，section 为 history 或
  summary，row 为该节内从 1 起的原序号。line 为整份 CSV 中的物理行号，表头是 1。
  offset 按字节从 0 起，length 和行 SHA-256 包括 CRLF。next 为下页应传的已读条数，
  末页为 null。after 大于总量拒绝。保留原数值类型，禁止经 float32 中转。
- report-curve 只允许历史表中有值的一个白名单数值字段，缺列报 REPORT_NO_DATA。
  total 是该实验历史行总数（最多 1024），values 按 history 顺序包含全部行，缺值为
  null，n 为非空数量。横轴固定为历史记录序号，缺值留空不插值，不把 summary 当一步。
  limited 表示原报告只保留最近一段。点击或定位点可按记录号回查原行来源。
- 回到当前 Run 时明确切换到当前视图。允许从已核验的历史摘要重新走现有
  `tensorboard` 预览和单独确认流程。仅该显式原操作可写事件文件，不改旧报告或新建报告。
  每个请求独立，切换摘要或失败时清除旧数据。明确提示原始报告需另行私存。
  清单中的文件无法代替原台账、源码、审计链或片段证据，不保证作者或保存时间。
  不新增网络访问、依赖、授权或生产操作。
