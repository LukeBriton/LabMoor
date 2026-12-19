# 可选的只读 Agent 摘要

**隐私边界**　只在同意客户端处理所选信息时使用。本机 MCP 客户端有可能把工具
输出交给远程模型。启用前请检查客户端、模型、账户和项目权限。LabMoor 不会替你
配置客户端、登录、发送消息或启动模型请求。不要把工作台配对文件、日志、私有
配置或凭据当成摘要。本地账户可以直接访问它有权读取的文件，工具白名单只约束
这一个接口。

## 1. 选取和核对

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
需要实际核对时回到原工作台。MCP 没有写操作和远端权限。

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
