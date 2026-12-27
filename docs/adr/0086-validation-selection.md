# ADR-0086 · 先按验证集选步，再按相同种子或折号描述测试结果

状态 proposed，dev27。关联 [0076](0076-measurement-cohorts.md)、[0068](0068-measurement-comparison.md)。
固定一步的比较仍使用 `series-cohort`。当不同训练、不同种子的最佳验证步并不相同时，
先按共同声明的一组检查点选择每份训练的步号，再读取对应的测试记录。不推荐按测试结果选模型。
本功能读取已导入的日志，不执行训练、恢复检查点或证明某文件确实对应声明的权重。

## 操作员与输入

本机合成控制器 8011 的新能力 `local-selection-1`。沿用 operator、controller/1、同源已配对
工作台与 CLI，新增只读操作 `series-select {design:Design, reviewed?:sha256}`。
旧服务没有此能力。没有新增持久化、授权、Agent 工具、外部依赖或远程入口。
在 `controller --home ROOT series-select` 后使用 `--design FILE [--reviewed SHA]` 或
`--verify FILE`，沿用第 76 号提案的输入大小、私有路径处理与重新核对规则。

```text
Metric = "accuracy"|"uar"|"f1"|"loss"
Design = {axis:"seed"|"fold",select:Metric,measure:Metric,steps:int[],
          groups:[{label:str,members:[{id:series_id,segment:int,unit:int}]}]}
Preview = {format:"local-selection-1",design:Design,units:int[],sources:Source[],digest:sha256}
Source = {id,label,format,sha256,receipt,segment,rows:int,n:int,first_step:int|null,last_step:int|null}
Reading = {step:int,status:"OK"|"NO_STEP"|"NO_VALUE",value:number|null,
           line:int|null,offset:int|null,length:int|null,sha256:sha256|null}
Cell = {group:int,unit:int,id:series_id|null,checks:Reading[],chosen:int|null,tied:int,
        test:Reading|null,status:"NO_MEMBER"|"INCOMPLETE_VAL"|"NO_TEST_STEP"|"NO_TEST_VALUE"|"OK"}
Group = {group:int,available:int,n:int,mean:number|null,stdev:number|null,
         delta_mean:number|null,delta_stdev:number|null,wins:int,ties:int,losses:int,rank:null}
Result = {selection_direction:"maximize"|"minimize",direction:"maximize"|"minimize",
          verdict:"INSUFFICIENT"|"DESCRIPTIVE",common:int[],excluded:int[],cells:Cell[],
          groups:Group[],evidence:sha256}
```

- 方案只允许表内字段。`steps` 为 2–8 个严格升序的不同整数，0 到 2^53−1。
  `select` 仅用于 val，`measure` 仅用于 test，可以是不同指标。分组与成员约束同
  0076，2–6 组，合计至多 24 个不同资料 ID 且原件摘要唯一，至多 12 个编号。
  首组为基线。拒绝布尔数、重复编号、重复文件、未知字段和任意路径。
- 第一次调用返回 `{preview:Preview}`。按 0076 的顺序和摘要规则绑定方案、编号并集、
  每份资料的 SHA-256、回执和片段。Source 的 rows、n 和首尾步仅描述该片段的
  val 拆分及选步指标，指完整 val 曲线。预览不显示数值、选中的步或测试情况。
  用户须自行复核种子或折号、划分、预算、日志单位与同一步的权重含义，再明确确认。
- 带 `reviewed` 重新核对来源并比较预览摘要。失配报 `SELECTION_REVIEW_REQUIRED`。
  成功返回 `{preview:Preview,result:Result}`。两次都由同一分析锁保护，在一次短事务中
  捕获已就绪文件，释放库锁后逐件复算完整原字节、行号、字节范围、收据和概要。
  沿用 SERIES_CHANGED、SERIES_NOT_READY、UNKNOWN_SERIES 等错误。无跨请求缓存。
  不传回未选步的测试值、同一行的无关字段或原始文件。整个结果编码上限 120 KiB。
  证据摘要同 0076。CLI `--verify` 先核对完整性，再从指定控制根独立计算，逐字段
  比较规范对象，不能直接信任自洽的摘要。拒绝伪造或更改的证据 `SELECTION_CHANGED`。
  支持工作台下载的原始 JSON 字节和带 `ok:true` 的 CLI 成功信封。
  成功返回 `{verified:true,digest,evidence,sources:int,common:int}`。

## 选步与缺失

- 按组原顺序、编号升序构造矩形表。无声明成员为 NO_MEMBER，检查列表为空。
  有声明时在该文件、该片段查每个声明步的**精确 val 行**。checks 顺序与 steps
  一致。缺行 NO_STEP，行信息及值为 null。缺指标 NO_VALUE，有行来源，值为 null。
  OK 保留值与来源，行摘要为原始点的 sha256。偏移为字节偏移，行号从 1 开始。
- 所有声明步都须有验证值。缺任何一个即 INCOMPLETE_VAL，不拿短曲线参选。
  NO_MEMBER 或 INCOMPLETE_VAL 时 chosen 和 test 为 null，tied 为 0。
  验证 loss 取最低值，其他三项取最高值，按已核对的存储数值比较。同值取最早的步，
  tied 记录并列最佳步总数，唯一时为 1。chosen 为所选步号，包括 0。禁用插值、
  取最近一步、跨片段拼接或按 test 缺失情况改选。未声明的其他步不参与。
- 在所选步只看同片段同文件的 test 拆分。缺行、缺指标分别为 NO_TEST_STEP、
  NO_TEST_VALUE，均保留 chosen 和 test 的 Reading。仅 OK 计入本组 available。
  对所有组均 OK 的编号等权计算统计。共同编号少于 2 报 INSUFFICIENT，
  否则仅 DESCRIPTIVE，所有 rank 为 null。均值、样本标准差、相对基线的同编号差值
  均值、样本标准差和胜平负按 0076，使用 measure 的方向。数值超范围报 COHORT_RANGE。
  不推断显著性、独立性或同分布。不承诺研究者未提前查看测试集。
- 界面提供方案和完整证据下载。用户可重新载入原方案，先核对缺失项与来源，
  不恢复旧确认。输入修改、页面或控制根变化后清除旧预览和结果。使用者私存结果，
  重现需原文件、原控制根或经核对的恢复根。旧应用没有此只读操作，不改变已接收资料。
