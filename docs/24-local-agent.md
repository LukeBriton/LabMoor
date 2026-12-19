# 可选的 Agent 接口与模型可见范围

**隐私边界**　只在同意客户端处理所选信息时使用。本机 MCP 客户端有可能把工具
输出交给远程模型。启用前请检查客户端、模型、账户和项目权限。LabMoor 不会替你
配置客户端、登录、发送消息或启动模型请求。不要把工作台配对文件、日志、私有
配置或凭据当成摘要。本地账户可以直接访问它有权读取的文件，工具白名单只约束
这一个接口。

选择一种接口。需要逐项核对固定内容时选静态摘要。希望持续读取选定对象在控制端的
新记录时选[限时共享](#5-按对象限时共享)。二者独立授权，不能互用。未授权时关闭。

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
创建临时只读线程、列出 MCP 工具，直接调用两项工具，并检查撤销后拒绝读取。
测试不调用模型、不使用真实研究台账、不对登录状态或其他客户端版本作保证。

```powershell
& $DevPython -I -B tools/check-codex.py --codex $CodexExecutable --python $Py
```

协议覆盖 [stdio](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio)
的限定子集，支持 `2026-07-28` 的逐次请求元数据，以及 `2025-11-25`、`2025-06-18`、
`2025-03-26` 初始化流程。只解析标准输入中的有界 UTF-8 JSON 行。未实现 HTTP、
资源、订阅、提示、远程调用、任意文件访问或长任务。


## 5. 按对象限时共享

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

所有工具只查本机记录，返回 `as_of`（读取时间）、`expires`、`source` 和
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
