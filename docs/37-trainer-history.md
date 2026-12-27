# 把 Trainer 训练历史转为本机指标文件

已有 Hugging Face Trainer 风格的 `trainer_state.json` 时，可以从 `log_history`
提取训练和验证指标。命令只读明确选中的本机文件。无需启动后台、指定控制根或安装
训练框架。原文件中的路径和回调仅作为数据读取，不会加载检查点、运行脚本或联网。

**先确认原件可在本机处理。** 选用可信本机盘上仅本人可访问的目录，避开应用目录、
控制根、共享和同步目录、链接与重解析点。Windows 请先核对继承权限，Linux 下
输出的上级目录须归当前账号且对组和其他人不开放。保留私有的原件、预览回执和
两个结果文件。摘要用于核对文件，无法证明训练结果真实、数据划分一致或指标可比。

## 用合成文件练习

以下 PowerShell 示例从独立安装目录开始，假定已将
[合成文件](../examples/trainer.synthetic.json) 放进已有的私人目录 `Private`。
Linux 或 WSL 用 `App/bin/python -I -B -m labmoor controller trainer-convert`
加相同参数。操作员选定 `--file` 之后，先在内存中预检。

```powershell
$Python = (Resolve-Path -LiteralPath .\App\Scripts\python.exe).Path
$PrivateDir = (Resolve-Path -LiteralPath .\Private).Path
$Source = Join-Path $PrivateDir 'trainer.synthetic.json'
$Chosen = @('--file', $Source)
function Convert-LabMoorHistory {
    $Reply = & $Python -I -B -m labmoor controller trainer-convert @args --json
    if ($LASTEXITCODE -ne 0) { throw $Reply }
    $Reply | ConvertFrom-Json
}
$Review = Convert-LabMoorHistory @Chosen
$Review.preview | ConvertTo-Json -Depth 10
```

按顺序检查预览。需要显式省略零学习率时，先看下方的[学习率选项](#学习率降到零时)，
选定规则后重新预检。

1. `source` 给出原文件的字节数、SHA-256 和记录总数。示例为 662 B、7 条，
   原始摘要为 `6e6d6f0bb3a4b9b49a95326f794ca6338330ffe90748e6ff8af0a8fd15a9c2f7`。
   改变换行也会改变摘要。
2. 逐项检查 `mapping` 的字段、单位和 `restart_at` 的分段。`groups`
   按片段和拆分列出行数及各字段有效数。示例有 train 和 val 各 3 行，
   其中每组各 1 行保留整数轮次。
3. `ignored` 统计未输出的记录和字段。示例忽略 1 条汇总记录、3 个额外历史字段、
   1 个额外顶层字段、4 个非整轮次。四个计数有重叠，不能相加推断行数。
4. `output` 和 `provenance` 分别列出两个文件的名称、字节数和 SHA-256。示例
   JSONL 为 467 B、6 行，摘要为
   `d9cd2b36f4940a58e07c33dce6702a195a562dd87094a8ad8555876d6f5f1398`。
   示例按缺省规则预览，`preview.digest` 为
   `3fbd3d1c8a8947ce3194f8546cf1774b3a777440e035da16e035b59223875d1c`。

人工核对后，用同一组选项和完整 `preview.digest` 写往一个**尚不存在**的新目录。
原文件、映射、分段或任一结果改变都需要重新预览。只改变原文件中的备注也会使
上次决定失效。

```powershell
$Out = Join-Path $PrivateDir 'converted-A'
$Saved = Convert-LabMoorHistory @Chosen --out $Out --accept $Review.preview.digest
if (-not $Saved.written) { throw 'No verified output' }
$Rows = Join-Path $Out 'measurements.jsonl'
$Index = Join-Path $Out 'provenance.json'
if ((Get-FileHash -LiteralPath $Source).Hash -ne $Review.preview.source.sha256) { throw 'Source changed' }
if ((Get-FileHash -LiteralPath $Rows).Hash -ne $Review.preview.output.sha256) { throw 'Rows changed' }
if ((Get-FileHash -LiteralPath $Index).Hash -ne $Review.preview.provenance.sha256) { throw 'Index changed' }
```

## 只读核验已保存的两份文件

请把已核对的 `preview.digest` 和当时的选项单独保管。再次使用已保存的结果时，
用同一原件和原选项，将写入时的 `--out` 换为 `--verify`。本例沿用原来的
`$Review`。如果要核对先前的结果，请提供当时保存的摘要，不要用新预览代替旧决定。

```powershell
$Digest = $Review.preview.digest
$Check = Convert-LabMoorHistory @Chosen --verify $Out --accept $Digest
if (-not $Check.verified) { throw 'Verification failed' }
```

核验从选定的原件重算预览、行索引和 JSONL，核对原批准摘要，再逐字节和逐文件
核对保存结果及 SHA-256。不会创建目录、写临时文件、修复结果或连接服务。
目标目录只能包含原名的 `measurements.jsonl` 和 `provenance.json` 两个普通文件。
原件、回执和额外笔记请放在别处。仅在收到 `verified=true` 后才继续。
此项核验覆盖当次读取的文件，无法阻止同一账号随后改写文件。

## 学习率降到零时

部分调度器在训练末尾写入 `learning_rate: 0`。学习率为零和没有记录学习率的
含义不同。缺省情况下，转换器会拒绝任何零学习率。若研究目的允许遗漏这些学习率，
可以明确选择下列选项。请在写入前核对省略的字段数，并在后续比较时注明。

```powershell
$Optional = @('--file', $Source, '--omit-zero-lr')
$OptionalReview = Convert-LabMoorHistory @Optional
$OptionalReview.preview | ConvertTo-Json -Depth 10
```

- 只省略十进制数学值恰为零的 `learning_rate`，包括 `0.0`、`-0.0`、
  `0e-8`。不改写为微小正数。负数、下溢成零的非零值、`"0"` 和布尔值仍拒绝。
  本来为空的学习率只计入 `null_values`。
- 同条记录的损失和验证指标仍保留。某一拆分不再有测量值时不生成该拆分的行。
  整条记录没有剩余测量时计入 `ignored.records`，不能用该记录作为分段点。
  没有任何可用行时仍拒绝转换。
- 预览和索引增加 `mapping.omit_zero_lr=true` 和 `ignored.zero_lr`。
  后者统计省略的字段数。合成示例中此数为 0，JSONL 字节不变，
  但摘要已绑定这项新选择。原默认摘要不能用于写入或核验这份结果。
  如决定采用这份预览，使用 `@Optional` 和 `$OptionalReview.preview.digest`，
  写往另一个新目录。分段、写入和核验时都应带相同选项。

## 字段和分段

| 历史字段 | 目标拆分和字段 | 要求 |
|---|---|---|
| `loss`、`learning_rate` | train 的 `loss`、`lr` | 损失非负，学习率须大于 0 |
| `eval_loss` | val 的 `loss` | 非负，保留来源单位 |
| `eval_accuracy`、`eval_f1`、`eval_uar` | val 的 `accuracy`、`f1`、`uar` | 0 到 1 的比例，不换算百分数 |
| `step` | 该记录产生的每一行 | 0 到 9007199254740991 的无符号十进制整数 |
| `epoch` | 该记录产生的每一行 | 可选，同步号范围。1.0 写为 1，1.5 计入忽略次数 |

- 字段名区分大小写。额外顶层字段计入 `top_level_fields`，历史记录中
  `train_loss`、`grad_norm` 等未映射项计入 `fields`。仅统计直接字段，
  不展开其内容。已知字段的 JSON null 计入 `null_values`。非整数轮次按来源
  记录计入 `fractional_epochs`。无可用训练或验证测量的记录计入 `records`。
- 同一条记录有两种测量时生成两行，先 train 后 val。片段内有效记录步号和
  已给轮次不能回退，包含未导出的非整数轮次。同一拆分的步号严格递增。
  不排序、不合并同一步的多条训练记录，也不从额外字段推断拆分。
- 确认发生重新计数时，在预览前追加 `$Chosen += @('--restart-at', '51')`，
  表示从第 51 条 `log_history` 记录开始片段 1。记录编号从 1 起，包含被跳过的
  记录。分段点必须能生成测量行，且前面至少有一条有效记录。多次重启按记录号
  递增重复指定。写入时保留全部选择。不要为绕过重复步号而虚构重启。
- 输入限无 BOM 的 UTF-8 JSON、4 MiB、16384 条记录。数字上限 64 B。
  最终 JSONL 仍受[指标文件限制](32-local-measurements.md#准备文件)约束，
  含 1 MiB、8192 行、每行 1024 B、至多 32 个片段与拆分组合。

## 从曲线追溯原件

`measurements.jsonl` 可以独立交给[指标文件预检](32-local-measurements.md#命令行预检与批准)。
只选这个文件，格式为 `jsonl`。先比对两次预览的文件摘要。以下示例假定已有
单独的控制根。此步仍然只在本机预览。

```powershell
$Root = (Resolve-Path -LiteralPath .\Controller).Path
$Import = & $Python -I -B -m labmoor controller --home $Root series-import --file $Rows --format jsonl --label '示例 A' --json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $Import.preview.sha256 -ne $Review.preview.output.sha256) { throw 'Review again' }
```

是否允许控制根保留这些 JSONL 字节并加入备份，需要另行决定。导入批准使用
`$Import.preview.sha256` 和新的请求 ID。原始 `trainer_state.json` 和
`provenance.json` 留在本机，由操作员独立保管。转换没有创建 Run、Attempt 或审批。

核对图上所选点的 `line` 后，找到索引中的同一行。以下示例用第 4 行，
对应源文件的第 4 条历史记录，即数组下标 3。

```powershell
$Proof = Get-Content -LiteralPath $Index -Encoding UTF8 -Raw | ConvertFrom-Json
$Line = 4
$Origin = $Proof.lines[$Line - 1]
if ($Origin.line -ne $Line) { throw 'Check the index' }
$Origin
```

`$Origin.sha256` 包含该行末尾 LF，可与 `series-data` 的同一行摘要核对。
`$Origin.record` 指向 `$Proof.source.sha256` 对应原件的记录序号。
一条来源可对应两行，也可能没有输出，不能直接用 JSONL 行号当原数组下标。

## 拒绝或中断时

| 代码 | 建议 |
|---|---|
| `TRAINER_FORMAT`、`TRAINER_DUPLICATE`、`TRAINER_FIELDS` | 检查文件是否为唯一 JSON 对象、数组成员是否为对象、各层有无重名键。已有 `split` 或 `segment` 的记录会被拒绝 |
| `TRAINER_STEP`、`TRAINER_NUMBER`、`SERIES_NUMBER` | 核对数字类型、有限性、范围和单位。零学习率默认拒绝，百分数不自动换算 |
| `TRAINER_ORDER`、`SERIES_ORDER`、`TRAINER_RESTART` | 核实步号、轮次和真实重启位置。不要自行删行或排序 |
| `SERIES_EMPTY`、`TRAINER_LIMIT`、`SERIES_LIMIT` | 检查是否有支持的非空测量、输入结构与文件上限。不会截取前缀 |
| `TRAINER_CHANGED`、`INPUT_CHANGED` | 对照原件、分段、学习率选项和已保存的预览摘要。核验已保存的结果时保留原批准记录 |
| `TRAINER_VERIFY` | 检查是否缺失、增加或改动了文件。保留原目录，不要把新的转换结果写回该目录 |
| `INVALID_REQUEST`、`INVALID_ARGUMENTS` | `--out` 与 `--verify` 二选一，均须搭配 `--accept`。仅预览时三个选项都不填 |
| `NONLOCAL_PATH`、`UNSAFE_PATH`、`UNSAFE_ROOT` | 检查本机盘、祖先目录、链接、权限和控制根边界 |
| `OUTPUT_EXISTS`、`LOCAL_IO`、`TRAINER_WRITE` | 核对目录内容、磁盘和权限。中断可能留下部分结果。保留现场，重新预览后另选新目录 |

覆盖范围和提案见 [ADR-0072](adr/0072-trainer-history.md)。
