# 先按验证集选步，再核对测试结果

两个模型都训练到第 10 步，最佳验证值可能出现在不同步。dev27 的本机 CPU 工作台可为
每份训练分别选步，再对照相同种子或相同折号的测试值。只想比较统一的第 10 步时用
[按步固定的多组比较](40-measurement-cohorts.md)。选择步号不会恢复权重或运行评估，
资料中必须已有同片段、同一步的测量记录。

## 准备四份练习日志

以下示例假定已按[启动指南](27-local-controller.md)建立独立的演示应用 `App` 和控制根
`Controller`。工作台只处理自己导入的指标。请在专用的本机私有练习目录执行，避免使用
真实项目目录或研究控制根。用 PowerShell 调用已安装的 Python，生成全新目录
`selection-demo` 中的四份合成 CSV。已有同名目录会停止。此步不连接服务。

```powershell
$Python = (Resolve-Path -LiteralPath .\App\Scripts\python.exe).Path
$Root = (Resolve-Path -LiteralPath .\Controller).Path
@'
from pathlib import Path
dest = Path("selection-demo")
dest.mkdir()
trials = [
    ("A17", [0.5, 0.375, 0.4], [0.5, 0.75, 1.0]),
    ("A29", [0.4, 0.25, 0.25], [0.25, 0.5, 0.875]),
    ("B17", [0.25, 0.5, 0.375], [0.875, 0.625, 1.0]),
    ("B29", [0.75, 0.625, 0.375], [0.5, 0.625, 0.875]),
]
for code, losses, scores in trials:
    rows = ["step,split,loss,f1"]
    for step, loss, score in zip([0, 5, 10], losses, scores, strict=True):
        rows.extend([f"{step},val,{loss},", f"{step},test,,{score}"])
    with (dest / (code + ".csv")).open("xb") as target:
        target.write(("\n".join(rows) + "\n").encode("ascii"))
'@ | & $Python -I -B -X utf8 -
if ($LASTEXITCODE -ne 0) { throw "生成练习文件失败，请检查练习目录" }
Get-ChildItem -LiteralPath .\selection-demo -Filter '*.csv' | Get-FileHash -Algorithm SHA256
```

Linux 可在私有目录用 `App/bin/python -I -B -X utf8 -` 输入上方两行 PowerShell
引号标记之间的 Python 代码。四个文件只为演示选步与缺项而编写，数值不代表真实训练。

## 在工作台中复核

1. 按[指标文件指南](32-local-measurements.md)逐一核对并批准接收四个 CSV，分别用
   A17、A29、B17、B29 为标签。全部就绪后打开「指标文件」中的「验证集选步」。
2. 选择种子，验证指标选 loss，测试指标选 F1。候选步填 `0,5,10`。基线组 A 使用
   A17 和 A29，种子分别为 17 和 29。对照组 B 同样分配 B17 和 B29。所有片段填 0。
3. 先预览来源。逐组核对文件、原件摘要、拆分、候选步、编号和片段。每份文件有
   3 个验证点和 3 个验证损失。确认后才能计算并看到逐步数值及测试结果。
4. 对照下表。用行号、字节偏移、长度和行摘要[核对日志](32-local-measurements.md#查看来源曲线与导出)。
   如来自[事件文件](46-tensorboard-scalars.md)，这里的行号指转换后的 JSONL，
   可继续用保存的来源索引回查原件。
5. 下载方案和完整证据，放在私有目录。方案保留分组和选择条件，证据另含来源与结果。
   重新载入方案后核对缺项并再次确认。关闭页面前自行保存，备份不含下载文件和未确认的编辑。

| 文件 | 验证损失最低的步号 | 所选步 | 同一步的测试 F1 |
|---|---|---|---|
| A17 | 5 | 5 | 0.75 |
| A29 | 5、10 | 5 | 0.5 |
| B17 | 0 | 0 | 0.875 |
| B29 | 10 | 10 | 0.875 |

A29 的第 10 步测试 F1 更高。两次验证损失相同，所以仍取第 5 步。按照相同种子，
B 减 A 分别为 0.125 和 0.375，两个种子的平均差为 0.25，差值的样本标准差约为
0.17678。A 的均值为 0.625，B 为 0.875。这是一次描述性对照，不提供测试集排名。

## 处理缺项

2 至 6 个组，第一组为基线，至多 24 个不同文件和 12 个不同编号。同组同编号只有
一份资料，不能把同一文件的多个片段当作独立重复。种子或折号为 0 至 999999，
片段为 0 至 63。事先指定 2 至 8 个严格递增的整数步号，范围 0 至 9007199254740991。
各组使用完全相同的候选步、验证指标和测试指标。两个指标都能选 loss、accuracy、
F1、UAR。loss 越低越好，其余三项越高越好。并列最佳取最早一步，步号 0 有效。

| 状态 | 如何阅读 |
|---|---|
| `NO_MEMBER` | 该组没有声明此编号的文件。核对分组或保留缺项 |
| `INCOMPLETE_VAL` | 缺至少一个候选验证点或该点缺指标。检查读数中的 `NO_STEP` 和 `NO_VALUE`。不选步 |
| `NO_TEST_STEP` | 已按验证集选步，缺同片段同一步的测试行。保留选择，不改选 |
| `NO_TEST_VALUE` | 有对应测试行，缺该指标。核对原件，不补零 |
| `OK` | 有所选步的测试值。只有所有组都为 OK 的编号进入统计 |

仅一个共同编号时，结果为 `INSUFFICIENT`，仍可核对每份训练的选步与缺项。
至少两个共同编号时报告 `DESCRIPTIVE`。每个共同编号等权，`available` 是该组可用总数，
`n` 是参与各组配对的共同编号数。胜平负按测试指标方向逐对计算，差值始终为候选减基线。
结果不证明显著性。同一数据集各折未必独立。研究者要核对划分、不同训练的预算、
指标单位和检查点对应关系。程序无法证明测试集始终未被提前查看。
如测试结果已影响选择，应当披露这个限制。

## 命令行复验

从同一目录执行，先将工作台下载的两个文件分别放到 `selection-demo` 中。
也可以用[独立 CLI](27-local-controller.md#独立-cli)的 `series-list` 找到实际 ID，
按以下结构编写 UTF-8 方案。示例 ID 必须替换。每个 id 对应登记的资料，`unit` 为
种子或折号。方案文件最多 32 KiB，完整证据最多 128 KiB。

```json
{
  "axis": "seed",
  "select": "loss",
  "measure": "f1",
  "steps": [0, 5, 10],
  "groups": [
    {"label": "A", "members": [
      {"id": "00000000000000000000000000000001", "segment": 0, "unit": 17},
      {"id": "00000000000000000000000000000002", "segment": 0, "unit": 29}
    ]},
    {"label": "B", "members": [
      {"id": "00000000000000000000000000000003", "segment": 0, "unit": 17},
      {"id": "00000000000000000000000000000004", "segment": 0, "unit": 29}
    ]}
  ]
}
```

```powershell
function Invoke-LabMoorSelection {
    & $Python -I -B -X utf8 -m labmoor controller --home $Root @args --json
    if ($LASTEXITCODE -ne 0) { throw "请核对来源、控制器与操作结果" }
}
$Design = '.\selection-demo\labmoor-selection-design.json'
$Evidence = '.\selection-demo\labmoor-selection-evidence.json'
Invoke-LabMoorSelection series-select --design $Design
```

核对 `preview.design`、`sources` 和 `units` 后，再输入完整的 `preview.digest`。

```powershell
$Reviewed = Read-Host "输入已核对的方案与来源摘要"
Invoke-LabMoorSelection series-select --design $Design --reviewed $Reviewed
Invoke-LabMoorSelection series-select --verify $Evidence
```

最后一条命令独立使用。程序先检查文件，再让同一控制根或[核对过的恢复根](30-controller-backup.md)
重算每个选择和结果，只向服务发送设计与预览摘要。示例应返回 `verified=true`、
`sources=4` 和 `common=2`。还需核对返回的 `digest` 与 `evidence` 对应当前案例。
证据核验用于检查一致性，不证明作者身份。

若遇 `SELECTION_REVIEW_REQUIRED`，输入或来源已经变化，重新预览。`SELECTION_CHANGED`
表示没有通过证据核对，请保留原件。`COHORT_RANGE` 表示结果超出数值范围，不能当成零。
若服务没有 `local-selection-1`，先核对应用和控制器版本，不会自动切换旧根。
