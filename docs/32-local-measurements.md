# 本机指标文件

适用 controller/1。dev11 和 dev12 使用 8005，dev13 和 dev14 使用 8006，dev15 使用 8007，dev16 和 dev17 使用 8008，dev18 至 dev20 使用 8009，dev21 和 dev22 使用 8010，dev23 至 dev29 使用 8011。已有 CSV 或 JSONL 的研究者可以在
本机按拆分和计数片段核对曲线，查到原始行，再导出逐字节相同的文件。
手工导入的资料单独存放，不归入训练任务、Run、Attempt、审批或检查点。
从 dev24 起可在[预检与转换](44-file-preview.md)中检查完整原件，确认后单独导入。
从 dev26 起也支持[先看 TensorBoard 标签再选择标量](46-tensorboard-scalars.md)。
dev20 可在[多组比较](40-measurement-cohorts.md)中按共同种子或折号复核同一步的差值。
不会接触 SSH 节点。MCP 与受托授权均无资料访问权。

只选有权在本机保存的文件，使用不含隐私的标签。**原始字节和标签会留在控制根，
并进入以后的离线备份。** 取消只释放未收到的额度。已收到的字节和记录仍保留。
准备与启动见[本机后台指南](27-local-controller.md)，升级请先读
[备份与恢复](30-controller-backup.md)。请使用独立、仅本人可访问的本地目录。

## 从工作台开始

1. 打开「指标文件」，选择一个 CSV 或 JSONL 文件，选择格式，填写标签。
   点「核对文件」。浏览器先计算字节数和 SHA-256，文件路径不交给后台。
   核对摘要、标签、保留范围和余量后再确认接收。后台逐段检查内容。
2. 多段文件可先接收第一段后暂停。传输中点「暂停接收」，当前段可能已经完成。
   离开页面将停止后续发送。重新打开原记录，重选同一份完整文件，点「核对并继续」。
   确认无须继续时可选「取消导入」。
3. 全部收到后进入「等待核验」。全局调度暂停期间不启动新核验。
   恢复调度前也请查看其他待执行任务。可短时跟踪或稍后重开页面查看。
4. 「已就绪」后选「片段」「拆分」「指标」。查看有效数、缺项、最小值和最大值。
   可点选曲线上的点，或用方向键选择后按 Enter，核对其来源。下方表格始终按
   原文件顺序分页，包括未在当前曲线上绘制的行。
5. 「下载原文件」会先核对各段和全文件摘要。浏览器完成保存后，请再用本机
   SHA-256 工具核对保存的文件。需要程序验证落盘前的内容时可用下方命令行。

离线包附 `metrics.synthetic.csv`（808 B）。它是 19 行手工示例，包含两个计数片段。
片段 0 中 val 的 F1 有 5 个有效值、1 个缺项，可用来验证原行定位。
初始 SHA-256 为 `0af35c5b64f9e46630925477076805d703b8d237b7212fa3bbba5ceab45974db`。
文本编辑器改动行尾后摘要会变化。

从 dev14 开始另附 `metrics.candidate.synthetic.csv`（626 B，14 条数据），初始 SHA-256 为
`4d5bd31d5b6295803e86e33b79e2085410d5589f4e64f9f32c7e7c1604f820fe`。
[按步比较示例](33-measurement-comparison.md)说明怎样对照两份文件，区分某一步没有记录
和有记录但缺少该指标，并将差值及两侧来源导出到私有目录。

从 dev17 起可[先转换已有 Trainer 历史](37-trainer-history.md)，再单独预检和接收 JSONL。

## 准备文件

单份文件最多 1 MiB、8192 条数据、32 个片段与拆分组合。用无 BOM 的 UTF-8，
每个物理行连同行尾最多 1024 B。行尾可为 LF 或 CRLF，末行可以没有换行。
不允许空行、未知列、重复字段、嵌套结构或表达式。格式须显式选择。

CSV 有唯一标题行，每行列数相同，不用引号。以下样例可保存成 `measurements.csv`。
第二条 train 记录只提供损失，最后两行对应重新计数后的片段。

```csv
step,segment,split,epoch,loss,accuracy
0,0,train,0,0.80,0.52
10,0,train,,0.48,
10,0,val,1,0.52,0.71
0,1,train,0,0.46,0.74
10,1,val,1,0.41,0.76
```

JSONL 每个物理行写一个平面对象。以下三行是一份独立样例。

```jsonl
{"step":0,"split":"train","lr":1e-3,"loss":0.8}
{"step":8,"split":"train","lr":0.0005,"loss":0.61}
{"step":8,"split":"val","accuracy":0.72,"f1":null}
```

| 字段 | 限制 |
|---|---|
| `step` | 必填，0 到 9007199254740991 的整数。同一片段和拆分内严格递增，可以跳号 |
| `split` | 必填，`train`、`val`、`test` 三选一 |
| `segment` | 从 0 到 63 的整数，缺省为 0。文件中不得回退。计数重启时显式增加 |
| `epoch`、`samples` | 整数范围与 step 相同。同一片段和拆分内不得回退 |
| `elapsed_s` | 非负秒数。同一片段和拆分内不得回退 |
| `loss`、`lr` | 损失为非负原值，单位由来源定义。学习率须大于 0 |
| `accuracy`、`f1`、`uar` | 0 到 1 的比例。72% 录为 `0.72`。请自行核对统计口径 |

每条数据至少填一个有效测量值，可选数值缺失时省略字段，用 CSV 空单元格或
JSON null。缺失与零分别统计。整数须用无前导零的非负十进制数字。
其他数值使用 JSON 数字写法，单个数值最多 64 B，允许科学计数法。
拒绝非有限、溢出或下溢至零的非零值。非整数字段按 64 位浮点数解释，
原始文件仍保留写入时的数字文本、行序和换行。

## 命令行预检与批准

Windows 示例假设从独立安装目录运行。Linux 或 WSL 在私有目录中用
`App/bin/python -I -B -m labmoor controller --home "$Root"` 加相同子命令。
选择普通文件，避开链接、控制根和应用目录。标签为 1 至 48 个允许的汉字、
英文字母、数字、空格、点、短横线或下划线，至少一个汉字、字母或数字，
首尾不能有空格。

```powershell
$Python = (Resolve-Path -LiteralPath .\App\Scripts\python.exe).Path
$Root = (Resolve-Path -LiteralPath .\Controller).Path
$File = Join-Path $PWD 'measurements.csv'
function Invoke-LabMoorMeasurement {
    & $Python -I -B -m labmoor controller --home $Root @args --json
}
$Chosen = @('--file', $File, '--format', 'csv', '--label', '训练与验证 A')
$Review = Invoke-LabMoorMeasurement series-import @Chosen | ConvertFrom-Json
$Review.preview | ConvertTo-Json -Depth 10
```

不带 `--accept` 时仅在本机解析选中文件，不连接服务，也不创建控制根。
先核对 `label`、`format`、`size`、`sha256`、统计与保留标记。确认允许保留
这些原始字节后，再执行下面的操作。每项独立写决定使用新的 32 位小写十六进制
`--request`。保存本次决定的 ID，以便遇到中断时核对。

```powershell
Invoke-LabMoorMeasurement start
$Decision = [guid]::NewGuid().ToString('N')
$Accepted = $Review.preview.sha256
$Receipt = Invoke-LabMoorMeasurement series-import @Chosen --accept $Accepted --request $Decision | ConvertFrom-Json
$Receipt
$Id = $Receipt.series.id
Invoke-LabMoorMeasurement series-info --series $Id
```

每次重新选文件都会完整预读和核对摘要。后台只接收限定的元数据和选定的文件
字节。若最后一段已提交，回执为 `QUEUED`。用 `series-info` 查看最新状态，
只有 `READY` 才能查看原始行、曲线或导出。文件 SHA-256 用于核对字节。
`receipt` 另行绑定核验结果，不能用它代替文件摘要。

### 分次提交与中断处理

- 大文件首次批准时可在同一条 `series-import` 命令加入 `--max-parts 1`。
  可选范围 1 到 22，每段最多 49152 B，按完整行分段。到达指定段数即结束当前
  进程的发送。若还有剩余，状态为 `RECEIVING`，不在后台继续读取本地文件。
- 从 `series-info` 取得当前 `revision`。以下暂停和恢复示例只适用于尚未收齐的
  文件。两次操作都只改变接收状态。每次状态改变或接收一段，版本向前推进。
  当前版本达到 100 后不再允许新增暂停，可以继续接收或取消。
- 关闭窗口或等待核验期间不确定上次结果时，先读 `series-info`。
  若创建回执丢失，先用 `series-list` 核对完整摘要、格式、标签和大小。
  `SERIES_CONFIRM_CREATE` 表示找到了相符记录，仍需确认原决定。
  用原创建参数和原 `--request` 可核对幂等创建。记录已有字节时，重放创建只读回进度。
- 发送一段超时后，CLI 会核对已收到的字节数和版本。若进度与该段一致，
  返回 `reconciled=true` 并停止发送。遇到 `SERIES_UNCONFIRMED`、连接错误、
  `SERIES_CONFLICT` 或 `REQUEST_CONFLICT`，先刷新记录。不要跳过游标、不用新
  创建请求代替原决定。继续接收须带 `--series` 重选完整文件，核对后单独批准。

```powershell
$Current = Invoke-LabMoorMeasurement series-info --series $Id | ConvertFrom-Json
$Pause = [guid]::NewGuid().ToString('N')
Invoke-LabMoorMeasurement series-pause --series $Id --revision $Current.series.revision --request $Pause
```

要从 `PAUSED` 继续，先恢复此文件的接收状态。若已经是 `RECEIVING`，
跳过下面的 `series-resume` 步骤。

```powershell
$Current = Invoke-LabMoorMeasurement series-info --series $Id | ConvertFrom-Json
$Resume = [guid]::NewGuid().ToString('N')
Invoke-LabMoorMeasurement series-resume --series $Id --revision $Current.series.revision --request $Resume
```

再次核对所选文件与原记录一致，沿用上文已核对的 `$Chosen` 和 `$Accepted`。

```powershell
$Continue = [guid]::NewGuid().ToString('N')
Invoke-LabMoorMeasurement series-import @Chosen --series $Id --accept $Accepted --request $Continue
```

放弃未完成的文件时，用 `series-cancel --series ID --revision N --request REQUEST`。
取消后不能续接。每根最多 128 条记录，含取消记录，原始字节额度共 8 MiB。
`series-list` 的 `budget.used` 统计已收到的字节，`reserved` 为未完成文件预留的余量，
`available` 为剩余额度。数据库、备份、临时文件与导出另占磁盘空间。
同一摘要不能同时有多条未取消记录。

### 查看来源、曲线与导出

```powershell
Invoke-LabMoorMeasurement series-list --limit 20
Invoke-LabMoorMeasurement series-info --series $Id
Invoke-LabMoorMeasurement series-data --series $Id --after 0 --limit 50
Invoke-LabMoorMeasurement series-curve --series $Id --segment 0 --split train --metric loss
$Copy = Join-Path $PWD 'measurements-copy.csv'
Invoke-LabMoorMeasurement series-export --series $Id --out $Copy
```

- 列表每页最多 50 项，下一页用 `--before` 加上次返回的 `next`。
  原始行每页最多 100 项，下一页用 `--after` 加上次的 `next`。
  两者均默认 20 项，`next=null` 表示结束。
- `index` 是数据行序号，`line` 是从 1 起的物理行号，CSV 包含标题行。
  `offset` 是原文件中从 0 起的字节位置。该行的 `length` 和 `sha256` 包含原行尾。
- 每个片段和拆分独立统计。曲线报告该指标的有效数 `n`、缺项 `missing` 及全量范围。
  200 个有效值以内全部显示。超出时保留首尾，在中间 99 个按位置划分的桶内
  选最小和最大值，按原顺序去重，最多 200 个点。缺步不插值，绘图采样不改变统计。
- 导出只写私有目录里的新文件。CLI 分段核对位置和摘要，再核对总长度、完整摘要和
  暂存文件，最后发布。已存在的同名文件即使内容相同也不覆盖。导出保持原格式，
  不按扩展名转换。

约束见 [ADR-0065](adr/0065-local-measurements.md)，复验见
[命令行与签名服务验证](evidence/P08/series-cli.md)。
