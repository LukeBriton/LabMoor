# P01-N · 首次提升模式实测 · 2026-12-16

**Gate B 未通过。** 在第二次覆盖网路由观察时返回 UNAPPROVED_ROUTE，未发起 SSH。实际启动一次，许可已消费，无重试。基线为 main 和 origin/main 的 `9817e6c6c8b809eafadd2cdc6d51054f680b4d8c`，起始干净。测试对象包含本次本地工作树。此前的 [P01 Core 验收](acceptance.md)独立有效。

## 实际环境和批准边界

- Windows 10 10.0.19045 AMD64，Python 3.13.7。当前控制端 TokenIsElevated=1、TokenElevationType=1。普通权限检查返回 ORDINARY_USER_REQUIRED。提升模式由维护者独立选择，未切换或复制令牌。对照沙箱读取的令牌为 0、1。
- 使用[已核验的三件套及来源](gate-b-resolution.md)。缺少 Packet.dll 是历史启动失败最有支持的解释，旧加载器错误未实测，调查关闭。本次仅在真实会话预检中按常规预算复核版本，没有延长超时、下载或安装程序。
- 私有源仍是指北导入的 profile.toml。已知 GUI 配置是否相同仍待确认。以本机 p10 既有记录核对选中 SSH 配置、账户和身份引用、原主机公钥查找名、三条匹配信任记录。首次比较遗漏历史 gpu_details，使用 A-G 的完整原范围重算后与原摘要一致。仅核对旧绑定，无权复用。没有读取私钥内容。
- 宿主只读检查专用 NTFS 目录及继承，所有者为当前用户或管理员组，授权仅给用户和 SYSTEM。核验真实程序、来源、信任和身份文件标识，检查父链重解析点、应用目录清单、文件共享及运行根。两次启动前快照均无已知实例或拟用端口冲突。没有操作 GUI。
- 维护者确认允许独立实例、动态地址、既有三个 TCP 对端、配对 UDP 省略及必要加密握手、保活、路由和控制通信。选择 no-tun-paired-tcp，单目标、直达一跳，不批准其他中继、加速或额外探测。保留[逐字段转换依据](gate-b-resolution.md)。三项 TCP 保留、三项 UDP 省略，未改原文件。
- 另批精确配置语法检查。UTC 2026-12-15 17:51:38，在提升宿主执行一次 `easytier-core.exe --check-config --config-file - --disable-env-parsing`，标准输入为真实计划的 1522 字节，丢弃输出，限 2 秒。实测 135 ms，退出 0。复核三件套及私有引用，运行目录仍为空。只证明解析成功。
- 私下提供目标和计划、网络、提升风险以及系统巡检的完整绑定。批准从确认起至 UTC 2026-12-15 18:26:16。授权包括提升宿主供应链及隔离风险、127.0.0.1 上分别批准的 TCP 50222 至目标 SSH 和管理口 50223、强制退出和自有临时文件清理，另批既有非管理账户的一次系统只读巡检。实际进入前重新比对操作员、源代码、授权摘要、精确配置、期限、私有文件、外部路径缺席及冲突条件。不记录可重用的私有值。

## 会话结果

UTC 2026-12-15 17:58:30，从当前工作树调用一次 managed.refresh，选择 external=absent、privilege=elevated-explicit。审计钩子限定完整命令行和次数。下表为去除私有路径后的实际动作。

| 操作 | 预算 | 实际 |
|---|---|---|
| easytier-core.exe --version 和 easytier-cli.exe --version | 各一次，各 2 秒 | 均匹配 2.6.4-8428a89d |
| [单次启动命令](../../../src/labmoor/managed.py)，独占配置，禁环境替换、关闭文件和控制台日志、禁公共监听、显式回环管理口及 /32 | 30 秒，最多 30 次启动采样 | 自建一个 Core，观察到两项自有回环监听 |
| easytier-cli.exe --rpc-portal 127.0.0.1:50223 --output json，分别追加 route list 和 port-forward list | 每组共 2 秒，含 SSH 前后各项最多 32 次 | 路由查询 2 次，转发查询 1 次。第二次路由检查未满足批准条件。未记录第一轮映射是否已就绪，不据此宣称端到端就绪 |
| 系统 OpenSSH，仅公钥，严格 HostKeyAlias，system=true、gpu=false、envs=[] | 连接 5 秒，本地 20 秒，远端 12 秒 | 0 次。无验钥、认证、远端命令、GPU 操作或受管观测 |
| 终止自建句柄并核验 | 退出等待最多 10 秒 | 整个 refresh 含失败收尾 2623 ms。无残余已知实例或两个目标端口的 TCP 监听，配置及锁均不存在。运行目录仅剩一次性使用标记。重新校验依赖和来源成功 |

[固定 CLI](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/easytier-cli.rs#L1764-L1782)以 cost=1 输出 DIRECT。[观察器](../../../src/labmoor/observer.py)在本机地址和目标行已出现、但目标行不满足 path_len=1 且 next_hop_ipv4=DIRECT 时拒绝本次直达策略。未保存原始路由表、实际跳数或下一跳。不能据此指定某中继、认定 UDP 必需、证明 TCP 长期不通或断定 SSH 故障。

## 清理边界及风险

本机操作系统路由和覆盖网路由是两套独立证据。PowerShell 在调用前后只在内存比较接口 ID、系统代理启用位、服务名、防火墙规则名称和 Get-NetRoute ActiveStore 的接口、目的前缀、下一跳和度量。前四项相同，**活动路由摘要不同**。原差异只保留布尔结果，无法恢复增删明细或判断归因。没有发出任何路由或系统设置修改命令。不能据此排除第三方程序或并发系统活动的影响。

后续只读观察到 72 项活动路由、0 项持久路由、0 个启用的 EasyTier 命名适配器，连续两份活动快照一致。Get-NetRoute 未提供 Age，改用 [GetIpForwardTable2](https://learn.microsoft.com/en-us/windows/win32/api/netioapi/nf-netioapi-getipforwardtable2) 读取 [Age](https://learn.microsoft.com/en-us/windows/win32/api/netioapi/ns-netioapi-mib_ipforward_row2)。当时两条近期 IPv6 链路本地项估算更新时间约在会话开始后 61 秒，均非默认路由。这不能还原前后快照差异。未尝试回滚或接管系统网络。

按[上游包分类](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/peers/acl_filter.rs#L298-L395)，生成的入站、出站、转发链默认丢弃，只允许目标 /32 及其 SSH TCP 端口的出站流和匹配回复。控制消息和解析失败的包可绕过数据规则。No-TUN 代理可能触达回环服务，管理 RPC 对同机进程存在写入风险，原始 ICMP 套接字可能可用。[上游初始化](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/common/log.rs#L179-L228)即使过滤关闭也可构建日志写入器，因此额外拒绝清除非空日志。此处没有证明硬隔离、严格出站白名单或实际数据流 ACL 效果。

## 下一道门槛

暂停真实操作。优先离线确认网络所有者允许的目标拓扑。若确须单一中继，仅考虑已有 Runtime.via，私下绑定明确的相邻节点，只允许经它的两跳路径。若必须直达，继续拒绝其他路径。不可从本次结果推定具体中继。下一次申请前准备本机路由差异的脱敏逐项比对，先保留前后差异的类型、地址族及时间，再核实残余风险。任何后续会话均需新的网络、提升及巡检许可。

仍需验证真实转发映射、严格 SSH 身份、系统观测、会话前后状态及重复操作的可靠性。受管缓存来源、许可消费和故障恢复在日常 doctor 接入前另行评审。未开放无人值守启动、常驻进程或 P02。

## 工程回归

本机 Python 3.13.7，pytest 9.2.0、Ruff 0.17.7、mypy 2.4.1、build 1.6.1、setuptools 84.2.1、wheel 0.48.0、pip 25.2。未新增生产依赖。

```powershell
$dev = '.\.venv\p00q-dev\Scripts\python.exe'
$clean = '.\.venv\p01-ready-wheel\Scripts\python.exe'
& $dev -I -B -m pytest -q -rs
& $dev -I -B -m ruff check .
& $dev -I -B -m ruff format --check .
& $dev -I -B -m mypy --strict src
& $dev -I -B -m mypy --strict --platform linux src
& $dev -I -B -m labmoor validate examples/experiment.toml --json
& $dev -I -B -m build --no-isolation --outdir .venv\p01-ready-dist
& $dev -I -B -m venv .venv\p01-ready-wheel
& $clean -I -B -m pip --isolated --disable-pip-version-check install --no-index .venv\p01-ready-dist\labmoor-0.1.0.dev0-py3-none-any.whl
& $clean -I -B -m pip --isolated --disable-pip-version-check check
& $dev -I -B -m tarfile -e .venv\p01-ready-dist\labmoor-0.1.0.dev0.tar.gz .venv\p01-ready-unpack --filter data
```

源码和解包后各 282 通过、3 子测试通过、2 跳过（Linux 管道选择器及目录描述符），无失败。Ruff 两项及 17 个源文件的两次严格类型检查通过。Linux 仅静态检查。清单返回 ok=true、execution=not_submitted。沿用[解包、安装后检查及文档脚本](gb-verification.md)，将临时环境名 p01-gb 改为 p01-ready。解包来源、四个示例、入口、Unicode 路径、错误 JSON、离线清单、合成 GPU 缓存及恢复、组网预览均通过。没有对打包版本再次发起真实操作。

| 构建物 | SHA-256 |
|---|---|
| labmoor-0.1.0.dev0.tar.gz | 2d4746f79c0ad0fa42aadc75cc276f3719de37e633d0e28a616de96d0f2bad35 |
| labmoor-0.1.0.dev0-py3-none-any.whl | 092df8f09123293b3b51c698127c47bbb93783f502ecb3c06226c15189f0e775 |

| 需求与案例子集 | [合成回归](../../../tests/test_managed.py) |
|---|---|
| R01、R02、R20，Q01、Q03 | test_explicit_peer_policy、test_reject_unsafe_conversion、test_target_only_overlay_rules、test_opt_in_refresh_stops_after_identity_failure |
| R19、R02，Q02 | test_elevated_refusals、test_no_automatic_privilege_fallback、test_packet_required_before_execution、test_elevated_token_change_stops_before_ssh、test_route_and_relay_policy |
| R21，Q30 | test_controller、test_stuck_cleanup_retains_lock、test_private_log_cleanup、test_child_exit_does_not_signal_another_process |

### 下一次托管矩阵

新工作树未提交，未调度。待另行批准提交推送及调度后，在 Actions 选择 [Local scaffold checks](../../../.github/workflows/ci.yml)，确认 main 指向拟验完整 SHA，使用 Run workflow 手动触发一次。核对运行 head_sha、四组作业及实际检出 SHA。ubuntu-latest、windows-latest 各配 Python 3.11、3.13。逐项记录测试、跳过原因、Ruff、mypy、示例清单及作业链接。禁止在托管环境使用私有数据。该矩阵不含真实组网或已提升桌面验收。

### 工作树

git status --short --branch --untracked-files=all。未暂存、未提交、未推送。

```text
## main...origin/main
 M FILES.md
 M docs/04-security.md
 M docs/15-managed-connectivity.md
 M docs/adr/0009-managed-windows-policy.md
 M docs/adr/README.md
 M docs/status.md
 M src/labmoor/_winstate.py
 M src/labmoor/managed.py
 M src/labmoor/observer.py
 M tests/test_managed.py
?? docs/evidence/P01/acceptance.md
?? docs/evidence/P01/gate-b-operation.md
?? src/labmoor/_wintrust.py
```
