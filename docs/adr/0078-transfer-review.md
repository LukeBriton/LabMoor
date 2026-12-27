# ADR-0078 · 取回队列的独立进度与本机恢复核对

状态 proposed，dev22。原 research v1 操作员在断网时核对原始分段副本、用于分析的
文本副本和生成端声明。沿用 3.1 至 3.4、object-1、原始取回窗口和既有账本。
不写入记录，不开启连接，不增加共享角色或 MCP 权限，不读取体外数据集。
建议与自检均不能作为执行许可。只使用既有登记、原 Run、Attempt 和精确对象键。

## 两种进度

`sync-list`、`research files` 和操作员的文件详情沿用原字段。`verified`、`offset`、
`pending` 表示至少一条途径已有的记录，保留旧统计。新增可为空的 `analysis`。
仅日志或普通产物有值。`{offset:int,remaining:int|null,verified:bool,next_bytes:int|null,warning:code|null}`。
从原分析游标单独计算，不能以原始副本补齐。remaining 只对已封存且无冲突的长度给出，
next_bytes 为一次读取的有效载荷上限，取剩余量和 wire.CHUNK 的小值，未知为 null。
已核验的空文件与尚需一次空读取必须按 verified 区分。`analysis` 筛选列出已有完整
原始分段副本但分析副本尚未核验的对象，包括身份待复核、上次停止或缺失。留在原待办
中的意图不自动扩展到另一类连接。此筛选与原先统计可以重叠。记录异常时不得推测为就绪。
当上次报告 `OUTPUT_CHANGED` 或 `GENERATION_CHANGED` 而同一 Run 的失败无法细分对象时，
尚未核实的分析副本用 warning 保留该 Run 的提示。说明风险，不将同组每件都视为已发生变更。
有明确封存冲突的文件不可直接补齐，来源无异常的其他文件仍可另行明确核查。
不把该对象新增字段传入旧 MCP 响应。通过原审批入口另行补齐。

## 下一批

`sync-list` 及 `research files --filter next` 在同一只读事务和项目范围内排序。
候选为已保存但未核验的待办及已部分取回的记录，含有原始副本且已经开始补齐的文本。
不自动发起第一次分析读取。按本机可完成、已封存的日志和小指标、其他小产物、大对象
的顺序，优先原传输途径，不用两个游标拼接。排除有冲突、身份不明、失效和不能执行的项。
只给同一 Run、Attempt 的一批建议。`collect` 最多三件，`download` 或 `finalize` 一件。
列表先计算再截取，不受现有分页影响。说明所需连接与单窗口有效载荷上限，
不含协议开销、握手和可能追加的后续窗口。没有适用记录时说明条件。原始名称仍按原有
脱敏规则处理。显式移出本机待办的记录不再参与推荐。单次补齐每件至多 16 × 512 KiB，
分段取回每件最多 16 × 32 MiB，均受可用字节与原三分钟窗口限制。
`counts.next` 为当前范围实际推荐数 0 至 3。仅 `next` 页含
`recommendation:null|{action,network:bool,bytes:int,run,attempt}`，
items 即同批建议的已有条目，单页完整展示。每项操作仍需重新检查，禁止批量自动确认、
自动换站点或跨 Run 混用。

## 检查点与原始副本

新增 `research object-health --run UUID --key SHA` 以及原研究 GUI 的 `object-health`
操作，参数 `{run,key}`，响应体为同一份只读报告，CLI 外包 `health`。仅针对明确选择的
一个 checkpoint 或 artifact，不在列表后台自动扫描。重放原身份、授权和每段证据，
核对本机发布副本和可用的原 metrics 声明，从未反序列化训练对象。单次最多读取原有
16 GiB 对象的分段及最终副本，串行按块处理。最新账本变化、路径异常或无法核实均失败关闭。

```text
{format:"object-health-1",run,attempt,key,kind,bytes,offset,ranges,remaining,
 transfer:"INDEXED"|"PARTIAL"|"RECEIVED"|"SEALED"|"VERIFIED"|"DAMAGED",
 claim:"NOT_APPLICABLE"|"ABSENT"|"PENDING"|"MATCH"|"MISMATCH"|"INVALID",
 next:"REVIEW_DOWNLOAD"|"REVIEW_FINALIZE"|"REVIEW_METRICS"|"REVIEW_IDENTITY"|"CHECK"|"NONE",
 error:code|null,range_error:int|null,required_bytes:int|null,shortfall_bytes:int|null,
 sha256:sha256|null,source_error:code|null}
```

`range_error` 从 1 开始，`source_error` 提示上次下载错误，不推断当前主机状况。
`required_bytes` 与 `shortfall_bytes` 仅在尚需空间时提供，与既有 `object_files.available`
口径一致。成功取回且声明冲突必须同时可见，后补声明不得篡改既有核验历史。
没有声明不能说已与生成端匹配。出现内容变化、证据缺失、冲突、磁盘不足不得建议直接继续。
本机检查不核销、不提交、不发布、不续训、不批准。返回中不含文件路径、连接端点、凭据、
标签和日志。大对象检查须由操作员主动选择，界面明确说明耗时和本机读取成本。
