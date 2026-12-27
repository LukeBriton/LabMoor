# ADR-0077 · 有预算的分轮学习率搜索

状态 proposed，dev21 候选。仅在明确初始化的本机合成根使用内置分类器。
目标是在一次明确核对和批准之后，根据已结束的验证集指标逐轮淘汰配置，
关闭客户端仍能运行。不能执行用户命令，不接受代码、数据路径和外部程序。
研究根、真实 GPU、SSH、旧 Runner 不参与。无新依赖。

## 审阅与预算

controller/1，local-cpu，schema 8010。能力名和格式 `local-race-1`。
操作员 `race-preview` 只读。参数 `{project,seeds,rates,epochs,metric,target}`。
种子 2 至 8 个，范围 0 至 999999。学习率为 2 至 4 个千分数，范围 1 至 1000。
输入升序、无重复，首轮组合数最多 16。`epochs` 是严格递增的两至三轮总轮数，
单值 1 至 200。配置数按 4→2→1、3→2→1 或 2→1 递减，不允许在仅剩一个配置
后再加一轮。各轮使用相同的种子和训练验证划分，从头独立训练。按所有轮次实际
消耗的运行数、训练轮数计算上限，包含重复计算，不假设已复用检查点。单次最多 28 项、
累计 5600 个训练轮次，每项仍受原进程与 120 秒上限约束。优先级固定 5，同一队列
共享原容量与 128 项待处理上限。根内最多四项尚未结束的搜索。
指标 `accuracy`、`f1`、`uar` 越高越好，`val_loss` 越低越好。`target` 为 null
或整数千分数，前三项 0 至 1000，损失 0 至 1000000。

```text
Input = {project,seeds,rates,epochs,metric,target}
Preview = {format,controller,source,runtime,input,direction,priority:5,seconds:300,
           stages:[{index,epochs,keep,trials,work}],max_trials,max_work,digest}
GET race-preview Input -> {preview:Preview}
POST race-start {request,reviewed,...Input} -> {race:Receipt}
POST race-close {request,race,revision} -> {race:Receipt}
GET race {race} -> {race:Detail}
GET races {project,before?,limit?} -> {items:Summary[],next:int|null}
Receipt = {id,project,digest,state,revision,plans:[id],expires}
Summary = Receipt + {metric,target,created,max_trials,max_work}
Detail = Summary + {preview,rounds:[Round],used_trials,used_work,remaining_trials,remaining_work}
Round = {index,plan,digest,epochs,rates,seeds,finished,total,completed_epochs,
         trials:[{id,seed,rate,state,epoch,value}],decision:Decision}
Decision = {outcome,direction,groups:[{rate,n,mean,stdev,rank}],selected:[rate]}
```

上述 GET/POST 表示查询/写入的语义，传输仍用原签名请求。索引从 1 开始，最后一轮
keep 为 0。预算 used 指已入队的最坏开销，未执行的已入队项仍计入。列表按创建逆序，
排他整数游标，默认 10 项，最多 25。草案摘要为不含自身的 `digest(preview)`。
`race-start` 在同一事务重算，要求与 reviewed 精确相符。创建一次性授权和首轮普通网格，
按原始 DRAFT、APPROVED、CONSUMED 流程生成任务。新授权明确覆盖所列有限条件分支。
后续事务按授权推导下一轮，不能把搜索当作通用授权或签发普通可复用批准。
计划级事件仍使用责任操作员，额外记录所属搜索、轮次和证据以区分策略自动推进。
写入按原操作者与 request 去重，旧请求返回原回执，内容冲突拒绝。

## 决策与失效

同轮所有任务通过原网格核对、成功并有完整运行证据后，才在同一训练轮次按同一
组种子计算均值和样本标准差。以读到的二进制浮点值之精确有理均值作比较，等权、
不在比较前四舍五入。并列同名次，下一名跳过。若最佳分组达到目标，终止为
`TARGET_MET`。最后一轮无论是否设定目标，完整但未触发目标则 `COMPLETE`。
若晋级截断处并列，终止为 `TIED`，不任意拆分或追加预算。否则 `PROMOTE`，
按原数值升序带入名额内的学习率。存在未结束任务时 `WAIT`，已有失败、取消、
阻塞或中断时 `INCOMPLETE`。两者都不分配名次或晋级。结果用于搜索示例，
不能据此推断统计显著性、测试集表现或适用于实际模型的学习率。

新建为 `ACTIVE`。授权有效期自签发 300 秒，不续期。期限约束新一轮入队，
不终止已入队的工作。仅 `RUNNING` 可自动晋级，`PAUSED`、`DRAINING` 和停机
不创建后续任务。队满保持等待。手动 `CLOSED` 仅禁止后续轮次，当前在途和队列
需逐项另行取消。按 revision 核对关闭，避免误操作新一轮。过期、程序或环境变化
不能越过边界。停止或重启保留原期限，原有中断不会自动重投。未终结的搜索恢复到
新根时标记 `RETIRED`，原批准不转移。另有 `EXPIRED`、`INPUT_CHANGED` 终止。
确认终态可以更新记录，不得产生超期派发。

## 存储、兼容与审计

仅在新根或停机备份到新目录时创建 8010 结构，旧应用明确拒绝新根。保留
8001 至 8009 的完整读取和离线恢复，旧部署与旧备份不改写。扩展表只追加
`races`、`race_rounds` 和结束决策，记录原摘要、输入、轮次计划、事件、截止和结果。
校验重算审批与晋级依据、次序和一对一映射。每次推进在既有写锁内完成，
上轮完整核对、预算核对、下一轮入队和归档同成同败。恢复先验证原证据，
再按既有规则处理授权、队列和新根。无自动恢复写入原目录。

合成根的备份统计和操作员诊断增加 `races`、`active_races`、`race_rounds`。
诊断同时提供 `race_limit`，即未结束搜索上限。恢复预演和实际恢复的 `retired_races` 都是
原备份中未结束的搜索数。对应未终结授权在新根失效，原根状态和期限不变。
8009 及更早的备份不增加新统计字段，恢复时需要退役的搜索数为 0。

初版仅操作员能预览、批准和关闭搜索。已有项目角色依照原范围读取本项目的普通
计划和任务，无自动推进权限。单计划和单报告角色绑定不扩展。专项测试须覆盖
重复请求、过期、并发、重启、原队列容量、终止、证据损坏、恢复和实际安装交互。

## 实现约定

`races.id` 为新 32 位十六进制搜索标识。`races.seq` 指向 `RACE_STARTED`，操作者
`operator`，state 为 ACTIVE，时间即 created。expires 为创建后 300 秒。
evidence 为 `digest([id,preview,expires])`。首轮事先完成校验并在同一事务内产生，
与所有后续轮次一样，依次追加 DRAFT、APPROVED、CONSUMED、每项 TASK QUEUED，
最后追加 `RACE_ROUND`。首轮的 RACE_ROUND 归 operator，后续归 worker，state 为
ACTIVE。`race_rounds.seq` 指向此事件，`prior` 首轮为预览摘要，其余为前一个完整
Round 的 digest。evidence 为 `digest([id,stage,plan,plan_digest,prior])`。
各轮普通计划归 operator，无依赖、模板或续算。新一轮在授权期限内提交。
输出 trials 以 seed 再 rate 升序，只有成功项含数值。已入队总数不可超过 28。

结束只追加一次 `RACE_ENDED`，state 与 `race_ends.reason` 一致，CLOSED、
RETIRED 归 operator，其余归 worker。evidence 为
`digest([id,last_round_seq,state,proof])`。对于 TARGET_MET、TIED、COMPLETE、
INCOMPLETE，proof 为最后一轮完整 Round 的 digest，要求所有任务已经终结。
其他结束原因的 proof 为 null，不冻结在途任务的状态。三种搜索事件均使用
对应 project、subject=id、task=null。revision 为最新一条轮次或结束事件的 seq。
回执中 plans 按轮次排列，digest 始终是 preview.digest。关闭时须提供此前
轮次的 revision。对起始 request 的重放只复原首轮的原始回执。

搜索列表按原 started 事件 seq 倒序，下一页用末条的 started seq 作 before。
读服务错误包括 UNKNOWN_RACE、RACE_DAMAGED。开始或关闭可返回
RACE_REVIEW_REQUIRED、RACE_CLOSED、RACE_LIMIT 以及原有队列和请求拒绝原因。
CLI 形状为 `race-preview --project ID --seeds 1 2 --rates 25 100 --epochs 2 5 --metric val_loss [--target 440]`，
`race-start` 追加 `--reviewed SHA --request ID`，`race --race ID`，
`races --project ID [--before N] [--limit N]`，`race-close --race ID --revision N --request ID`。
