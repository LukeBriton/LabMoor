# ADR-0076 · 按共同种子或折号复核多组训练结果

状态 proposed，dev20 候选。沿用 [0068](0068-measurement-comparison.md) 的本机指标与来源，
结果用于描述已做过的多次训练。本提案不要求新的台账、授权、外部依赖或远端能力。

## 操作员合同

controller/1、local-cpu，8009。操作员在「指标文件」选择已核验的文件，可以是
模型训练或评估日志转换而来。工具不识别哪次训练属于哪个模型、折、种子或测试集，
这些分配必须由用户核对。服务能力名和返回格式均为 `local-cohort-1`。
`series-cohort` 操作的参数形状为 `{design:Design, reviewed?:sha256}`。
CLI 读本地 JSON `controller --home ROOT series-cohort --design FILE [--reviewed SHA]`，
只传解析后的结构，不传路径。预览和分析都只读。无 Agent 访问途径。

```text
Design = {axis:"seed"|"fold",split:"val"|"test",metric:"accuracy"|"uar"|"f1"|"loss",
          step:int,groups:[{label:str,members:[{id:series_id,segment:int,unit:int}]}]}
Preview = {format:"local-cohort-1",design:Design,units:int[],sources:Source[],digest:sha256}
Source = {id,label,format,sha256,receipt,segment,rows:int,n:int,first_step:int|null,last_step:int|null}
Cell = {group:int,unit:int,id:series_id|null,status:"OK"|"NO_MEMBER"|"NO_SPLIT"|"NO_STEP"|"NO_VALUE",
        line:int|null,offset:int|null,length:int|null,value:float|null}
Group = {group:int,available:int,n:int,mean:float|null,stdev:float|null,
         delta_mean:float|null,delta_stdev:float|null,wins:int,ties:int,losses:int,rank:int|null}
Result = {direction:"maximize"|"minimize",verdict:"INSUFFICIENT"|"DESCRIPTIVE"|"RANKED",
          common:int[],excluded:int[],cells:Cell[],groups:Group[],evidence:sha256}
```

- `step` 为 0 到 2^53−1 的整数；`unit` 0 到 999999，`segment` 0 到 63。
  2 至 6 组，首组基线，每组至少 1 份资料，合计不超过 24 份，编号并集至多 12 个。
  所有组共用一个拆分、指标和步号。组名用 `identity.label`，casefold 后唯一。
  同组编号唯一，所有成员 id 全局唯一，禁止把同一文件重启片段当作独立重复。
  所有对象闭集，拒绝多余字段、布尔数字、额外路径、无穷和非法值。
- 首次调用仅返回 `{preview:Preview}`。`design` 保持传入顺序。`units` 为升序并集，
  sources 按组和成员原始顺序。`rows`、`n`、首末步取指定片段和拆分的完整记录。
  n 计有该指标的点，缺拆分时两计数均为 0，首末步为 null。预览不披露结果值。
  摘要为不含自身的 `digest(preview)`，绑定输入分配、声明和核对过的来源。
- 提交 `reviewed` 后从原控制器重新核实。摘要不符报 `COHORT_REVIEW_REQUIRED`，
  参数不合法报 `INVALID_REQUEST`，沿用 SERIES_NOT_READY、SERIES_CHANGED 等来源错误。
  返回 `{preview:Preview,result:Result}`，完整响应编码在 120 KiB 内。`evidence` 为
  `digest({preview:preview,result:不含 evidence 的结果})`。不含时间戳以便同输入复核。
  界面可以下载该对象和单独的 Design 方案 JSON。命令行输出另有标准信封。
- 不新增表、记录或写入动作。只在单次 `analysis_lock` 中捕获同一短事务的
  `series_store.snapshot`，释放库锁后逐文件完整复算原摘要、原始行及 receipt。
  逐件解析、保留所选行与元数据，避免一次持有所有已解析文件。每次请求独立核验。
  旧客户端不推断新增能力，未授予旧签名客户或 MCP。输入最多为已有 8 MiB 资料预算。

## 统计口径

行列按组原顺序（`group` 从 0 开始）再按编号升序。每格一份资料，缺文件、对应
拆分与片段、精确步号、指定指标分别标明。已找到行时带其原行号、字节偏移及长度，
只有 OK 有数值。仅所有组都为 OK 的编号进入 `common`，其余进入 `excluded`。
无插值、不以最后一次测量代替指定步、不把缺项当成零。每个编号等权，
不按样本量加权。`available` 是本组 OK 总数，`n` 是共同编号数。
共同编号少于 2 一律 INSUFFICIENT，统计值和名次为 null，胜平负为 0。
否则报告均值、样本标准差，候选再给出同编号候选减基线的均值、样本标准差，
按指标方向与基线比较每个编号的胜平负。基线差值为 null，胜平负为 0。
loss 越低越好，另外三项越高越好。验证集 RANKED，按全精度均值排序并列同名次、
下一名跳过并列数。测试集只做 DESCRIPTIVE，rank 为 null，不推荐参数。
浮点溢出或非零结果下溢不能按正常零报告，拒绝本次分析 `COHORT_RANGE`。
不推断显著性、独立性、同分布、数据划分、训练预算或未查看测试集。
使用者对指标定义、预处理、检查点选择、折对应关系和种子独立性负责。

## 保存与再次复核

方案文件上限 32 KiB，UTF-8 JSON。GUI 可在本机重新载入本工作台下载的原格式方案，
先显示已匹配和缺失项。载入不会请求控制器、自动同意或开始比较。只在用户再次核对
来源时将符合闭集的分配提交到当前服务。文件名、路径、文件字节和额外字段不会发给服务。
修改分组、切换根或换页使此前预览和比较失效。

CLI 还提供互斥形式 `series-cohort --verify FILE`，只读核对完整证据。输入上限
128 KiB，可带标准成功信封 `ok:true`。本机检查预览和结果摘要，在绑定的原根或已
核对的恢复根重放同一分配，逐字段比对完整规范 JSON。只把合法设计和预览摘要传给
服务。返回 `{verified:true, digest, evidence, sources:int, common:int}`。
不信任文件中声明的排名、点值或摘要，损坏、额外字段、受理资料改变或缺失须拒绝。
提供一致性核对，不证明作者身份、独立来源或科学结论，不增加服务操作或 MCP 工具。
