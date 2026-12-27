# 受托 CPU 对照实验与目录关联

## 适用范围

本机 Codex 只在操作员批准的精确参数集合里决定顺序、取舍与何时结束。可以在监督
原任务后决定是否再跑一项、比较主指标并画图。共享模式仍适合讨论设计、读历史、
准备草稿和发起请求。两种权限互不包含。实验在既有节点的原部署执行，凭据留在本机。

研究项目先审查入口、所有源文件、参数、依赖、输入、网络行为和输出。实验是协作执行，
即使不声明数据引用，任意项目代码仍可能访问账号能读的文件或网络。仅批准已逐行核验
的程序。不要把能执行任意本机命令、读私有控制器的工具或同账号的其他客户端视为
与操作员隔离。只把专用 MCP 暴露给受托客户端。以下步骤由操作员在可信本机完成。

## 审阅精确选项

按[工作台手册](23-research-workbench.md)完成示例登记。先通过节点页确认审批并刷新，
确保原部署、系统观测及目录核对有效。以下示例另存为本机私有文件。替换项目和节点
别名。数组从 0 编号，轴 3 是 `--steps` 后面的数值。其余内容包括种子不变。

```toml
project = "myfit"
group = "steps"
hosts = ["compute1"]
entry = "linear_fit.py"
files = ["linear_fit.py"]
argv = ["--seed", "17", "--steps", "6"]
outputs = ["metrics.json"]
cpu = 1
memory_mib = 512
seconds = 60
log_bytes = 524288
artifact_bytes = 524288
```

```powershell
$python = Join-Path $HOME '.labmoor-app/REVISION/Scripts/python.exe'
$ctl = Join-Path $HOME '.labmoor-research'
$plan = @('--home',$ctl,'research','study','--file','.\steps.local.toml',
          '--axis','3','--value','6','--value','30','--metric','validation_loss',
          '--minutes','15','--json')
& $python -I -B -m labmoor @plan
```

核对 `study` 下的源码清单、别名、合同摘要、每项预算、候选数、披露字段、文件、时限
及连接上限。批准后在预览有效期内运行下行。确认会允许**真实提交**和指标披露。
任何不确定处都应先停下。切勿把确认串或私有文件放到聊天、仓库或远端。

```powershell
& $python -I -B -m labmoor @plan --confirm 'REVIEW_FROM_PRIVATE_PREVIEW'
```

默认支持单机、1 至 4 个正数、`--steps`、`--epochs`、`--width`、`--lr`、
`--learning-rate` 或 `--batch-size` 单轴，不自动改源码。不支持 GPU、外部
引用、附加库搜索路径或检查点。默认系统 Python，可指定已登记解释器。每项不超过
默认 4 核、8192 MiB、600 秒，须满足原预算。dev34 可在[本机上限](54-resource-directories.md#调整资源上限)调整试验额度。有效期 5 至 30 分钟，且须留出操作时间。
`launch_before` 通常更早，观测过期、更新或身份变化都须重新评估。审批不可续期。

## 私有 Codex 配置

只在专用、受信任的本机客户端配置中填写以下示例，使用绝对路径。最后一项换成
确认结果的 `study.study`。Windows 若客户端使用临时用户目录，需要仅在这个
受托服务的环境里补原用户目录和系统 ProgramData，以便解析已登记的信任文件。
不复制 SSH 密钥，不禁用验证。不要改主全局配置。

```toml
[mcp_servers.labmoor_study]
command = 'C:\Private\App\Scripts\python.exe'
args = ["-I","-B","-m","labmoor","--home","C:/Private/Controller","agent","--study","PRIVATE_STUDY_DIGEST"]
startup_timeout_sec = 25
tool_timeout_sec = 200
[mcp_servers.labmoor_study.env]
USERPROFILE = 'C:\Private\Operator'
ProgramData = 'C:\ProgramData'
```

模型可以看到参数名及数值、试验序号、状态、时间、剩余次数、所选指标、曲线、样本数
及图表摘要。先确认服务提供方与披露范围。实际验收只使用隔离的本机客户端协议，
不发起在线模型请求。配置细节和其他模式参见[本机 Agent](24-local-agent.md)。

可给受托客户端的任务描述如下。

> 先调用 labmoor_get_study，说明假设、对照、主指标、停止条件，挑选最有信息量的
> 选项。用 labmoor_run_trial 启动一项，用 labmoor_supervise_trial 核对原任务并
> 取回终态文件。只传 trial 序号。未决期间不追加，错误时查本机状态，不重复提交。
> 遇到 MANUAL、失败、不可达、过期、身份变化或指标冲突时停止。成功后用
> labmoor_analyze_study 比较末值、最佳步和差值，再决定是否需要另一个已批准选项。
> 最后调用 labmoor_plot_study，报告已完成数量、局限和图表摘要。

每项最多启动一次、核对四轮和取回一轮。每文件每轮最多 512 KiB，较大文件须在
工作台继续核验。图表可在本机控制目录 `research/study-reports/<chart>.html` 打开。
原指标在运行详情。每条曲线最多返回 64 点，最佳值取自抽样前可见记录。只对识别出
同一内置示例、相同种子和样本条件的序列比较末值。单个种子不能说明统计显著性。
实验列表保留全部 Run，过期或撤销后仍可按原身份人工核对。

```powershell
& $python -I -B -m labmoor --home $ctl research revoke-study --study 'PRIVATE_STUDY_DIGEST' --json
```

撤销后客户端也应停止并移除私有配置。已发出的动作可能完成，正在执行的任务不会
因撤销或关机被取消。只通过原 Run 核对执行，不要因网络中断换机器再交。


## 其他方式启动的进程

可以在目标 Linux 本机用下列命令核对已知 PID 与指定目录。需获得进程和目录的授权。
共享账号先征得实际任务负责人的同意。无需安装依赖或后台服务。仅在现场已批准
提供此模块的机器上使用，工作台不会自动部署或枚举进程。示例中的 PID 与路径须替换。

```sh
python3 -I -B -m labmoor.research.process_context --authorized --pid 12345 --root /approved/project
```

也可以由现场操作员直接运行已审阅的 `process_context.py` 副本。使用普通账号和
Python 3.11 以上版本。返回 `ROOT` 表示指定目录本身，`DESCENDANT` 带相对深度，
`OUTSIDE` 表示当前目录不在范围内。只显示关系和观测时间。权限不足、不同 UID、
已删除目录、进程已退出、PID 身份在采集期间变化均可能得到 `UNAVAILABLE`。非 Linux
返回 `UNSUPPORTED`。不读取命令行、环境变量或文件内容，不发送信号。Linux
[当前工作目录](https://man7.org/linux/man-pages/man5/proc_pid_cwd.5.html)可能随时改变。
进程在接收 PID 前可能已经被替换。此检查不能证明归属、启动目录、完整配置或历史行为，
也不能追溯已退出且未留证据的任务。
