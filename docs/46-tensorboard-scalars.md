# 从 TensorBoard 事件文件核对标量

在 dev26 的[本机 CPU 工作台](27-local-controller.md)或离线命令行中，选**一个已停止写入的本机事件文件**。
先看标签目录，再把选中的数值转成 JSONL。只想审阅时，到预览就可以停止。
写出文件和导入控制根各需单独确认。无需启动 TensorBoard、安装训练框架或连接研究服务器。

**浏览器每次预检都会在你同意后发送整个二进制原件给本机服务**，即使只查标签。
文件里可能还有路径、图像、计算图和未选中的数据。先确认有权处理全部内容。
若不希望原件送到本机服务，请用下方离线命令，之后只导入已核验的 JSONL。
研究工作台和 MCP 没有这项入口。

## 生成一份练习文件

已有获准使用的文件可以跳过本节。Windows 在安装完成的私有解压目录打开 PowerShell。
以下示例通过包内生成器写一个新文件，遇到同名文件会停止。示例明确约定 `eval` 表示验证集。

```powershell
$Python = (Resolve-Path -LiteralPath .\App\Scripts\python.exe).Path
$Source = Join-Path $PWD 'events.out.tfevents.demo'
$Example = @'
import sys
from labmoor.research import scalars
rows = [
    {"step": 0, "split": "train", "loss": 0.75},
    {"step": 1, "split": "eval", "accuracy": 0.625},
    {"step": 2, "split": "train", "loss": 0.375},
    {"step": 3, "split": "eval", "accuracy": 0.875}
]
_, data = scalars.file(rows, 1735689600.0)
with open(sys.argv[1], "xb") as stream:
    stream.write(data)
'@
$Example | & $Python -I -B -X utf8 - $Source
if ($LASTEXITCODE -ne 0) { throw 'Example failed' }
```

练习原件为 282 B，含文件头在内共 5 帧。SHA-256 应为
`e718b218203f22b3d85904903435816e609bd7da68e584884b74a990cd7d2521`。

## 在工作台选择标签

1. 打开「指标文件」→「预检与转换」，「文件类型」选「TensorBoard 标签目录」。
   选择原件，点「核对原件」。检查大小和摘要，确认可发送后勾选同意，点「发送并预检」。
2. 目录按标量标签首次出现的顺序从 1 编号。练习中第 1 项是 `step/split_train/loss`，
   第 2 项显示「名称已隐藏」。先按下表核实，无法确认含义时请留空。
3. 为第 1 项选择 `train`、`loss`，第 2 项选择 `val`、`accuracy`，点「采用已选映射」。
   表单切到「TensorBoard 标量转换」，「标签映射」应有两行 `1:train:loss` 和
   `2:val:accuracy`。也可直接选择该文件类型，每行填一个 `N:split:metric`。
   自选会替换**全部**默认映射。点「使用默认映射」或留空时，本例只得到两行训练损失，
   两个验证值均计入未映射数。
4. 再点「核对原件」，复核映射后同意「发送并预检」。两项都选时应有片段 0，
   训练与验证各 2 行。核对忽略计数，另存完整**预检摘要**和选项。
   只审阅时点「关闭预检」。需要复验时点「下载 JSONL」「下载来源索引」，
   将 `measurements.jsonl` 和 `provenance.json` 按原名放在同一全新私有目录。

| 练习标签 | 如何核实 |
|---|---|
| 1 | 内置名称可见。训练损失出现在第 2、4 帧 |
| 2 | 对照生成器，真实标签为 `step/split_eval/accuracy`，出现在第 3、5 帧。它的 UTF-8 原始字节 SHA-256 为 `41ff8d3935147fecb5746a427adc204bcc08392c50a3f7bf370e7f8cb18ec895` |

其他文件中 `eval` 也可能指测试集，须按原训练定义选择拆分。标签编号只在本文件内有效。
换文件后请重查目录。预检在服务内存中进行，不登记、不占接收额度，不进入备份。
请保持标签页在前台。预检限 180 秒，不能续传。关页或到期后要重做，已下载的文件仍在本机。
详见[预检与接收](44-file-preview.md#在工作台试转)。

## 离线预览和核验

无需启动后台。Windows 沿用前面的 PowerShell 环境，或把 `$Python` 和 `$Source` 分别设为
安装版解释器和已关闭的事件文件路径。Linux 或 WSL 用
`App/bin/python -I -B -m labmoor controller tensorboard-convert --file FILE` 加相同选项。
避开链接、共享目录、应用和控制根。输出父目录应仅本人可访问。

```powershell
function Invoke-LabMoorEventReview {
    $Reply = & $Python -I -B -m labmoor controller tensorboard-convert --file $Source @args --json
    if ($LASTEXITCODE -ne 0) { throw $Reply }
    $Reply | ConvertFrom-Json
}
$Catalog = Invoke-LabMoorEventReview --catalog
$Catalog.catalog | ConvertTo-Json -Depth 10
```

`--catalog` 只能单独查目录。去掉它可按默认映射预览。核对练习中的两个标签后，再明确指定映射。

```powershell
$Options = @('--map', '1:train:loss', '--map', '2:val:accuracy')
$Review = Invoke-LabMoorEventReview @Options
$Review.preview | ConvertTo-Json -Depth 10
```

核对 `source`、`mapping`、`restart_at`、`groups` 和 `ignored`。示例输出共 4 行、211 B，
预检摘要 `preview.digest` 应为
`4bf7492f5d260811d631dbc24e2b358449f0c706e867679aa5b314a575bb531f`。
要写出结果，请将已核对的摘要另存到结果目录以外，再指定尚不存在的新目录。

```powershell
$Digest = $Review.preview.digest
$Out = Join-Path $PWD 'converted-events'
$Saved = Invoke-LabMoorEventReview @Options --out $Out --accept $Digest
if (-not $Saved.written) { throw 'Write failed' }
```

要检查浏览器下载或之前的结果，请跳过写入，把 `$Out` 指向只含上述两份文件的目录，
`$Digest` 设为**当时保存的预检摘要**。沿用同一原件和全部选项，逐字节只读复算。

```powershell
$Check = Invoke-LabMoorEventReview @Options --verify $Out --accept $Digest
if (-not $Check.verified) { throw 'Verification failed' }
```

## 从曲线回查事件帧

确需保存时，在转换预检结果填「本机标签」，点「核对导入」，核对范围后勾选并点「开始接收」。
也可按[命令行预检与批准](32-local-measurements.md#命令行预检与批准)单独导入 `measurements.jsonl`。
导入批准用 **JSONL 文件摘要**，练习中为
`4d50955f7c2f6cc2f2c79534ec61e1f16edec03983032ba8a95176f6b4dc18fe`。
目录摘要和转换预检摘要都不能代用。JSONL 和本机标签会留在控制根及明文备份中，
取消仍保留已收到的部分。原件和来源索引请分开保管，续传时重选同一份 JSONL。

待「已就绪」，在片段 0 选 val 和准确率。第 1 步的 0.625 应来自 JSONL 第 2 行。

1. 在 `provenance.json` 的 `lines` 找 `line=2`，把 `sha256` 与[原行摘要](32-local-measurements.md#查看来源曲线与导出)核对。
2. `fields.accuracy` 指向第 3 帧的第 1 个值，标签编号 2，编码 `simple32`。
   用 `mapping.tags` 找到标签摘要。编号、帧号和值序号都从 1 开始。
3. 在 `source_frames` 找 `frame=3`。从原件的字节偏移 99（从零计）读 62 B，
   以完整帧计算 SHA-256，与该项核对。索引只列贡献过数值的帧，原件摘要覆盖整个文件。

## 处理重启和异常

- 默认可识别 `train/loss`、`val_acc`、`Loss/train`、`step/split_validation/accuracy` 等内置名称。
  `acc` 按 `accuracy` 处理。手工映射请用[标准指标和单位](32-local-measurements.md#准备文件)，比例按 0 到 1。
  每个标签只能选一次，同一拆分内的目标指标也只能选一次。
- 同一片段和拆分内，步号相同可合并互补值。相同值的重复记录保留所有出处，
  不同值报 `TENSORBOARD_CONFLICT`。遇到 `SERIES_ORDER`，先核实原训练是否重启。
  确实重启时在「重新计数位置」按升序填 TFRecord 帧号，多个用英文逗号分隔，
  CLI 重复 `--restart-at N`。文件头是第 1 帧，新片段的首帧必须贡献选中的数值。
  「省略恰为零的学习率」对应 `--omit-zero-lr`，只排除并计数精确零学习率。
- 仅支持未压缩、文件头为 `brain.Event:2` 的文件。可读取 `simple_value` 和部分零维
  `DT_FLOAT`、`DT_DOUBLE` 标量。重复文件头、`SessionLog`、不支持的事件或帧校验失败时停止。
  遇到 `TENSORBOARD_CRC` 请重新核对已经写完的完整原件，勿拼接文件或截掉末尾。
- 原件最多 4 MiB、16,384 帧，单帧负载最多 1 MiB，总计最多 32,768 个值、
  128 种标量标签，每个标签最多 256 个 UTF-8 字节。JSONL 限 1 MiB、8192 行、
  32 个片段与拆分组合。索引限 8 MiB。
- `TENSORBOARD_CHANGED` 表示预检摘要不匹配，请重查原件和选项。`TENSORBOARD_VERIFY`
  请核对目录中的文件名、数量及内容。写入中断时保留现场，复查后另选新目录。
