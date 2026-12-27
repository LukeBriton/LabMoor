# 按共同种子或折号比较多组训练

用[本机指标文件](32-local-measurements.md)回答一个具体问题。假如两套模型都在第 500 步记录了
验证集 F1，能否在相同的随机种子上比较它们？如果某组只在第 499 步或第 501 步记录了数值，
本工具会列出缺项，排除对应种子。若只想对照两条完整曲线，可用[按步比较](33-measurement-comparison.md)。
如果各份训练按验证集分别挑选检查点，参见[验证集选步与测试集对照](47-validation-selection.md)。

## 在工作台操作

1. 用 dev20 打开同一合成控制根的「指标文件」。为每个模型、每个种子分别接收一份
   CSV 或 JSONL，等到显示「已就绪」。可先[转换 Trainer 历史](37-trainer-history.md)。
2. 进入「按种子或折号比较」，选择种子或折号、验证集或测试集、指标和准确的步号。
   用第一组作基线。为每份文件选择片段号，填写与其他组对应的种子或折号。
   同一文件只能用一次，不能把一次训练的重启片段当作独立重复。
3. 点「预览分组与来源」。逐项核查文件、摘要、片段、拆分、编号与步号范围。
   检查每组的预处理、数据划分、指标定义、单位、检查点选择与训练预算。
   编号相同不足以证明这些条件相同。确认可比后再勾选并点「确认并计算」。
4. 先看哪些编号被排除，再看组间差异。按需复查表格中的原行号和字节位置。
   「下载方案 JSON」保存输入分配，「下载完整证据 JSON」另含来源、点值和统计。
   组名与标签可能泄露项目信息，文件请放在私有目录。
5. 要重做，点「载入方案 JSON」，选择未改排版的工作台方案。载入只在浏览器匹配资料 ID。
   缺少资料时请核对根和接收状态。采用后重新核对来源，旧确认不沿用。
   换页、关页前请自行保存，控制器不保存这些方案和结果。

每次可比较 2 至 6 组，合计最多 24 份文件、12 个不同编号。编号取 0 至 999999，
片段取 0 至 63，步号取 0 至 9007199254740991。同组编号不能重复。只允许
`val`、`test`，以及 `accuracy`、`f1`、`uar`、`loss`。先核实指标单位，例如
百分数和 0 至 1 的比例不可混用。功能由操作员使用，不对 MCP 授权。

## 如何读结果

| 现象 | 含义 |
| --- | --- |
| `NO_MEMBER` | 该组没有为此编号分配文件 |
| `NO_SPLIT` | 所选片段内没有该拆分的记录 |
| `NO_STEP` | 找到了该拆分，但没有精确匹配的步号 |
| `NO_VALUE` | 行存在，所选指标缺失 |
| `OK` | 该格有值，所有组对应格都可用才计入共同样本 |

例如基线有种子 1、2、3，候选有 1、2、4，且所选步的值都可用。实际只比较 1 和 2。
若候选种子 2 缺 F1，就只剩一对，返回 `INSUFFICIENT`，不报均值或排名。
每个共同编号等权。各组给出均值和样本标准差。差值按同编号的候选减基线计算，
所以损失差为负才表示改善。胜平负也按指标方向判断。比较使用原始精度，显示时可能舍入。
验证集按均值排名，完全相等并列。测试集仅作描述（`DESCRIPTIVE`），不提供名次。
统计量不能证明显著性，同一数据集的各折也未必独立。请记录缺失原因，以免选择性缺失误导结论。

## 使用命令行复核

以下 PowerShell 示例从安装目录执行，沿用[启动指南](27-local-controller.md)中的独立应用和
正在运行的对应控制器。将方案和证据保存在控制根外，使用 UTF-8。Linux 可用
`App/bin/python -I -B -m labmoor controller --home "$Root"` 加相同子命令。
方案最多 32 KiB，可直接使用工作台的方案，或为 CLI 编写如下 JSON。示例 ID 为占位值，
请用 `series-list` 的实际资料 ID 替换。

```json
{
  "axis": "seed",
  "split": "val",
  "metric": "f1",
  "step": 500,
  "groups": [
    {"label": "基线", "members": [
      {"id": "00000000000000000000000000000001", "segment": 0, "unit": 1},
      {"id": "00000000000000000000000000000002", "segment": 0, "unit": 2}
    ]},
    {"label": "候选", "members": [
      {"id": "00000000000000000000000000000003", "segment": 0, "unit": 1},
      {"id": "00000000000000000000000000000004", "segment": 0, "unit": 2}
    ]}
  ]
}
```

```powershell
$Python = (Resolve-Path -LiteralPath .\App\Scripts\python.exe).Path
$Root = (Resolve-Path -LiteralPath .\Controller).Path
function Invoke-LabMoorCohort {
    & $Python -I -B -m labmoor controller --home $Root @args --json
    if ($LASTEXITCODE -ne 0) { throw "LabMoor 操作未完成" }
}
Invoke-LabMoorCohort series-list --limit 20
Invoke-LabMoorCohort series-cohort --design .\design.json
```

检查 `preview.sources` 和 `preview.design` 后，手动输入该次 `preview.digest`。

```powershell
$Digest = Read-Host "输入已核对的预览摘要"
Invoke-LabMoorCohort series-cohort --design .\design.json --reviewed $Digest
Invoke-LabMoorCohort series-cohort --verify .\evidence.json
```

最后一条命令单独使用，`evidence.json` 是之前下载的完整证据，或原样保存的成功 CLI JSON，
最多 128 KiB。工具先本机查摘要，再在当前根用同一分配重新读取原件、计算并核对每个字段。
只有设计和预览摘要会发给服务。核对 `verified`、`sources`、`common` 和 `evidence`。
若根已更换，请先核对[恢复来源](30-controller-backup.md)。核验成功仅说明结果与当前
资料一致，无法验证文件作者或实验条件。证据和方案须另行保管，不包含在控制器备份内。

出现 `COHORT_REVIEW_REQUIRED` 时先核对来源变化并重新预览。资料尚未就绪或摘要异常时，
保留原件并检查接收记录。出现 `COHORT_RANGE` 时请复核量纲和极端值，不能把溢出或下溢视为零。
