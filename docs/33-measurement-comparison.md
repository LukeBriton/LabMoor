# 按步比较两次训练

适用 dev14 至 dev18 的[本机控制器](27-local-controller.md)。无需登记项目或执行任务。
[导入 CSV 或 JSONL](32-local-measurements.md) 后，操作员可以在已有资料间对齐步号，
查看曲线、差值和每个值的原始位置。仅使用你明确选择并已获准留在本机的文件。
原件、比较结果和标签均不能通过 MCP 读取。此流程与[合成试验配对](31-controller-reports.md)分开。

## 用离线包复核一个例子

1. 在「指标文件」分别选择 `metrics.synthetic.csv` 和 `metrics.candidate.synthetic.csv`，
   以 CSV 格式导入。建议分别标为「示例基线」和「示例候选」。两份都是手工构造的数据。
   核对摘要并确认保存原件，等待两项都变为 READY。若验证队列暂停，须先决定是否恢复队列。
2. 打开「示例基线」，在曲线区域选「按步比较」。将前者作为基线，后者作为候选。
   两侧都选片段 0，共同拆分选 val，共同指标选 F1。选择「核对来源」。
3. 比对两侧 ID、文件摘要、片段、拆分、有效值数量和步号范围。
   本例的步号指相同口径的训练更新次数，F1 使用 0 至 1 比例。
   确认后选「查看比较」。下表的差值保留两位小数，文件保留浮点计算值。

| step | 基线 F1 | 候选 F1 | 候选减基线 | 怎么读 |
|---:|---:|---:|---:|---|
| 10 | 0.36 | 0.39 | +0.03 | 两边都有值 |
| 20 | 0.51 | 0.48 | −0.03 | 最小差值 |
| 30 | 缺此指标 | 缺此指标 | — | 两行都存在 |
| 40 | 0.60 | 无记录 | — | 候选在此步没有 val 行 |
| 50 | 0.59 | 缺此指标 | — | 候选第 11 行有 loss，未记录 F1 |
| 60 | 0.63 | 0.69 | +0.06 | 最大差值，也是最后一次可比记录 |
| 70 | 无记录 | 0.67 | — | 仅候选在此步有记录 |

共 7 行，3 行两侧都有值，2 行仅基线有值，1 行仅候选有值，1 行均无值。
+0.06 即增加约 6 个百分点。单个步号只回答该步的记录差异。不能将 3 行当成
3 次独立重复实验，也不能据此判断一种训练方法更好。

4. 在图上点选一个步号，或用方向键选择，回车查看来源。也可输入 45 定位，
   页面会提示没有这一步并列出从 50 开始的行。点候选的行号，核对物理行和
   字节位置。CSV 的标题行占一行，JSONL 从第一条开始计行。字节偏移从零算起，
   长度包含实际行尾。无记录的一侧没有原行链接。
5. 如获准保留结果，选「导出完整比较」，核对位置、两侧来源、指标和行数后确认。
   记录证据摘要和两个文件各自的字节数及 SHA-256。改换指标或调换方向需要重新复核。

## 用自己的数据时先核对口径

- 操作员负责核对数据集版本、评测人群、标签映射、指标定义、平均方式和单位。
  例如 micro F1 与 macro F1 都可能被命名为 `f1`，本工具无法自动判断。
- 确认每侧 `step` 代表同一个计数器。不同梯度累积、批大小、步数重置和采样频率
  都可能影响解释。允许比较同一原件的两个不同片段，不能选同一片段两次。
  每侧所选片段和拆分至少有一行记录该指标。
- 表和摘要使用所有步号的并集。仅同一步、同一拆分且均有该指标才计算差值。
  不平移、不补零、不插值。没有交集时仍列出来源及缺失，极值与末次差值为空。
- 最小与最大差值同值时取首次。超过 128 行时图上标记取样，按行序分成 21 个区间，
  保留首尾和每区间两侧原值及差值的首次极值。图不跨省略行或缺项连线。
  表格、统计和导出均为全量。整数计数保持精确，浮点数相减可有末位舍入误差。

## CLI 复核与导出

在已启动的独立安装目录打开 PowerShell。Linux 可改用 `App/bin/python` 和对应路径。
以下命令需要本机操作员权限。先核对 READY 项的 ID、标签、SHA-256 和 receipt。

```powershell
$Python = (Resolve-Path -LiteralPath .\App\Scripts\python.exe).Path
$Root = (Resolve-Path -LiteralPath .\Controller).Path
function Invoke-LabMoorAlignment {
    $Reply = & $Python -I -B -m labmoor controller --home $Root @args --json
    if ($LASTEXITCODE -ne 0) { throw $Reply }
    $Reply | ConvertFrom-Json
}
(Invoke-LabMoorAlignment series-list --limit 20).items |
    Format-Table id,label,state,rows
$Left = Read-Host '已核对的基线 ID'
$Right = Read-Host '已核对的候选 ID'
$Pair = @('--baseline',$Left,'--baseline-segment',0,'--candidate',$Right,
          '--candidate-segment',0,'--split','val','--metric','f1')
$Review = (Invoke-LabMoorAlignment series-compare @Pair).preview
$Review | ConvertTo-Json -Depth 6
```

确认两侧口径一致后才执行下段。下一页使用返回的 `next`。步号 0 有效，
应与 `$null` 显式比较。按步号定位可改用 `--from-step 45`，会包含等于该步的行。
`--after` 只接受已存在的步号并跳过该步。两者互斥，超过末步时定位返回空页。

```powershell
$Page = Invoke-LabMoorAlignment series-compare @Pair --reviewed $Review.digest --limit 5
$Page.items | ConvertTo-Json -Depth 6
if ($null -ne $Page.next) {
    (Invoke-LabMoorAlignment series-compare @Pair --reviewed $Review.digest --after $Page.next).items
}
$Page.comparison | ConvertTo-Json -Depth 6
```

单页默认 20 行，最多 100 行。核对证据后另行导出，不加分页参数。

```powershell
$Files = Invoke-LabMoorAlignment series-compare @Pair --reviewed $Review.digest --export $Page.comparison.evidence
$Folder = Join-Path $Root $Files.directory
foreach ($Info in @($Files.json,$Files.csv)) {
    $Path = Join-Path $Folder $Info.file
    if ((Get-Item -LiteralPath $Path).Length -ne $Info.bytes -or
        (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash -ne $Info.sha256) {
        throw '导出核对失败'
    }
    $Info
}
```

## 文件、恢复与限制

- 仅在私有根 `comparisons/<证据摘要>/` 写入。完整 `comparison.json` 含预览、统计及每条
  来源行位置，文件 SHA-256 即证据摘要。`aligned.csv` 含步号、原值、原行位置和差值，
  无文件标签。空白原值但有行号表示存在记录而该值缺失。极大整数请按文本或精确整数读取，
  部分表格软件会舍入。原文件字节需从指标页另行导出。
- 同一证据重复导出只补齐缺失且其余内容一致的文件。若响应中断，先核对位置、摘要和
  已生成内容。若文件冲突，停止写入并调查，切勿用损坏结果覆盖其他副本。
- 总计最多 32 个比较目录、96 MiB。达到任一上限时仍可读取原始资料、查看和分页。
  [离线备份](30-controller-backup.md)包含原件，不含比较目录。恢复到新根后可用相同
  ID、选择和口径重新核对生成。仅限有权接收内容的操作者接触明文备份与导出。
- dev15 使用 8007，dev16 和 dev17 使用 8008，dev18 至 dev20 使用 8009，dev21 和 dev22 使用 8010，dev23 至 dev25 使用 8011。接续旧资料请先停机并[恢复至新根](30-controller-backup.md)。
- dev13 与 dev14 同为 8006，另装应用后须先停机再切换。只有声明
  `local-alignment-1` 的服务支持按步比较。旧版没有此入口，原始数值文件仍可使用。
