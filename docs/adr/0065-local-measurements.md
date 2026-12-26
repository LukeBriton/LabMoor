# ADR-0065 · 可恢复的本机指标文件与逐行来源

状态为 proposed，适用 dev11、controller/1、schema 8005。新增仅操作员使用的
数值资料区，独立于合成项目、训练任务和 SSH 研究台账。为何需要此入口？
已经得到指标文件的研究者需要离线核对原值、缺项和重启边界，核对时应能追到
原始字节。不得把手工提供的日志归因到任何 Run、Attempt、审批或检查点。

## 受支持的文件

仅接受明确选定且允许本机处理的单份 UTF-8 数值文件。无 BOM，行尾为 LF 或 CRLF，
最后一行可无换行。每个物理行含行尾最多 1024 B，不允许空行。最多 8192 条数据行，
文件上限 1 MiB。只允许 csv 或 jsonl，固定字段表，不执行代码、表达式或路径。
CSV 首行为唯一列名，不使用引号或跨行字段。JSONL 每行一个平面对象，拒绝重复键。
不导入其他列。未记录的量用缺列、CSV 空格位（相邻分隔符）或 JSON null 表示。
拒绝非有限、溢出、超限和不可表示的数字。原始字节保留位数和行序。

- 必填 step（0 至 9007199254740991 的整数）和 split（train、val、test）。
  segment 为 0–63 的可选整数，默认 0，显式区分重新计数的片段。
  segment 不回退，同一 segment/split 的 step 严格递增。缺失的 step 不插值。
- 每行至少一个有效数值。支持 epoch、samples（同 step 整数范围）、loss
  （非负原值，单位由来源定义）、lr（正数）、elapsed_s（非负秒）和 accuracy、
  f1、uar（0 到 1 的比例）。epoch、samples、elapsed_s 在同片段同拆分内不回退。
  数字采用 JSON 的十进制或科学计数语法，最多 64 个 ASCII 字节。整数字段只接受
  无符号、无多余前导零的普通整数，拒绝 -0、指数和小数。其他值按二进制
  64 位解释，允许非负字段的浮点负零并归一为零，拒绝非零下溢成零。
  比例上限按原始十进制判定，略大于 1 即使舍入成 1 也拒绝。
  曲线切换字段时分别报告缺项。不会自动判断模型、单位或宏微平均。
- `series_codec.parse(data: bytes, fmt: str) -> list[Record]` 产生按文件顺序的
  `{index,line,offset,length,sha256,segment,split,step,values}`。index 从 1 起，
  line 从 1 起含 CSV 标题行，offset 从 0 起，length 和 sha256 含原行尾。
  values 仅含实际有效的上述八个可选数值。无数据抛 SERIES_EMPTY，其他拒绝码为
  SERIES_FORMAT、SERIES_LINE、SERIES_FIELDS、SERIES_NUMBER、SERIES_ORDER、
  SERIES_LIMIT。不得回显原始内容或路径。
- `series_codec.summarize(points) -> Record` 返回
  `{rows,groups:[{segment,split,rows,first_step,last_step,metrics:{key:{n,missing,min,max}}}]}`。
  只列实际出现的字段。按 segment、split 排序。每一拆分单独比较，至多 32 组。
- `series_codec.curve(points, segment, split, metric) -> Record` 返回
  `{segment,split,metric,n,missing,min,max,method,samples:[{index,line,step,value}]}`。
  缺字段或组报 SERIES_NO_DATA。n 不超过 200 时 method 为 all，全部返回。
  超出时使用 minmax，保留首末记录和中间按顺序分成的 99 个等数量级桶的最小及
  最大值，按位置稳定去重排序。统计针对全部有效记录，绘图采样只供浏览。

## 本机私有接口

沿用签名 IPC 和配对页面。文件字节以规范标准 Base64 携带，只走本机。服务不接收
文件路径。受托通道和 MCP 无权调用，项目事件不含指标导入。操作员提交的标签
按现有项目名规则核对。命名与恢复时避免放入隐私。所有写请求必须提供 request，
重放规则不变。写请求均返回 `{series: Item}`。以下字段不含 request。

- Item 为 `{id,label,format,size,sha256,received,revision,state,created,updated,rows,receipt}`。
  id 为 32 位随机十六进制，sha256 为文件字节的 64 位摘要，size、received 单位 B。
  format 为 csv 或 jsonl，revision 从 0 开始，每次改变加 1。rows 为已接受的数据行数。
  receipt 仅 READY 时为 64 位核验摘要，其余为 null。
- `series-create {label,format,size,sha256}` 占用全量名额。每根最多 128 项，
  8 MiB 原始字节含未完成预留，同一摘要只允许一份未取消的记录。
  新建为 RECEIVING。只在用户已核对标签、格式、字节数、摘要及保留范围后创建。
- `series-append {series,revision,offset,data}` 按接收游标提交。每次最多 49152 B，
  非末段至少 48129 B 且须以 LF 结尾。客户端取不超过上限的最后一个完整行边界。
  服务核对游标、版本、语法、行顺序、最后的完整文件摘要。拒绝的段不写入。
  接受末段后进入 QUEUED。客户端超时后先读回游标，不跳过或盲目补交。
- `series-pause`、`series-resume`、`series-cancel` 各需 `{series,revision}`。
  只改变未完成传输。暂停为 PAUSED，恢复为 RECEIVING，取消为 CANCELLED，
  释放尚未收到的容量，保留已接收证据。revision 达到 100 后拒绝新增手动暂停，
  仍可恢复、传完或取消。暂停或关页不主动读取本地文件，继续时
  须重选并比对完整文件。暂停不替换或续期其他授权。旧变更报 SERIES_CONFLICT。
- 合成任务和本机核验分开，最多一个资料核验者。全局 PAUSED 不启动新核验，
  DRAINING 不再接收新项或新数据，已齐的 QUEUED 先核验后排空。断线不会撤销
  既有意图。检查在事务外从固定副本重新算出数值摘要，仅一次发布 READY。
  服务异常后可安全再执行该纯本地核验。损坏不得报告为成功。
- `series-list {before?,limit?}` 与其他列表一致，按 rowid 递减，默认 20、上限 50。
  返回 `{items:Item[],next,budget:{count,max_count,used,reserved,limit,available,max_size,chunk,max_rows}}`。
  used 为已接收，reserved 为尚需接收，available 为剩余应用额度，不代表磁盘余额。
  `series-info {series}` 返回 `{series:Item,summary}`，未就绪时 summary 为 null。
- 只有 READY 可读取以下结果。 `series-data {series,after?,limit?}` 按 index
  升序返回 `{items:Point[],next}`，after 默认 0，limit 默认 20、上限 100。
  `series-curve {series,segment,split,metric}` 返回 `{curve}`。
  `series-source {series,offset}` 按原始字节 offset 从 0 起返回至多 49152 B，
  `{offset,data,next,sha256}`，sha256 为本段摘要，data 仍为 Base64。
  所有 next 最后一页为 null。客户端导出还需核对总字节数及文件摘要。
- 典型拒绝码包括 UNKNOWN_SERIES、SERIES_NOT_READY、SERIES_CHANGED、
  SERIES_EXISTS、SERIES_CONFLICT、SERIES_LIMIT、SERIES_DIGEST 和 DRAINING。
  仅 CLI 和工作台处理文件选择。CLI 提供 series-import 的本机只读预检，以
  --accept 完整摘要显式同意创建或继续，series-export 只写不存在的新文件。
  其他命令见操作指南。禁止把路径、内容、标识或授权放入诊断与共享输出。

## 兼容性

仅 8005 直接运行。8001–8005 仅停机后离线备份、在全新暂停根预演和恢复。
8005 增加资料与历史决定，备份包含所有已接收私有原始字节。新根保留 READY
及已取消证据，不自行读取文件，未完成传输改为 PAUSED。已齐待核验的输入
只在新根显式恢复调度后才可核验。8005 备份清单的 counts 另列 series、series_bytes、series_reserved、series_queued、
series_ready 和 series_paused，分别为项数、已收与预留字节、待核验、就绪和暂停数。
凭据和请求键不迁移，旧审批与队项隔离不变。
回退用原应用和未改动的原根。旧应用直接启动 8005 或新应用直接启动旧根均拒绝。
旧式 research、远端 Runner、读取许可和依赖不变。
