# ADR-0082 · 离线整理 Lightning 风格宽表

状态 proposed，dev24。关联 [0072](0072-trainer-history.md)、[0076](0076-measurement-cohorts.md)。
本机操作员可把一份已停止变化的 `metrics.csv` 转为现有数字 JSONL 和来源索引。
[Lightning CSVLogger 的公开实现](https://github.com/Lightning-AI/pytorch-lightning/blob/master/src/lightning/fabric/loggers/csv_logs.py)
按次保存一行，新增字段时可以重写表头。步号可显式指定，空列或同一步有多行很常见。
字段名、汇总时点、分母和单位均由记录者决定。以下是 LabMoor 选择支持的子集。
不加载用户代码、模型或 Python 对象，不扫描项目，不改变旧解析器和库内原始记录。

## 输入和映射

只读本机普通文件。UTF-8 无 BOM，逗号分隔、标准双引号转义，支持 LF 或 CRLF，
一条记录占一物理行。严格解析，不支持空行、裸回车、越界引号、控制字符、列数不齐、
多行字段或重复列名。文件最多 4 MiB、16,384 条数据、128 列，每物理行最多 16 KiB。
首行为表头，必须有唯一 `step`，可有 `epoch`，均为非负安全整数，数据行的
`step` 必填。`epoch` 可空，只附在本行有选中数值的拆分上。不对空白或缺测插值。

默认只认 `train`、`val`、`test` 加下划线或斜线再加现有指标名
`loss`、`accuracy`、`f1`、`uar`、`lr`、`elapsed_s`、`samples`，以及 `acc` 表示
`accuracy`，独立 `lr` 表示 `train.lr`。其余列按未选择处理，不猜测
`*_step`、`*_epoch`、多数据加载器、命名空间或百分数的含义。
同一目标只能选一列。如果提供 `--map N:SPLIT:METRIC`，完全替换默认映射，
N 是从 1 开始的列号，可重复参数，不许重复来源或目标，不能映射 `step`、`epoch`。
不记录任意表头或未选中的单元格文本。选中数值遵循 `series_codec` 的十进制、
单位和范围，保留原数值字面量。`--omit-zero-lr` 只允许显式按精确零省略学习率并计数。

同一段同一拆分步号不可倒退。同一步可合并互补的列，同指标数值相同可合并，
必须按原十进制精确值判断，不同则拒绝整份输入。不同的非空 epoch 也拒绝。
输出按首次贡献行和 train、val、test 顺序，交错记录不跨拆分填值。重复 `--restart-at N`
可在明确的物理数据行开始新段，表头是第 1 行，边界严格递增、前段非空、边界行必须贡献值。
输出由原 `series_codec.parse(..., "jsonl")` 重新校验，包括 1 MiB、8192 行、32 分组、
段号 0 至 63、各拆分内计数和时间不可倒退。来源索引不超过 8 MiB。

## 接口和核对

`lightning_csv.convert(data: bytes, starts: list[int], *, mappings: list[str] | None = None,
omit_zero_lr: bool = False) -> tuple[Record, dict[str, bytes]]`。
仅本机 CLI `labmoor controller lightning-convert --file FILE`，重复参数见上文。
默认只预览。`--out DIR --accept SHA` 独占新建私有目录，按索引在先的顺序发布
`provenance.json` 和 `measurements.jsonl`。`--verify DIR --accept SHA` 针对同一原件和
设置完整复算并核对两个文件。三种模式沿用 Trainer 的本机路径、复核和失败规则。
值、路径和任意原列名不进命令输出。能力名 `lightning-csv-1`。
转换本身不占用导入配额，不分配任务，不授予 MCP 或研究工作台文件权限。

预览沿用 Trainer 的 `format,source,mapping,restart_at,ignored,groups,output,provenance,digest`。
`source` 含 `size,sha256,records,columns`。`mapping` 含 `step,epoch` 列号（缺失为 null）、
`columns:[{column,split,metric}]` 和 `omit_zero_lr`。`ignored` 含 `records,columns,cells,zero_lr`。
另有 `merged` 计额外贡献行次及 `duplicates` 计相同的重复指标值。
`groups` 仅含段、拆分、行数和各项有效计数。`output,provenance,digest` 同 Trainer。
索引把每个输出行 `line,sha256` 关联到 `fields` 中各指标对应的原物理行号数组，
另列各有关原行的字节位置、长度和摘要。原始整份输入的摘要覆盖未选列与全部空值。
索引、JSONL 和原件须分别保留。标准资料可独立导入、核对、比较和导出。
不改变 controller/1、8011、研究 v1 和 Runner。仅使用标准库，无新增运行依赖。
