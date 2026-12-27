# ADR-0089 · 把复核过的原研究报告转换为本机数值序列

状态 proposed，dev30。关联 [0087](0087-research-report-library.md)。研究 v1 与 CPU 根
彼此独立。原操作者可从原报告的一项实验提取已核验的历史行，另存 JSONL 和行索引。
将 JSONL 在独立 CPU 根另行预检、审批、导入后，可比较种子组、验证选步和查询原行。
不打开另一根、不迁移账本、不新增远端或 MCP 权限，不依靠文件名恢复身份。

## 操作

能力 `research.report_series = research-report-series-1`，仅限原本机操作者。
工作台每次先复核原根与 SHA，经 `reporting.restore` 核对 JSON、CSV、原账本和历史来源。
只用该次返回的完整字节，复用第 48 章的行解析。不取当前测量或未显示的推断值。

```text
report-series {report:SHA, experiment:1..4}
 -> {format,report,experiment,rows,limited,warnings,axes:[str],
     fields:[{field,metric,splits:[str],n:int}]}
report-series-preview {report:SHA,experiment,axis,columns:[{field,split}],allow_limited:bool}
 -> {format,report,experiment,axis,columns:[{field,split,metric}],limited,warnings,
     source_rows:int,used_rows:int,skipped_rows:int,summary:{rows,groups},
     output:{file,bytes,sha256},index:{file,bytes,sha256},digest:SHA}
report-series-read {same preview arguments...,digest:SHA,part:"output"|"index",offset:int}
 -> {format,digest,part,offset,bytes,sha256,data,next:int|null}
```

- format 固定 `research-report-series-1`。摘要为小写 64 位十六进制。只接收精确字段。
  catalog 的 rows 仅历史行，n 仅该列有数值的行数。axes 只列实际出现的轴。空历史、
  未识别的列可产生空目录列表，不能转换空数据。errors 使用原报告错误及下述固定码。
- columns 为 1–8 个不同字段。预览返回原顺序及对应指标。summary 来自
  `series_codec.summarize(series_codec.parse(output,"jsonl"))`。digest 对不含自身的
  预览作 `private.digest`。输出 `measurements.jsonl`，索引 `provenance.json`。
  read 每次重新核验和转换，先比对预览摘要。bytes 和 sha256 指该**整份**文件，
  data 为 48 KiB 原文（末块可更短）的标准 base64，offset 为从零开始的块首字节，
  next 为下一块偏移。空块、越界或不对齐拒绝。单次响应最多 120 KiB。
- CLI `labmoor --home ROOT research report-series --report SHA --experiment INDEX`
  只返回目录。另传 `--axis step --column loss=train --column val_loss=val`
  （可加 `--allow-limited`）得到预览。只有另传 `--expect SHA` 及 `--output NEW_DIR`
  时才在研究根之外新建私有导出目录。`--check DIR` 配合 `--expect SHA` 复算和
  逐字节核对。工作台分别请求下载，在本机核验完整字节和摘要后保存。无隐式导入。

## 映射规则

- axis 从 step、epoch、iteration 中显式选择，作为输出 step。在入选测量行中必须是
  非负精确整数，不大于 2^53−1。上限沿用原报告和序列验证中较严的一方。没有可用值的行
  计入 skipped_rows，不入序列。summary 行、其它实验、样本下标不能替代缺失值。
  未标轴、重复步或逆序拒绝。每个 split 内独立严格递增，不排序、不插值、不猜测重启。
- 下列通用字段 split 由操作员明确指定 train、val、test 或 recorded。recorded 要求每个
  对应行的 split 或 part 有明确信息，train→train、validation/valid→val、test→test。
  eval 和无标记的行不足以作 recorded 判断。显式指定目标时如行内有 split、part 也必须
  一致，eval 只在明确指定 val 或 test 时可用。两列明确且互相冲突的行一律拒绝。
  通用映射 loss→loss、accuracy/acc→accuracy、f1→f1、uar→uar、lr/learning_rate→lr、
  elapsed_seconds→elapsed_s、samples→samples。不能将百分制静默缩放为比例。
- 固定字段 train_loss/train_accuracy 仅 train，val_loss/validation_loss/val_accuracy/
  validation_accuracy 仅 val，test_loss/test_accuracy 仅 test。使用列名声明的分区，
  可用于同一历史行同时记录多分区的宽表。不同字段不可映射到同一 split 和 metric，
  recorded 占用所有分区。同一输入行合并到各 split 的单条输出，顺序 train、val、test。
  只要被选中列有值，就要能解释它，不会悄悄跳过异常值。每列须至少有一个值。
- limited=true 要求显式 allow_limited=true，传播上游警告和不完整标志。保留用于判别
  实验的 Run、Attempt、快照、环境、Runner、原报告、CSV、指标来源摘要和映射到索引，
  每条输出记录保留输入历史行号、CSV 物理行号和偏移、长度与 SHA，输出行号与 SHA。
  索引只含复算必需的固定结构，不含路径、原日志、命令、凭据或未选指标值。
  JSONL 最多 1 MiB，索引最多 2 MiB。进入 CPU 根的只有数值文件和单独指定的标签，
  来源索引与原件需自行私存。原根中无法复核的报告不能重新验证这些文件。
- 无效形状 INVALID_REQUEST，映射不可用 REPORT_SERIES_MAPPING，缺少分区或冲突
  REPORT_SERIES_SPLIT，非法横轴 REPORT_SERIES_AXIS，拒绝截断 REPORT_SERIES_LIMITED，
  摘要或文件变化 REPORT_SERIES_CHANGED，空数据 REPORT_NO_DATA，超限 REPORT_LIMIT。
  数值、步序或大小沿用 SERIES_*。索引和报告需单独保密。旧应用可读原报告和符合
  旧格式的 JSONL，不提供本转换或核验入口。
