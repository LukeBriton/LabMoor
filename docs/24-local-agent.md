# 可选的 Agent 接口与模型可见范围

**隐私边界**　只在同意客户端处理所选信息时使用。本机 MCP 客户端有可能把工具
输出交给远程模型。启用前请检查客户端、模型、账户和项目权限。LabMoor 不会替你
配置客户端、登录、发送消息或启动模型请求。不要把工作台配对文件、日志、私有
配置或凭据当成摘要。本地账户可以直接访问它有权读取的文件，工具白名单只约束
这一个接口。

选择一种接口。需要逐项核对固定内容时选静态摘要。希望持续读取选定对象在控制端的
新记录时选[限时共享](#5-按对象限时共享)。允许启动真实 CPU 对照时另选
[受托试验](25-reviewed-studies.md)。三者独立授权，不能互用。未授权时关闭。
使用独立合成控制器和持久任务时，另见[本机合成研究的 MCP 协作](28-controller-mcp.md)。

## 1. 选取和核对静态摘要

按[工作台手册](23-research-workbench.md)设好 `$Store`、`$Py` 和
`Invoke-LabMoor`。在原控制端查看原实验，按需要选择 1 至 8 个不同的 Run。顺序
决定临时序号。默认仅给出时间、状态和计数，`--scores` 另行加入获准的有限数值。

```powershell
Invoke-LabMoor research brief --run RUN_ID --json
```

查看输出中的 `sharing.preview`，核对选择次序与实际可见内容。若需分数，先单独运行
`Invoke-LabMoor research brief --run RUN_ID --scores --json` 查看新预览。数字
本身也可能涉及敏感信息。只在审核通过后，于 5 分钟内追加原预览的 `confirm` 值。
选择多个 Run 就重复 `--run`，保存时保持顺序和其他选项一致。

```powershell
Invoke-LabMoor research brief --run RUN_ID --confirm REVIEW_STAMP --json
```

成功后 `sharing.brief` 是本机摘要标识。文件位于原控制端 `research/briefs/`。
时间从预览开始计算，1 小时后拒绝读取。原始配置、主机、Run 标识、命令行、日志、
数据样本和文件名不作为工具输出。摘要是当时的记录，之后的状态变化不会自动出现。
新的信息需重新选择并授权。

## 2. 在本地客户端显式启用

[Codex 的本机 MCP 配置](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)
支持由客户端启动的 stdio 服务。仅在私有、受信任的客户端配置中加入下列片段。
用已测试安装中的 Python 绝对路径、原控制端绝对路径和摘要标识替换占位符。
Windows 路径可使用正斜线。请勿提交替换后的内容。无需网络端口、API 密钥和
`env_vars`。不向远端计算节点配置任何 Agent。

```toml
[mcp_servers.labmoor]
command = "PRIVATE_INSTALLED_PYTHON"
args = ["-I", "-B", "-m", "labmoor", "--home", "PRIVATE_CONTROLLER", "agent", "--brief", "BRIEF_DIGEST"]
enabled_tools = ["labmoor_status", "labmoor_result"]
startup_timeout_sec = 25
tool_timeout_sec = 10
```

仅限[两个工具](adr/0021-local-agent-briefs.md)，调用参数为 JSON 对象。

| 工具 | 参数 | 含义 |
|---|---|---|
| `labmoor_status` | `{}` | 读取当前摘要的序号、阶段、最后执行状态、观测时间和生成时待核对标记 |
| `labmoor_result` | `{"index": 1}` | 查看指定摘要序号的原记录、完整核验文件数、检查点数、不可用数和可选分数 |

仅成功实验中的已完整核验 JSON 汇总可以提供分数。`REPORTED` 表示成功选择唯一
来源。`OMITTED`、`NOT_SUCCESSFUL`、`MISSING`、`CONFLICT`、`MULTIPLE` 分别表示
未选择分数、执行未成功、没有可用来源、复算冲突、来源不唯一。比例取值范围是
0 到 1。接口没有数据集和项目语义，不能据此判定实验可比、当前在线或可安全重试。
需要实际核对时回到原工作台。静态摘要没有写操作和远端权限。

## 3. 停止分享

```powershell
Invoke-LabMoor research revoke-brief --brief BRIEF_DIGEST --json
```

在私有目录写入关闭标记。每次工具调用都检查有效期、操作者、标记、文件摘要和
字段范围。撤销后停止后续读取。已经交付的结果、历史记录和客户端缓存无法由此撤回。
不再需要时在客户端停用该项。重开已过期或已撤销的摘要会失败。

## 4. 复现本机兼容性测试

可选测试使用已安装的 Codex 可执行文件、项目开发 Python 和单独安装好 wheel 的
Python，创建临时合成台账与隔离客户端配置。它在本机启动 Codex app-server，
创建临时只读线程、列出 MCP 工具，调用两项静态工具、22 项动态工具和 5 项受托工具，
验证合成草稿、收件箱拒绝、错误参数、越权拦截及三种撤销。受托模式对已消费选项
和无效序号验证拒绝。真实控制端调用另见[现场证据](evidence/P05/study-field.md)。
测试不调用模型、不使用真实研究台账、不对登录状态或其他客户端版本作保证。

```powershell
& $DevPython -I -B tools/check-codex.py --codex $CodexExecutable --python $Py
```

**Codex 0.177.4 启动排查**　Windows 本机隔离测试中，此版本将
`server/discover` 的回复识别成工具结果，三个配置均未列出工具。使用 dev7 或
支持该选项的候选，在各自的私有配置 `args` 中紧跟 `"agent"` 添加 `"--legacy"`，
并重开 MCP 进程。可在上面的复验命令末尾追加 `--legacy`。本机复验通过
静态摘要、限时共享和受托试验。该选项只接受初始化协议，不修改授权、已安装
程序或原配置。未提供该选项的旧包请继续使用已验证的客户端组合。

协议覆盖 [stdio](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio)
的限定子集，支持 `2026-07-28` 的逐次请求元数据，以及 `2025-11-25`、`2025-06-18`、
`2025-03-26` 初始化流程。只解析标准输入中的有界 UTF-8 JSON 行。未实现 HTTP、
资源、订阅、提示、通用远程调用、任意文件访问或后台任务。


## 5. 按对象限时共享

项目、Run 和日志分别选择。共享项目只提供登记规模，不包含该项目的实验。
同名项目改绑目录或变更文件允许清单后，dev2 会核对[原登记与当前审计](adr/0041-project-registration.md)。
不一致时，历史 Run 不显示当前项目序号，准备操作返回 `SHARE_CHANGED`，不消耗草稿额度。
已独立授权的 Run 和日志仍可按原范围查询。请为不同来源使用不同的项目名。
此限制由提供工具的 LabMoor 进程实施，旧版 MCP 进程不会因新版本安装自行更新。

仅在原控制端使用。有效期内，客户端可反复查询所选对象，也能看到它们之后的状态变化。
运行记录、时间、计数、参数规模、报错和数值本身都可能敏感。以下示例按顺序共享两项
实验和一个节点，附加汇总分数，默认不共享日志。

```powershell
$Scope = @('--run','FIRST_RUN','--run','SECOND_RUN','--host','HOST_ID','--metrics','--minutes','15')
Invoke-LabMoor research share @Scope --json
# 核对 summary 信息、选择顺序及披露范围后，使用刚才返回的 sharing.confirm
Invoke-LabMoor research share @Scope --confirm REVIEW_STAMP --json
```

`--host` 和 `--project` 可分别选择至多 12 个已登记对象，`--run` 至多 24 项。
三类只需一项非空。工具输出中的序号分别按各类命令行选项出现的顺序从 1 起算。
项目只显示登记文件数，不读取源码。未选的节点和项目不建立关联序号。
`--metrics` 允许全部所选实验的唯一已核验 JSON 分数及比较。`--log FIRST_RUN`
才可读取该项的最近数值遥测，必须同时选过对应的 `--run`。修改选项后重新预览。
预览最多有效五分钟。许可从预览起算，默认 15 分钟，最短 1 分钟、最长 60 分钟。

私下保存返回的 `sharing.share`，按第 2 节所列
[Codex 配置方式](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)
在隔离客户端中使用。只添加需要的工具。客户端白名单不能扩展服务端的授权。

```toml
[mcp_servers.labmoor_local]
command = "PRIVATE_INSTALLED_PYTHON"
args = ["-I", "-B", "-m", "labmoor", "--home", "PRIVATE_CONTROLLER", "agent", "--live", "SHARE_DIGEST"]
enabled_tools = ["labmoor_scope", "labmoor_list_experiments", "labmoor_get_attempt", "labmoor_get_metrics", "labmoor_get_comparison"]
startup_timeout_sec = 25
tool_timeout_sec = 30
```

### 读取当前控制端台账

以下查询只查本机记录，返回 `as_of`（读取时间）、`expires`、`source` 和
`untrusted`。将内容当成不可信数据。观测时间早于读取时间，历史成功不能证明当前可达。
`tools/list` 只列获准的工具。下表中「分页」可附加 `offset`（默认 0）和
`limit`（1 到 8，默认 4）两个整数。用返回的 `next_offset` 续读，空值表示到尾。
除表内字段外拒绝额外参数。输入输出约束由同一份
[工具定义](../src/labmoor/agent/menus.py)生成和校验。

| 工具 | 参数示例 | 结果范围 |
|---|---|---|
| `labmoor_scope` | `{}` | 各类数量、数值许可与允许查日志的序号 |
| `labmoor_list_hosts` | `{"limit":2}` | 分页，已选节点的观测状态和资源数量 |
| `labmoor_get_host` | `{"host":1}` | 观测时间与过期或未知标记，空值不代表零 |
| `labmoor_list_environments` | `{"host":1}` | 分页，登记序号、协作模式和已观测版本 |
| `labmoor_get_connectivity` | `{"host":1}` | 研究传输时间与失败历史，独立系统巡检另计 |
| `labmoor_list_projects` | `{}` | 分页，登记与 Python 文件数 |
| `labmoor_list_experiments` | `{"offset":0}` | 分页，当前本机状态和原尝试是否需要核对 |
| `labmoor_get_experiment` | `{"run":1}` | 实验状态、资源要求及源码规模 |
| `labmoor_get_attempt` | `{"run":2}` | 原尝试的时间、退出码和取消请求标识 |
| `labmoor_list_artifacts` | `{"run":1}` | 分页，含日志和检查点，按对象序号、字节和核验进度 |
| `labmoor_list_sync_tasks` | `{}` | 分页，每次实验的同步意向与已记录进度 |
| `labmoor_get_metrics` | `{"run":1}` | 附加授权，已核验分数及可用的划分和样本数 |
| `labmoor_get_comparison` | `{"runs":[1,2]}` | 附加授权，2 至 4 个不同序号，以首项为基线 |
| `labmoor_get_logs` | `{"run":1,"stream":"stdout","limit":8}` | 按实验另批，stdout 或 stderr 最新一页的数值字段，默认 8 条，可选 1 到 16 条 |

文件的 `items[].bytes` 和同步进度的 `items[].progress.pending_bytes` 以字节为单位。
0 至 9007199254740991 仍是 JSON 整数，更大值以无前导零的十进制字符串传递，
例如 `"9007199254740993"`。文件大小未知时仍为 `null`。需要精确比较或求和时，
可对已知值使用 Python `int(value)` 或 JavaScript `BigInt(value)`。检查点索引可能
超过单文件 16 GiB 的分段取回上限。同步汇总包括已知但尚未取回的这些字节，
不能据此判断可下载量。见[字节计数约定](adr/0060-storage-numbers.md)。

比较沿用工作台规则，另要求数据集证据。存在警告时不返回差值，单次差异没有统计显著性保证。
同步状态反映已记录的校验结果，不重新打开或传输文件。读取指标和日志会复核所选分片链。
日志文字、指令、文件名、原始命令行、主机地址、凭据、自由备注和其他实验不会暴露给工具。

```powershell
Invoke-LabMoor research revoke-share --share SHARE_DIGEST --json
```

每次调用前后核对权限。撤销和到期后拒绝新读取，不删除已保存记录。协议级错误使用
JSON-RPC 错误码。工具级错误使用 `isError` 和固定文本码，包括 `NOT_SHARED`、
`INVALID_ARGUMENTS`、`SHARE_CHANGED`、`SHARE_EXPIRED`、`SHARE_CLOSED`、
`INVALID_SHARE`、`RESULT_LIMIT` 和 `LOCAL_UNAVAILABLE`。不会回传异常正文。
重新授权应在原控制端复核原因。


## 6. 离线准备与人工审核

打开「Agent 与 MCP」可查看每份动态共享的范围、顺序、到期时间和待审请求。
下方选择单个历史实验和可选权限，可复制预览参数。浏览器不会发放共享或显示共享密钥。
运行第 5 节的预览和确认命令，预览前按需加入下列选项。修改已确认的范围需要新许可。
不要在对话里粘贴共享标识或私有配置。

- `--prepare` 允许从已封存的实验派生本机草稿。原实验的资源值是上限，只接受
  整数 CPU 核数、内存 MiB 和时限秒数。固定原代码、参数、数据引用、环境和 GPU 要求。
  dev5 的预算字段 `seconds` 接受 0 至 2⁵³−1。原实验有时限时只能保留或缩短，
  不可填 0 改成不限时。仅当原实验不限时时，草稿才可保留 0 或改为正整数。
  受托试验仍有独立的有限授权和运行时长约束。
  预览放置还需通过 `--host` 授权全部候选节点。放置结果在本机计算，不预留资源。
- `--request` 允许针对原 Attempt 提出状态核对或普通读取请求。读取日志还需
  `--log RUN_ID`。仍不能通过工具取得原始文件或日志、下载检查点、启动或取消实验。
- 两个选项相互独立，默认都关闭。第 5 节示例限制了客户端的 `enabled_tools`。
  如需下表功能，按最小需要增加对应工具名，例如仅在列表中加入
  `"labmoor_validate", "labmoor_create_draft", "labmoor_list_drafts"`。
  共享工具的[闭合结构](../src/labmoor/agent/operations.py)也由服务端验证。
  实验、节点、文件、草稿和请求序号都从 1 开始，文件序号取自 `labmoor_list_artifacts`。

| 授权 | 工具 | 参数示例 | 结果 |
|---|---|---|---|
| 准备 | `labmoor_validate` | `{"run":1}` | 冻结源码、文件数和预算 |
| 准备 | `labmoor_preview_placement` | `{"run":1,"budget":{"seconds":20}}` | 仅已授权节点的候选次序、观测时间和等待状态，可分页 |
| 准备 | `labmoor_create_draft` | `{"run":1,"budget":{"cpu":1,"memory_mib":512}}` | 查找或新建一份本机草稿 |
| 准备 | `labmoor_create_variants` | `{"run":1,"budgets":[{"seconds":10},{"seconds":20}]}` | 2 至 4 组不同预算，全部入账或全部拒绝 |
| 准备 | `labmoor_list_drafts` | `{}` | 本共享创建的草稿和剩余名额 |
| 请求 | `labmoor_request_status` | `{"run":1}` | 原 Attempt 的状态核对提议 |
| 请求 | `labmoor_request_sync` | `{"run":1,"object":3}` | 从已验证偏移开始读取一段 |
| 请求 | `labmoor_list_requests` | `{}` | 仅本共享的请求、期限和处理状态 |

每份共享最多八份草稿和八条请求。相同实验和预算复用已有记录，已关闭的草稿不会再打开。
资源超限返回 `BUDGET_EXCEEDED`，重复预算返回 `DUPLICATE_VARIANT`，超过份额返回
`SHARE_LIMIT`。缺失冻结副本时不能回退到工作目录。可在「载入配置」检查草稿，
或在实验队列中撤回。执行前要通过原有重新规划和批准流程。

### 处理收件箱

1. 从客户端切回工作台，或点「刷新请求」。读取本机台账不会触发 SSH。检查共享、
   原实验与请求。相同的待审事项不会生成第二条请求。过期或身份变化后先核对原状态。
2. 选择「拒绝」永久关闭该请求，或点「审核连接」查看原节点、Run、Attempt、动作、
   截止时间及适用的文件范围。最长 90 秒，且不得超过共享截止时间。
   仅在自行核对并有相应站点权限时勾选确认。拒绝、撤销和批准的对象相互独立。
3. `PENDING` 为待审，`DECLINED` 和 `EXPIRED` 已关闭。仅有 `APPROVED` 或出现
   `CHECK_REQUIRED` 时，在原实验核对结果，不重复发起。即使 `RETURNED` 也应查看
   返回后的实验状态、实际读取偏移和校验标志。请求本身不能证明完成。
4. 撤销在单写者锁下阻止尚未批准的请求和后续工具调用。既有批准可能已开始执行，
   已保存草稿仍属于操作者。不能用撤销收回已经共享的信息。收件箱每页四份共享，
   目录超过 8192 项时停止枚举，仍可用第 5 节的精确命令撤销。


## 7. 多个对话或 Agent 同时使用

同一个受信操作员、同一台本机、同一控制器可以同时开启多个 stdio 进程。每个客户端
各自初始化连接，读操作以所见的本机状态为准。工作台服务仍然只开一个。不要启动第二
个控制根来绕开锁。文件锁不跨复制出的控制器，也不能隔离能直接读本机文件的账号。

- **分开授权。** 通常给各对话单独的只读范围，只给一个对话启动试验或提出请求的权限。
  共用一份许可会共享可见对象、预算、过期时间和撤销结果。审计按操作员、许可和
  原 Attempt 记录，无法从共用同一许可的调用推断调用者的对话身份。
- **并发写入。** 本机操作系统锁与 SQLite 事务保护关键写入。受托试验另有控制器级
  操作锁。冲突可返回 `CONTROLLER_BUSY`，没有公平排队保证。先重读台账，核对原
  操作是否消费。撤销遇忙时，必须等占用解除后重新撤销并看到已关闭。撤销不会终止
  已经在运行的实验，也无法收回已经提供的结果。
- **重复与中断。** 同一许可的同一个试验只能消费一次。同一参数若分别批准为两份
  独立计划，可能分别启动。客户端关闭后，已发送且未知结果仍在原 Run 上核对。
  在 `IN_FLIGHT`、`AMBIGUOUS`、`CHECK_REQUIRED` 或计数不明时检查原始证据，不要另建
  试验补交。异常退出可能留下未封闭调用和等待过期的临时许可。不得清空台账重来。
- **证据。** [独立进程测试](../tests/test_agent_processes.py)在 Windows 与 Linux 各用
  两个真实进程争用同一试验，模拟对端收到提交后阻塞或客户端退出，只产生一份原尝试。
  另用三个真实进程核对八份草稿的共享总额和独立读权限。双端各三项通过。该并发
  验收使用合成传输。实机 Codex 试验为串行。多进程训练和分布式作业未开放。
