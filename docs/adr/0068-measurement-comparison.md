# ADR-0068 · 按原始步数核对两条指标曲线

状态 proposed，dev14。本机研究者已有两次训练的 CSV 或 JSONL，想知道相同步数的
差值、哪些点没法比较、某个异常来自哪一行。使用 [0065](0065-local-measurements.md)
的已核验原件。仅限本机操作员。无新依赖、持久表或权限。与 dev13 共用
controller/1、local-cpu、8006，须停机后切换。不会从旧根自动迁移或联网。
原件及其备份仍为私有。此结果不属于合成训练报告，不允许任何 MCP 授权读取。

## 选择与复核

- 同一请求选定 baseline 和 candidate 两个资料 ID、baseline_segment 与
  candidate_segment 两个 0–63 片段号，以及唯一的 split、metric。仅限 READY。
  允许同一原件的不同片段，不允许复用同一个片段。禁止跨拆分、换算单位、
  插值、自动平移步号或合并重置前后记录。两边都要至少有一项该指标。
- `series-compare` 接受上述六项，返回 `{preview}`。预览包含
  `{format,baseline,candidate,split,metric,direction,digest}`。format 固定
  local-alignment-1，direction 为 candidate_minus_baseline。两侧各含
  `{id,label,format,sha256,receipt,segment,rows,n,first_step,last_step}`。
  rows 是本片段与拆分的记录数，n 是其中该指标有值的行数。digest 为
  去掉 digest 后预览的规范 JSON SHA-256。预览和读取均不发布文件。
- 人工确认指标定义、单位、拆分及步号含义可比后，在 `series-compare` 的相同参数上
  加 `reviewed`，值为预览摘要。可选 after（上页最后一个 step，0 也有效），
  limit（1–100，默认 20）。after 只接受并集中已有的步号，末步之后返回空页。
  可改用互斥的 from_step（0 至 2^53−1），从大于或等于该步号的首行读取，
  用于跳转至极值及按步查找。若定位于两步之间则展示下一步，超过末步返回空页。返回 `{preview,comparison,items,next}`。
  next 是下次使用的 after 或 null。无 reviewed 时不允许分页。
  每次重新核对原件、来源事件、receipt 和解析摘要，输入或版本变化重新预览。

## 数值与取样

按 step 并集严格递增排列，按数值对齐。每行是
`{index,step,baseline,candidate,delta}`。index 从 1 开始。
两侧为 `{line,offset,length,value}` 或 null，null 表示这一步没有记录。
value 为 null 表示有记录但此项缺失。offset 是从零算起的字节位置，length 包含原行尾。
delta 仅在双侧有值时计算，按候选减基线。比例指标保留原比例，显示百分点须明确单位。
epoch、samples 的差为精确整数，其他字段为有限浮点。没有缺失填补、显著性或胜负结论。

- comparison 为 `{total,n,baseline_only,candidate_only,neither,low,high,last,sampling,samples,evidence}`。
  total 为并集行数，n 是可计算差值的行数。后面三项按仅基线有值、仅候选有值、
  两侧都没值分类，四项合计等于 total。low、high 是差值最小和最大处的点，同值取
  首次。last 为最后一个匹配点。无可比值时三者为 null，仍给出完整并集和计数。
- 摘要点和 samples 的点都是 `{index,step,baseline,candidate,delta}`，其中两侧
  直接为数值或 null。总计不超过 128 行时 sampling 为 all，包含所有点。
  超过时为 bucket_extrema，保留首尾，按并集行序等分 21 个非重叠区间，
  每区间保留基线、候选、差值各自非缺失的首次最小与最大点，去重按行序返回。
  图必须标记取样，不能跨缺值或未展示的行连线。完整表格和导出不取样。
- evidence 是 `{preview,comparison,rows}` 的规范 JSON SHA-256，comparison 去掉
  evidence，rows 是全量来源行。摘要与分页、时间、构建、导出位置无关。
  不把这些点视作独立种子。不同文件的样本集、时钟和计数规则须由人核对。

## 导出与兼容性

- `series-compare-export` 除六个选择值外，必须提供 reviewed 以及 evidence。
  复算一致才可在当前私有根下发布 `comparisons/<evidence>/comparison.json`
  和 `aligned.csv`。JSON 为上述证据原文，CSV 使用固定 ASCII 标题、全部数值和
  两侧原行位置，缺失为空，绝不将标签拼入 CSV。ASCII 行尾均为 CRLF，含末行。
  表头为 `index,step,baseline_line,baseline_offset,baseline_length,baseline,candidate_line,candidate_offset,candidate_length,candidate,delta`。
  返回 `{evidence,directory,json,csv}`，
  文件元数据各为 `{file,bytes,sha256}`。既有结果必须逐字节相同。抵触时不覆盖。
  上限 32 个目录、96 MiB。目录不随备份复制。可在恢复后用原件重新导出。
- CLI 为 `series-compare --baseline ID --baseline-segment N --candidate ID
  --candidate-segment N --split val --metric f1`。加 `--reviewed DIGEST` 后
  读取，支持 `--after STEP` 或 `--from-step STEP`，可配 `--limit N`。导出时另加 `--export EVIDENCE`，不能同时分页。
  采用既有操作员回环接口。不能接收任意输出路径。
- 已知错误为 INVALID_REQUEST、SERIES_NOT_READY、SERIES_NO_DATA、SERIES_CHANGED、
  COMPARISON_SAME_SOURCE、COMPARISON_REVIEW_REQUIRED、COMPARISON_CHANGED、
  COMPARISON_EXPORT_LIMIT 和 REPORT_FILE_CHANGED。任何旧委托、报告授权、用户提供的
  项目字段或路径都不能替代本次选择和同意。工作台使用 health 的可选 features 数组
  中 `local-alignment-1` 显示入口。仅操作员得到该字段，不向旧版强发新请求。
