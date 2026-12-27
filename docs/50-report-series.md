# 将研究报告里的历史指标转成数值序列

要在本机比较几次训练，先从每份已保存的研究报告中选一个实验，导出数值文件和来源索引。
确认文件与原报告相符后，再到**独立的本机 CPU 工作台**预检数值文件，决定是否保留。

由原操作员用创建报告时的研究控制根复核和转换。CPU 根单独接收 `measurements.jsonl` 和你填写的标签。
两个根不共享台账。转换不连接计算节点、不触发补读，也不会自动导入或提交训练。
`provenance.json`、旧报告和原研究根的证据请另行私存。

## 从历史行转换

1. 在研究工作台进入「已保存报告」，点「复核并打开」。按[第 48 章](48-research-report-library.md#复核旧报告)
   核对报告摘要和终态。按报告内序号选择实验，展开「查看原实验身份与来源」，核对 Run、
   Attempt 和指标来源。后来补读到的结果不会填进原报告。
2. 点「转换数值序列」。在「输出步数的原横轴」选 `step`、`epoch` 或 `iteration`。
   横轴所选列的值将成为输出的 `step`。从可用指标中选 1 至 8 列，把「不使用」改为目标分区。
   每列旁的数量只计有值的行。只有汇总、缺少横轴或没有受支持的历史指标时，无法转换。
3. 若报告仅保留最近一段，先确认这段历史能回答你的问题。确实接受时勾选
   「我确认仅转换原报告保留的不完整历史」。每个来源最多保留最近 1,024 条历史。
   原汇总、曲线上的样本序号和其他实验都不能用来补缺。
4. 点「预览转换」，核对原历史条数、使用和跳过的条数、各列去向、分区统计及上游警告。
   在下载目录以外记下报告摘要、实验序号、横轴、列选择和顺序、截断选择及「预览 SHA-256」。
   另核对两份文件各自的长度和摘要。
5. 准备一个全新的本机私有空目录。分别选「下载数值 JSONL」「下载来源索引」，
   确认下载完成且保留原名 `measurements.jsonl`、`provenance.json`。展开
   「从原研究根复核两份下载」，用下方 `--check` 步骤复算落盘文件。

目录应在两个控制根、应用、源码树和共享或同步目录之外。避免链接。下载名带编号时，
先排查是否混入其他实验的结果，再选另一个空目录重新下载。
Windows 先核对目录继承权限。Linux 下父目录、结果目录和文件均须归本人且不向组或其他人开放。

## 怎样选择列和拆分

| 原历史列 | 可选拆分和输出指标 |
|---|---|
| `loss`、`accuracy` 或 `acc`、`f1`、`uar` | 可指定 `train`、`val`、`test` 或 `recorded`。`acc` 输出为 `accuracy`，其余同名 |
| `lr` 或 `learning_rate`、`elapsed_seconds`、`samples` | 同上。分别输出 `lr`、`elapsed_s`、`samples` |
| `train_loss`、`train_accuracy` | 只进 `train`，分别输出 `loss`、`accuracy` |
| `val_loss` 或 `validation_loss`、`val_accuracy` 或 `validation_accuracy` | 只进 `val`，分别输出 `loss`、`accuracy` |
| `test_loss`、`test_accuracy` | 只进 `test`，分别输出 `loss`、`accuracy` |

- 「按原行 · recorded」要求通用列有值的每一行都能从 `split` 或 `part` 判定拆分。
  `train` 对应训练，`validation` 和 `valid` 对应验证，`test` 对应测试。仅有 `stage` 不够。
  `eval` 必须由你明确指定验证或测试，先核对评估协议。手选也须与原行标记一致。
  `split` 和 `part` 互相冲突的入选行会被拒绝。
- 一行可同时含多个固定分区的列。同一原行中属于同一拆分的值合并为一条，依次输出
  `train`、`val`、`test`。每个字段只能选一次，每个拆分的同一指标只能有一个来源。
  `recorded` 会占用该指标的全部拆分。例如 `loss=recorded` 不能与 `val_loss=val` 同选。
- 选作步数的值必须是非负整数。报告保留的数值绝对值小于 10¹⁵，转换也受此限制。
  步数在每个拆分内严格递增，同一步的不同原行不会合并。
  每列至少有一个值。没有所选值的行才会跳过。遇到缺轴、重复步或倒序时，先查原行。
  转换不会排序、推断重启或插值。
- 准确率、F1 和 UAR 须在 0 到 1 之间。数值 95 不会自动除以 100。
  学习率须为正，损失和耗时非负，样本数须为非负整数。样本数和耗时在各拆分内不能回退。

## 用三条历史核对转换结果

假设一份单实验合成报告的指标来源如下。只用它说明列和行的关系。实际转换必须从
已核验的报告开始，不要用这段文本替换原件。

```json
{
  "history": [
    {"step": 10, "loss": 0.5, "val_loss": 0.625},
    {"step": 15, "accuracy": 0.75},
    {"step": 20, "loss": 0.25, "val_loss": 0.375}
  ],
  "split": "test",
  "loss": 0.125
}
```

本例已确认 `loss` 是训练损失。选 `step`，把 `loss` 设为「训练 · train」，
把 `val_loss` 设为「验证 · val」，其余列保留「不使用」。
第 15 步没有所选数值，独立的测试汇总 0.125 不进入序列。3 条历史使用 2 条、跳过 1 条。
每条先输出训练再输出验证，片段 0 共 4 行。标准 JSONL 为 157 B，含最后一个 LF。
整份数值文件的 SHA-256 为
`052f43f9776639379f61978a817abeb21ad5c5d6d1bf1037d674c58e130c05d0`。
不同实验即使数值文件相同，来源索引和预览摘要也可能不同。

## 用命令行导出或复核

在本机私有父目录打开 PowerShell。`$Py` 指向已核对的应用解释器，`$Store` 使用创建报告时
原研究根的绝对路径，保留原拼写。`--home` 放在 `research` 之前。先列出实验 1 的可用列。
使用其他报告时，按实际实验序号和列名修改示例。

```powershell
$ReportSha = Read-Host '报告 JSON 的 SHA-256'
$Selection = @('--report', $ReportSha, '--experiment', '1')
& $Py -I -B -m labmoor --home $Store research report-series @Selection --json
```

查看 `series.axes` 和 `series.fields`。仅在 `series.limited=true` 且接受截断时，
在下方两行之间加入 `$Columns += '--allow-limited'`。后续命令沿用相同选项和列顺序。

```powershell
$Columns = @('--axis', 'step', '--column', 'loss=train', '--column', 'val_loss=val')
& $Py -I -B -m labmoor --home $Store research report-series @Selection @Columns --json
```

核对 `series.summary`、`series.output` 和 `series.index`。`--expect` 使用确认过的
`series.digest`。浏览器下载的文件请用当时记录的「预览 SHA-256」，不要换用新预览或单个文件的摘要。

```powershell
$Expected = Read-Host '已核对的预览 SHA-256'
$Out = Join-Path $PWD 'report-series-01'
```

**仅需命令行新建导出时**运行下一条。`$Out` 必须尚不存在，已有空目录也会被拒绝。
成功时 `written=true`。已有浏览器下载时跳过此步，并让 `$Out` 指向下载结果目录。

```powershell
& $Py -I -B -m labmoor --home $Store research report-series @Selection @Columns --expect $Expected --output $Out --json
```

**两种方式都做只读核验**。结果目录必须恰好只有上述两个原名文件，不能另放摘要、说明或隐藏文件。
命令会从原研究根复核报告、重新转换并逐字节核对两份文件。仅在 `verified=true` 后使用。

```powershell
& $Py -I -B -m labmoor --home $Store research report-series @Selection @Columns --expect $Expected --check $Out --json
```

| 提示 | 先核对什么 |
|---|---|
| `REPORT_NO_DATA`、`REPORT_SERIES_LIMITED` | 所选实验有无可转换历史，是否只保留了最近一段 |
| `REPORT_SERIES_MAPPING`、`REPORT_SERIES_SPLIT` | 列名、重复目标、拆分与原行标记是否一致 |
| `REPORT_SERIES_AXIS`、`SERIES_ORDER`、`SERIES_NUMBER` | 所选行的横轴、拆分内的步序、计数、单位与取值范围 |
| `REPORT_SERIES_CHANGED` | 当时的预览摘要、选项顺序、目录内容和文件字节是否相符 |

原报告或历史证据无法复核时，也不能凭这两份文件恢复验证。保留现场，不覆盖或修补原件。

## 在独立 CPU 根导入并回查

1. 在本机 CPU 工作台「指标文件」→「预检与转换」中按[预检训练日志](44-file-preview.md)
   选择「标准 JSONL」，只选 `measurements.jsonl`。点「核对原件」，确认可向本机服务发送
   全文后再勾选并点「发送并预检」。核对文件摘要与研究端的 `series.output.sha256` 相同。
2. 要持久保留时，填写不含隐私的「本机标签」，点「核对导入」，确认保留后点「开始接收」。
   数值文件和标签会进入 CPU 控制根和后续明文备份。来源索引留在原私有目录。
3. 等待「已就绪」。按[查看来源曲线与导出](32-local-measurements.md#查看来源曲线与导出)
   选片段 0、`val`、`loss`。本例第 20 步的值是 0.375，对应 JSONL 第 4 行。
4. 在 `provenance.json` 的 `lines` 中找到 `line=4`，把 `sha256` 与 CPU 端的行摘要核对。
   `history_row=3`，`csv_line=4`，对应原报告 `measurements.csv` 中从字节偏移 110 开始的
   29 B。按 `csv_sha256` 核对这一行，包含 CRLF 行尾。前面的 `source.csv_sha256`
   则指整份 CSV。另核对索引中的报告摘要、实验序号、Run、Attempt、快照、环境、Runner 和指标来源摘要。

数值文件上限 1 MiB，索引上限 2 MiB。仅转存数值不能证明实验协议可比。做[多组比较](40-measurement-cohorts.md)
或[验证选步](47-validation-selection.md)前，另行核对数据集、单位、原始横轴、种子和拆分，保留独立测试集。
