# 导入前预检与转换训练日志

在 dev24 至 dev33 的[本机 CPU 工作台](27-local-controller.md)打开「指标文件」→「预检与转换」，
先检查整份文件，再决定是否保留。标准 CSV 和 JSONL 可以直接预检。
[Trainer JSON](37-trainer-history.md) 和 Lightning CSV 可以先转成标准 JSONL。
dev26 还支持[TensorBoard 事件文件](46-tensorboard-scalars.md)，先查标签再决定采集哪些标量。
如果原件不应发送给本机后台，请用下方离线命令。仅处理有权使用且已经停止变化的本机文件。

## 在工作台试转

1. 「文件类型」选「Lightning CSV」，在「选择原件」处点「选择文件」，选随包的
   [合成宽表](../examples/lightning.synthetic.csv)。保留默认选项。
   点「核对原件」，浏览器先计算大小和 SHA-256。本例为 216 B，原件摘要为
   `bc009829e0a29575ba0c3ad3cb7638634f50abb7dd82b461aaf0c9657a708de1`。
2. 排除凭据和无权处理的内容。确认允许将**整个原件**（含未选列）送到本机服务后，
   在弹窗勾选同意并点「发送并预检」。文件名和本机路径不会另行发送。
   在「转换结果待核对」检查 8 列、7 条数据，片段 0 的 train 和 val 各 3 行。
   记录本次选项和完整预检摘要 `preview.digest`，保存在结果目录以外。
3. 分别点「下载 JSONL」和「下载来源索引」。把 `measurements.jsonl` 与
   `provenance.json` 按原名存入同一全新私有目录。在浏览器中确认两份下载均已完成，
   再按下方命令核验落盘文件。原件请另外保管。
4. 只想检查时点「关闭预检」。要保留数据时，另填「本机标签」，点「核对导入」。
   核对接收的是标准原件或转换后的 JSONL，确认允许保留后再勾选并点「开始接收」。
   离开预检后也可从[指标文件](32-local-measurements.md#从工作台开始)选择已核验的
   JSONL 单独导入或续传。转换原件和索引不随 JSONL 导入。

预检或提取文件时请保持标签页在前台。更改选项会清空结果。
每次预检从开始发送起限 180 秒，服务同时最多暂存两份。预检使用本机服务内存，
不登记、不占接收额度、不写入备份。关页后不能续预检，超时、重新配对或停服后需重做。
已下载的文件仍在本机。**导入的字节和标签会进入控制根及明文备份**，取消仍保留已收到的部分。
研究工作台和 MCP 没有这项预检入口。

## 从曲线查回原件

默认转换得到 408 B、6 行 JSONL，摘要为
`ccd67f5667a9f39fc9c143e2b795c06ecf9e046d5d33def4404d5aca5eac04f6`。
导入就绪后选片段 0、val、准确率。第 10 步为 0.76，第 20 步缺测，第 30 步为 0.84。

选中第 10 步，来源为 JSONL 第 2 行。查索引 `lines` 中 `line=2` 的条目，
先将 `sha256` 与[逐行记录](32-local-measurements.md#查看来源曲线与导出)核对，再看 `fields`。

| 字段 | 原 CSV 物理行 | 核对结果 |
|---|---|---|
| `accuracy` | 4 | 第 6 列 `val_acc` 为 0.76 |
| `loss` | 3、4 | `0.65` 与 `0.650` 精确相等，保留最早写法 |

表头是第 1 行。`source_lines` 按原行号给出从零起的字节偏移、长度和摘要，计入行尾。
本例第 3 行从偏移 90 开始，长 18 B。第 7 行没有选中数值，未列入行索引，
整份原件摘要仍覆盖它。第 10 步的训练行也合并了第 2 行的损失和第 3 行的学习率。
因此共合并两次（`merged=2`），只有验证损失重复（`duplicates=1`）。

## 离线写入与只读核验

Windows 在已安装的私有解压目录打开 PowerShell。Linux 或 WSL 使用
`App/bin/python -I -B -m labmoor controller lightning-convert` 和相同选项。
无需启动服务或指定控制根。选用本机普通文件，避开链接、共享盘、应用和控制根目录。
Windows 请核对继承权限，Linux 下输出的父目录应归本人且不向组和其他人开放。

```powershell
$Python = (Resolve-Path -LiteralPath .\App\Scripts\python.exe).Path
$Source = (Resolve-Path -LiteralPath .\lightning.synthetic.csv).Path
$Out = Join-Path $PWD 'converted-lightning'
function Convert-LabMoorCsv {
    $Reply = & $Python -I -B -m labmoor controller lightning-convert --file $Source @args --json
    if ($LASTEXITCODE -ne 0) { throw $Reply }
    $Reply | ConvertFrom-Json
}
$Review = Convert-LabMoorCsv
$Review.preview | ConvertTo-Json -Depth 10
```

默认仅预览。核对原件、列映射、分段、忽略计数和输出摘要。随包示例的默认预检摘要为
`7e0be8fb7b637d62cc557c33a2b840912c17f6df09f15588736733e034ddeb41`。
若要在本机写入，请保存已核对的摘要，再指定**尚不存在**的新目录。

```powershell
$Digest = $Review.preview.digest
$Saved = Convert-LabMoorCsv --out $Out --accept $Digest
if (-not $Saved.written) { throw 'Write failed' }
```

核验浏览器下载或以前的结果时，跳过写入，把 `$Out` 指向只含这两份文件的目录，
`$Digest` 设为**当时保存的预检摘要**。沿用原件和原选项，逐字节复算核对。不会修复文件。

```powershell
$Check = Convert-LabMoorCsv --verify $Out --accept $Digest
if (-not $Check.verified) { throw 'Verification failed' }
```

后续[命令行导入](32-local-measurements.md#命令行预检与批准)请选 `measurements.jsonl`，
格式用 `jsonl`。导入批准使用单独核对的 **JSONL 文件摘要**，转换摘要不能代用。

## 调整列和分段

- 默认识别 `train`、`val`、`test` 加下划线或斜线，后接 `loss`、`accuracy`、`f1`、`uar`、
  `lr`、`elapsed_s` 或 `samples`。`acc` 表示 `accuracy`，独立 `lr` 属于训练。
  未选列不输出，缺测不插值。请自行核对[指标单位](32-local-measurements.md#准备文件)，百分数不会自动转成比例。
- 本例第 7 列 `val_f1_epoch` 明确定义为验证 F1 比例，默认忽略。若只需验证损失和 F1，
  在「列映射」分两行填 `5:val:loss`、`7:val:f1`。列号从 1 起，**替换全部默认映射**。
  每列、每个拆分下的同一指标只能选一次，不能映射 `step` 或 `epoch`。
  等价命令应只得到 3 行 val。写入和核验须重复这些选项并用新的预检摘要。

```powershell
$Mapped = Convert-LabMoorCsv --map 5:val:loss --map 7:val:f1
$Mapped.preview | ConvertTo-Json -Depth 10
```

- 只在实际重启时填写「重新计数位置」，多个编号按升序用英文逗号分隔。
  CLI 重复使用 `--restart-at N`。Lightning 计含表头的物理行，Trainer 计从 1 起的历史记录。
  前段和边界行都要有选中值。选择「省略恰为零的学习率」或 `--omit-zero-lr` 后，
  精确零只计入省略数，其他指标仍保留。
- Lightning 原件限无 BOM 的 UTF-8，4 MiB、16,384 条数据、128 列、每行 16 KiB。
  逗号分列，双引号可转义，单条记录不能跨行。数据行的 `step` 必填，`epoch` 可空，
  两者均用非负整数。转换后的 JSONL 仍限 1 MiB、8192 行、32 个片段与拆分组合，索引限 8 MiB。

遇到 `LIGHTNING_CONFLICT` 请核对同一步的数值和轮次。遇到 `SERIES_ORDER` 先核实是否重新计数。
`PREVIEW_CLOSED` 需重做预检。`LIGHTNING_CHANGED` 请复查原件和选项，改动备注或换行也会影响摘要。
`LIGHTNING_VERIFY` 请检查文件名、数量和内容。写入中断可能只留下索引，保留原目录并另选新目录。
