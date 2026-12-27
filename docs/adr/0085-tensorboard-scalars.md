# ADR 0085 · 从一个已关闭的 TensorBoard 事件文件导入标量

状态 proposed，dev26。关联 [0065](0065-local-measurements.md)、[0083](0083-file-preview.md)。

## 目标

既有研究工具能从已验证的报告导出 TensorBoard 文件。新增相反方向的本机操作员工作流。
只选一个已停止写入的文件，先识别标量，独立核对完整来源后再决定是否导入。目录合并、
运行中追尾、自动清理重启前的旧点、执行图、插件或模型、远程读取均不在此次范围。
不改变已有报告、控制根、Runner、数据库、Agent 权限或备份格式。

## 范围与证据

- 使用已有的 CRC32C 帧实现，按 [TFRecord](https://www.tensorflow.org/tutorials/load_data/tfrecord)
  校验长度、两处校验值和最后一个字节。仅未压缩、非空、至多 4 MiB，最多 16384 帧，
  单帧负载至多 1 MiB，32768 个 Summary.Value，128 个不同标量标签，标签限 256 个 UTF-8 字节。
  截断、校验失败、超出范围、数字溢出和重复单值字段均拒绝。逐帧解析，不解码图像或执行插件。
- 以 TensorBoard 的 [Event](https://github.com/tensorflow/tensorboard/blob/master/tensorboard/compat/proto/event.proto)、
  [Summary](https://github.com/tensorflow/tensorboard/blob/master/tensorboard/compat/proto/summary.proto)、
  [TensorProto](https://github.com/tensorflow/tensorboard/blob/master/tensorboard/compat/proto/tensor.proto)
  及 [PyTorch 写入实现](https://github.com/pytorch/pytorch/blob/v2.9.1/torch/utils/tensorboard/summary.py)
  为互操作依据。首帧须为 `brain.Event:2`。遇到重复头、`SessionLog` 或无法解释的事件
  拒绝整份文件。非标量图、元数据等仅按帧统计。支持 `simple_value` float32 和
  零维 `DT_FLOAT`、`DT_DOUBLE` 的单值字段或 tensor_content，限制插件为标量或无声明。
  不把非标量、混合存储或其他张量类型降格为一个数。约定的小端原始张量内容不猜字节序。
  使用原始 step（省略按协议为 0），最大为 2 的 53 次方减 1，不用时间冒充步号。
- `controller tensorboard-convert --file FILE --catalog` 只列标签目录，不创建文件。
  按受支持的标量标签首次出现次序从 1 编号。仅回显严格识别的内置名称，其他标签
  仅返回编号、原字节 SHA-256 和统计。对照原文件时按精确 UTF-8 标签核对。
  不输出原始路径、源主机、插件内容或未筛选文本。目录不代表数值已适合导入。
- 去掉 `--catalog` 得到预览。默认识别 train、val、test 与 loss、accuracy、acc、
  f1、uar、lr、epoch、samples、elapsed_s 的有限组合，以及明确拆分的 LabMoor 步号轴。
  步号轴上的 `split_validation` 和 `split_valid` 对应验证集，`split_eval` 需显式指定。
  `--map N:val:loss` 可重复，完全替代默认映射，不同来源不能争用同一拆分的同一指标。
  同一步的互补记录合并，重复相同值保留全部出处，不同值拒绝。每个片段内按拆分
  独立检查步号。`--restart-at N` 显式从第 N 个 TFRecord 帧开始新片段，首帧头算 1。
  新片段必须从有实际映射结果的帧开始。`--omit-zero-lr` 仅排除精确零学习率并计数。
  保留现有数值、曲线、行数、总量和单调性规则。无有效记录则拒绝。
- `--out DIR --accept SHA` 在全新目录写出 `measurements.jsonl` 和 `provenance.json`。
  `--verify DIR --accept SHA` 只读重算。摘要绑定原件大小和摘要、映射、重启点、
  忽略统计与两份结果。索引限 8 MiB。可由输出行和指标追溯帧号、文件中的字节范围、
  完整帧摘要、帧内 Value 序号、标签摘要和精度。没有重构原文件或访问原训练目录。
- 操作员能力 `tensorboard-scalars-1`。工作台复用 `metrics-preview-1` 内存通道，
  新 kind 为 `event-catalog` 或 `tensorboard`。前者禁止映射、重启点和忽略选项。
  旧服务不显示新入口。发送前提醒整个二进制原件可能含有图、路径等额外信息。
  本机服务仅在显式选择后接收。两种预检都不登记，关闭和失效行为遵照 0083。
  如不希望原件离开本地目录可完全离线转换，再只导入标准 JSONL。

## 代码约定与限制

`tensorboard_wire.read(data)` 按顺序产生 `Frame(number,offset,length,sha256,step,values,ignored,summary)`。
`values` 为 `Scalar(index,tag,value,encoding)` 序列，`index` 是原 Value 的 1 基序号，
`tag` 为原 UTF-8 字节，`encoding` 限 `simple32`、`tensor32`、`tensor64`。
`ignored` 为该帧不支持的 Value 数。头和非 Summary 的 values 为空，summary 为 false。
`tensorboard_events.catalog(data)` 返回 `format=tensorboard-catalog-1,source,tags,ignored,digest`。
`source` 含 `size sha256 records tags`。`tags` 依次为 `tag sha256 name count first last`，
其中 name 仅限内置名称或 null，first 和 last 为帧号。`ignored` 含 `events values`。
`tensorboard_events.convert(data, starts, *, mappings=None, omit_zero_lr=False)` 返回
`(preview, files)`。`preview` 含 `format=tensorboard-scalars-1,source,mapping,restart_at,
groups,ignored,merged,duplicates,output,provenance,digest`，`mapping` 为 `tags omit_zero_lr`，
其中每个映射为 `tag sha256 split metric`。`ignored` 另有 `unmapped zero_lr`。
其余复用现有转换器和相同的独立确认。错误前缀 `TENSORBOARD_`，数值错误沿用 `SERIES_`。
不增加运行依赖。受限解析器并不兼容全部 protobuf 变体。测试环境才引入独立、固定摘要
的官方 PyTorch 和 TensorBoard wheel，不随产品发布。仅在合成文件上验证。
