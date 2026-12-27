# 保存和复核本机实验报告

适用 `controller/1` 的 `local-cpu`。dev8、dev9、dev10 分别使用 schema 8002、
8003、8004。dev11 和 dev12 使用 8005，dev13 和 dev14 使用 8006，dev15 使用 8007，dev16 和 dev17 使用 8008，dev18 至 dev20 使用 8009，dev21 和 dev22 使用 8010，dev23 至 dev29 使用 8011。保存、查阅完整报告与导出需要本机操作员权限。按种子配对从 dev10 开始提供。
[手工导入的曲线](32-local-measurements.md)没有经核验的种子和训练环境，不参与此处的计算。
有两份 CSV 或 JSONL 时，可另用[按步比较](33-measurement-comparison.md)核对来源与差值。
只保存[内置分类实验](29-local-experiment.md)的数据。报告中包含私有标识、模型权重
和逐轮测量值，请保存在操作者独享的本地目录。合成数据结果不能证明真实语料上的效果。

从 dev17 起，操作员也可以对同一轮数的全部学习率[按共同种子排名并复验](36-report-screening.md)。

## 工作台操作

1. 在已结束任务的详情页点击「保存报告」，或在「结果对比」核对同一登记下的
   1 至 16 项任务。检查种子、学习率、目标轮次、计入数、缺失数和警告。
2. 点击「保存报告」，核对项目和比较证据后选择「确认保存」。任务都要有终态。
   `CANCEL_REQUESTED` 仍在等待取消确认。若核对期间结果变化，请重新检查。
3. 打开「历史报告」，可按项目筛选。在「查看报告」中展开「任务来源与摘要」，
   对照 Run、Attempt、计划、检查点和逐轮记录。选择任务可查看已保存的曲线。
4. 在报告详情选择「导出 JSON 和 CSV」，记录完整报告摘要及返回的相对位置。
   文件位于控制根的 `reports/<报告 SHA-256>/`。历史报告与导出文件分开保管。
   对比页的「下载对比 JSON」只下载当时的比较结果，不会创建这份历史记录。

保存只读取已在账本中核验的任务，不重新训练。任务集按 ID 排序，重复保存同一集合会
返回同一份记录，即使选择顺序不同。已有记录不可改写。需要另一种比较时，调整选择
或另行审批实验。项目 MCP 受托方可以在授权内比较任务，不能读取、保存或导出历史报告。

### 让助手复核这份报告

从 dev13 开始，在报告详情的「仅共享这份报告」中核对有效期、标识、完整 SHA-256
和计入范围，再决定是否签发[单报告授权](28-controller-mcp.md)。它只包含封存时
已选试验的数值、状态、重算的描述统计和两档学习率之间的差值。以报告内序号分页，
不向受托方提供项目、Run、Attempt、检查点、原文、其他报告或后续任务。
原始文档中的数值归约可能受写入时的 Python 版本影响。助手的分组和配对按当前
解释器重新计算。用原报告摘要核对来源，不能用重算值替换原始文件。
在「Agent 授权」可撤销。已披露的内容无法收回。

## 命令行复核

在[本机安装目录](27-local-controller.md)使用原应用和已启动的独立控制根。
以下 PowerShell 示例按实际目录调整前两行。Linux 使用应用中的 `bin/python`，
相同的 `-I -B -m labmoor controller --home` 参数和子命令。

```powershell
$Python = (Resolve-Path .\App\Scripts\python.exe).Path
$Root = (Resolve-Path .\Controller).Path
function Invoke-LabMoorLocalReport {
    $Output = & $Python -I -B -m labmoor controller --home $Root @args
    if ($LASTEXITCODE -ne 0) { throw ($Output -join "`n") }
    $Output | ConvertFrom-Json
}
Invoke-LabMoorLocalReport tasks --limit 20
$StudyTasks = (Read-Host "Task IDs separated by spaces").Trim() -split '\s+'
if ($StudyTasks | Where-Object { $_ -cnotmatch '^[a-f0-9]{32}$' }) { throw "Invalid task ID" }
$Review = Invoke-LabMoorLocalReport compare --tasks @StudyTasks
$Review.report | ConvertTo-Json -Depth 10
```

核对结果后再执行保存。保留请求 ID。若连接中断，先查历史报告。需要重试时仅重发
相同请求 ID 和相同顺序的参数。同键异内容会返回 `REQUEST_CONFLICT`。

```powershell
$Decision = [guid]::NewGuid().ToString('N')
$Saved = Invoke-LabMoorLocalReport report-save --request $Decision --tasks @StudyTasks
$Report = $Saved.report
$Report | Format-List
Invoke-LabMoorLocalReport reports --project $Report.project --limit 20
$Detail = Invoke-LabMoorLocalReport report --report $Report.id
$Detail.tasks | Format-Table id, state, seed, rate, epoch, epochs
$Series = Invoke-LabMoorLocalReport report-series --report $Report.id --task $StudyTasks[0] --after 0 --limit 50
$Series.points | Format-Table
```

列表按保存顺序倒序排列，将非空 `next` 传给 `reports --before` 继续翻页。
曲线按绝对轮次升序，将非空 `next` 传给 `report-series --after`。默认每页 20 项，
可选 1 至 50 项。报告 ID 为 32 位小写十六进制，文件摘要为 64 位。

```powershell
$Files = Invoke-LabMoorLocalReport report-export --report $Report.id
$Folder = Join-Path $Root $Files.directory
$JsonHash = (Get-FileHash -LiteralPath (Join-Path $Folder 'report.json') -Algorithm SHA256).Hash
$CsvHash = (Get-FileHash -LiteralPath (Join-Path $Folder 'measurements.csv') -Algorithm SHA256).Hash
if ($JsonHash -ne $Report.sha256 -or $CsvHash -ne $Report.csv_sha256) { throw "Report changed" }
```

## 按种子配对比较两种学习率

当两组成功任务的种子不同，直接相减两组均值会混入种子选择的影响。dev10 可在
一份已保存报告中选定同一目标轮次和两种学习率，只对两边都能核验的同一种子计算
末轮差值。这个操作只读，不改变报告和导出文件，也不创建或执行任务。

1. 在「历史报告」中打开一份报告，找到「按种子配对」。选择「目标轮数」和两种不同
   的「基线学习率」「候选学习率」，点击「计算配对差值」。
2. 先核对配对数和「未配对的种子」。例如基线包含种子 1、2，候选包含 2、3，
   只有种子 2 能配对。其他轮次或学习率会列在「范围外的任务」。
3. 逐个检查种子、两侧任务 ID、最终值和差值。使用「交换两组」后重新计算，
   差值符号反转，样本标准差保持不变。在「配对依据与摘要」核对程序和运行环境。

命令行沿用上文的报告变量。先列出已有分组，再把示例中的轮次和两个学习率参数替换
成报告中实际存在的组合。参数按千分数输入，50 和 80 分别表示 0.05 和 0.08。

```powershell
$Detail.comparison.groups | Format-Table epochs, rate, seeds, used_seeds, n, missing
$Result = Invoke-LabMoorLocalReport report-paired --report $Report.id --epochs 3 --baseline 50 --candidate 80
$Paired = $Result.paired
$Paired | Format-List total, n, missing, warnings, report_sha256, input_sha256, evidence
$Paired.metrics | ConvertTo-Json -Depth 3
$Paired.pairs | ConvertTo-Json -Depth 6
$Paired.excluded | ConvertTo-Json -Depth 4
$Paired.ignored | Format-Table task, seed, rate, epochs
```

每项差值均为**候选减基线**。损失单位是 nat，差值 −0.03 表示候选损失低
0.03 nat。准确率、宏平均 F1 和 UAR 的 JSON 差值是比例，例如从 0.82 到 0.84
得到 +0.02，即增加 2 个百分点。均值和样本标准差都根据配对差值计算，标准差
的分母为 `n−1`。每个种子最多计入一次，不取失败任务的最后可见点填补末轮。

| 核对项 | 含义 |
|---|---|
| `total`、`n`、`missing` | 在这两个组中至少出现一次的不同种子数、配对数、未配对种子数。只看保存时选中的记录，无从推断整个计划中未选入的试验 |
| `pairs` | 两侧都为直接成功任务，学习率以外的目标轮次、种子、程序和运行环境相同。每侧含原任务 ID 和完整末轮测量 |
| `excluded` | 每侧说明未配对原因。ABSENT 表示报告中无该侧记录，其余可能是取消、阻断、失败、中断、续算 CONTINUATION 或缺少运行时 RUNTIME_UNVERIFIED。合格一侧的 reason 为 null |
| `ignored` | 未选择的其他学习率或目标轮次，单列任务 ID、参数和种子 |
| `INCOMPLETE` | 有种子未配对。完成的样本可能偏向更容易跑完的任务 |
| `SINGLE_SEED`、`NO_PAIRS` | 只有一对时标准差为 null。没有配对时均值和标准差均为 null |

若所选的直接成功任务混有多个已知运行时，返回 `PAIRED_RUNTIME_MISMATCH`，
包括只有单侧记录的种子。缺少指定轮次下任一学习率组会返回 `PAIRED_GROUP_MISSING`。
结果只描述这份报告中能配对的合成试验。多个种子共用同一数据划分，不能据此推断
真实研究效果、统计显著性或因果关系。

「下载配对 JSON」可保留配对结果。请私下保存。证据字段 `evidence` 是去掉它本身
后的整个 `paired` 对象按服务规范 JSON 编码得到的 SHA-256，包含差值方向和所选
参数。浏览器和其他工具可能重排字段或改写数字格式。复核时请使用原报告 ID、
轮次及相同的两组顺序重新请求，对照 `report_sha256`、`input_sha256` 和
`evidence`。下载文件本身的哈希不能代替这些字段。

## 怎样解释文件

- `report.json` 是 `local-report-1` 的规范 UTF-8 JSON，键名排序，无尾换行。
  整个文件的 SHA-256 与目录名和保存回执中的 `sha256` 相同。创建时间为 UTC。
  `writer` 标识保存报告的应用版本和构建。程序摘要 `source`、运行环境摘要
  `runtime` 和计划摘要 `plan_sha256` 分别用于核对训练来源。
- `input_sha256` 覆盖 JSON 中的 `inputs`，包含任务、计划投影、逐轮点和末次
  检查点。每个任务的 `history_sha256` 覆盖该任务的连续轮次，`checkpoint`
  是对应末次检查点的摘要。首轮前已取消或阻断的任务没有检查点，历史数组为空。
  计划投影省略草稿主体，完整批准依据仍由控制器保管。
- `continuation` 对应来源任务、Run、Attempt、计划摘要、已完成轮次、检查点和
  继承曲线摘要。成功领取后才复制前缀。续算到第 5 轮的任务若沿用前 2 轮，曲线共
  5 点，本次新增 3 点。即使同一报告也含父任务，不要把共有前缀当成独立观测。
- `measurements.csv` 按任务 ID 和轮次排列，首行是列名，数据行数见 `csv.rows`。
  读表时请把任务、Run、Attempt 当作文本。`rate` 为千分数整数，`lr` 为实际
  学习率。损失用自然对数，准确率、宏平均 F1 和 UAR 在 0 至 1 之间。完整口径见
  JSON 的 `definitions`。没有完成轮次的任务只出现在 JSON 中。
- `comparison` 只汇总成功任务最后一轮，按目标轮次和学习率分组，每组每个种子
  限一项。取消、阻断、中断或失败的任务计入 `missing`，保留已有测量值。
  `n` 是有效种子数，样本标准差的分母为 `n−1`。少于两个种子时标准差为 null。
  跨项目、不同程序和重复试验均拒绝合并。

## 核验和限制

每个根最多 256 份报告，库内报告正文合计至多 64 MiB。单份 JSON 至多 2 MiB，
CSV 至多 1 MiB，最多 3,200 行测量值。到达上限会返回 `REPORT_LIMIT`，不会淘汰旧报告。
备份另有整库大小限制。建议定期执行[停机备份](30-controller-backup.md)并单独保留摘要。
恢复后可从新根重新导出原有报告，原文件夹不会随备份复制。

重开与导出只使用原记录，复核摘要和保存事件。已有导出文件必须逐字节一致，
可补齐缺失文件。发现 `REPORT_FILE_CHANGED`、链接或无关文件时停止导出并保留现场。
`REPORT_CHANGED` 表示报告证据不一致，请先停止写入并核对账本和既有备份。
散列无法证明来源可信，也不能防御同一账号整体替换或回滚控制根。

从 dev7 的 8001 根恢复后，报告会对缺少运行环境摘要的任务提示
`LEGACY_EVIDENCE`。旧版保留每个点的摘要和最后一个检查点，但未逐轮保留检查点摘要。
因此只能按原有证据核对，无法补证早期轮次或直接从旧检查点续算。导出的模型权重
不授予执行权限。需要续算时，在兼容控制器中另建草稿并重新批准。
