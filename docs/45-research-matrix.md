# 从冻结草稿准备研究参数矩阵

用同一份训练代码和同一组三个随机种子比较两档学习率。
逐项核对完整参数后，可以一次保存六份独立草稿。**保存不连接节点、不选择设备、不预留资源，也不提交实验。**
原草稿保留。以后修改工作目录里的代码，不会改变这批草稿使用的冻结文件。

本章适用于 dev25 至 dev33 **研究工作台**的原操作员。使用已核对的 research v1 应用和原私有控制根。
[本机 CPU 练习](27-local-controller.md)有独立的应用和台账，练习根没有这个入口。
不要在两类根之间复制数据库、项目或凭据。矩阵操作不向 Agent 开放。

## 在工作台准备六项

在「实验队列」找一份设置可见的离线草稿。确认它还未重评、移出或提交，点「参数矩阵」。
没有合适的草稿时，在「新建实验」选已登记的项目、入口、文件和候选节点，核对环境、
数据引用、资源与输出，不指定实体卡，点「保存离线草稿」。也可从保存结果点「参数矩阵 · seed / fold」。

以入口 `run.py` 为例，假设项目支持以下「启动参数」，每行一个参数。

```text
--lr
0.01
--seed
7
--fold
0
```

从 1 开始数，**入口不占位置，选项名也要计数**。展开「冻结配置与原参数」，点「核对文件」
确认快照。两个下拉框都要选值所在的位置。dev33 可选[核对训练参数](53-training-arguments.md)，
从冻结 Python 入口查找值位置。请自行确认选项的实际含义和候选值是否适用于项目。

| 表单 | 选择 | 每行填一个值，按下列顺序 |
|---|---|---|
| 参数 | 「参数值位置」选 2，原值 `0.01` | 「参数候选值」填 `1e-3`、`0.02` |
| 重复试验 | 「重复轴」选「随机种子 seed」，「重复值位置」选 4，原值 `7` | 「重复值」填 `17`、`43`、`0` |

1. 点「预览矩阵」。应有 2 × 3 = 6 项，先列出 `1e-3` 的三个种子，再列出 `0.02` 的三个种子。
   展开「完整参数与标识」，第 4 项应为 `["--lr","0.02","--seed","17","--fold","0"]`。
2. 核对每项的输入摘要、环境、资源、时限、日志与产物上限。确认各次运行独立写入输出，
   不会覆盖其他实验。`seconds=0` 表示不限时。点「复制矩阵摘要」，将完整摘要和参数保存在本机私有目录。
3. 点「核对并保存 6 份草稿」。在弹窗复核快照、两个位置、取值顺序和资源，
   勾选「已核对两个位置的含义、每项资源与独立输出」，点「确认保存」。

要比较交叉验证折，改选「交叉验证折 fold」，本例的重复值位置应改为 6，种子仍为 `7`。
只想替换一个参数时，可沿用「参数变体」。

## 哪些值可以使用

两个位置必须不同，原值也要合规。每组填 2 至 4 个不同的值，合计 4 至 16 项。
保留原始拼写和顺序，不加引号、逗号、空格或空行。不要填写私有路径、主机实名或凭据。

- 参数最长 32 个字符。正十进制数可用科学计数法，首位有效数字所在的十进制指数为 −100 至 100。
  `1e-3` 和 `0.001` 数值相同，不能同时列为候选。
- 类别以英文字母开头，后面只用英文字母、数字或下划线，区分大小写。
  不接受 `NaN`、`sNaN`、`Inf` 或 `Infinity` 及其大小写变体。
- 种子和折号用 0 至 999999 的十进制整数。`0` 合法，`017` 不合法。

## 从命令行预览和保存

在 PowerShell 中，`$Python` 指向已核对的研究应用解释器，`$Research` 为原研究控制根的绝对路径。
先查看草稿。在 `drafts.plans` 中核对项目、`settings.argv`、`snapshot` 和 `local_source`。
若 `drafts.before` 非空，可加 `--before` 和该游标查下一页。

```powershell
& $Python -I -B -m labmoor --home $Research research drafts --json
```

选中一份与上例匹配的离线草稿，输入该项的 `id` 和 `confirm`。以下命令只预览。

```powershell
$Plan = Read-Host 'Draft id'
$Confirm = Read-Host 'Draft confirm'
$Spec = @(
    '--plan', $Plan, '--confirm', $Confirm,
    '--position', '2', '--value', '1e-3', '--value', '0.02',
    '--axis', 'seed', '--unit-position', '4',
    '--unit', '17', '--unit', '43', '--unit', '0'
)
& $Python -I -B -m labmoor --home $Research research matrix @Spec --json
```

确认 `ok=true`、`matrix.saved=false`、`matrix.count=6`。逐项核对 `matrix.rows` 的 `argv` 和
`input`。记下 **matrix.id** 的完整 64 位小写十六进制摘要。仅在决定保存后执行下一段。
`--save` 使用矩阵摘要，`--confirm` 仍是原草稿的计划摘要。任何改动，包括换序或更改数字写法，
都要重新预览。

```powershell
$Reviewed = Read-Host 'Reviewed matrix.id'
& $Python -I -B -m labmoor --home $Research research matrix @Spec --save $Reviewed --json
```

成功时 `matrix.saved=true`，矩阵摘要与预览一致。首次保存时六项均为 `DRAFT`。
同一基线与原样输入再次保存只返回该批的当前记录，不补建已移出的成员。
确需独立的第二批时，先另存一份新的基线草稿。

## 回查矩阵和处理缺项

在「实验队列」点「参数矩阵与回查」，粘贴完整矩阵摘要，点「回查矩阵」。
也可从原始成员点「查看矩阵」。用「刷新记录」重读本机台账。
命令行中将 `$Reviewed` 设为当时保存的矩阵摘要，再运行以下命令。

```powershell
& $Python -I -B -m labmoor --home $Research research matrix-view --matrix $Reviewed --json
```

`draft` 始终指原始成员，`current` 和行内 `confirm` 指向最后一份计划。逐项点「查看配置」或
「重新评估」，核对当前放置与有效期。重新评估使用本机观测，不自动刷新节点。`REPLANNED`
仅表示另有评估结果，提交仍需单独批准。过期计划可到「全部草稿与过期计划」核对。
「移出」保留历史，显示 `WITHDRAWN`。已有运行记录时才显示 `run` 和 `attempt`，
不纳入另建实验或重试。提交结果不明时按原尝试[核对预留](39-research-recovery.md#如何阅读)。

- 没收到保存回执，先按原摘要查询。`UNKNOWN_MATRIX` 时核对控制根和摘要，稍后再查。
  在查明结果前不要重发保存或改用新草稿。
- `MATRIX_DRAFT_REQUIRED` 时回到队列选一份仍可用的离线草稿。
- `REVIEW_REQUIRED` 时重读基线并重新预览。`INVALID_MATRIX` 时检查两个位置、原值和重复值。
- `MATRIX_HISTORY` 或 `PLAN_HISTORY` 表示证据不完整或不一致。保留原台账，
  不要补写或覆盖。用 dev25 核对全库，查看 `verification.issues`。

```powershell
& $Python -I -B -m labmoor --home $Research research verify --json
```

dev24 可逐项查看、重评和移出草稿，整批回查与完整性核对请用 dev25。
更换研究应用前先停机备份并核对版本。
