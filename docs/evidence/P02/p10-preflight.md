# P02-Q3 · p10 只读预检 A

2026-12-17，**awaiting qualification**。维护者接受 [P02-Q2 托管复验](hosted-839083e.md)和 [ADR-0012 附录](../../adr/0012-existing-run.md)限定的协作共享 UID 候选模型。本轮授权限[原 A 方案](gates.md)的一次只读尝试和本地提交。协议 v1 和 ADR-0012 仍为候选。P00 已接受，P01 保持关闭，未进入 P03。

## 授权对象及离线核验

- 初始 `git status --short --branch --untracked-files=all` 仅为 `## main...origin/main`。`git rev-parse HEAD origin/main` 两项均为 `2b5edc3e0fa54f1f74c87f208fc46515e90bb9ef`。托管受测版本为 `839083e18a087c396b56af5a3b63dc907f1ebf45`，[运行 49780017772](https://github.com/LukeBriton/LabMoor/actions/runs/49780017772) 四项成功。本轮未再调度。`git diff --exit-code 839083e HEAD -- src .github pyproject.toml` 返回 0。
- 用 Python 以二进制方式读取 `git show 2b5edc3:docs/evidence/P02/preflight.py`，同工作树逐字节比较，核对 ASCII、LF 和末尾换行。按 `exec /usr/bin/python3 -I -S -B -c ` 加完整原文的 shlex.quote 构造唯一命令，shlex.split 往返一致。另用 PowerShell 读取原始字节，先排除单引号、CR 和非 ASCII，再按固定前缀及一对单引号独立重建命令。两种实现的长度与 SHA-256 均符合批准值。

| 对象 | 字节数 | SHA-256 |
|---|---:|---|
| [原探针](preflight.py) | 5999 | `662f8d1936926e0d13f4e5cd34abdf869ec6fab513fac44401dc76fa20190e94` |
| 完整命令参数 | 6035 | `c2662da9d35c5c91686d8395c9ab131af2c9835d2e7ac775f5d1b4608b1eb26a` |

- 本机对原 p10 的唯一 external-overlay 库存重新静态导入 SSH 别名，字段一致。核实原账户、地址、端口、身份文件引用、原信任库和精确端点的三条主机公钥记录。按 [P01 A-G](../P01/gpu-gate.md) 历史范围重算 profile 与信任绑定，匹配原缓存，不复用旧许可。[controller.binding](../../../src/labmoor/execution/controller.py) 检查通过，两种来源均无身份隔离标记。系统 OpenSSH 文件版本 9.5.4.1。离线检查未读私钥内容，未发起网络探测。
- 连接限制保持不变。仅原操作者已建立的外部覆盖网、原端点、原普通账户、原凭据与本机信任库。[系统客户端参数](../../../src/labmoor/transport.py)隔离通用配置，严格验钥，禁代理、转发、复用和密钥更新。连接 5 秒、进程 20 秒、stdin 为空、仅接受一行含 LF 至多 8192 字节的 ASCII JSON，失败不重试。

## A 实机结果 · 一次成功，授权已用

首次离线检查只见默认路由。UTC 07:39:37 用 Find-NetRoute、Get-NetAdapter 交叉核实后暂停，SSH 尝试为 0，见提交 `5d38502`。操作者随后通知继续。UTC 07:50:03 两项命令确认 Windows 已为原端点选择启用的 EasyTier 网卡和非默认路由。发送前用 GetBestInterfaceEx 及活动路由表再次核对，原接口和直达路由均匹配。全程未启动受管组网或切换端点。

维护者明确说明 **未核实非交互登录启动配置，允许本次尝试**。未检查远端启动文件。不能保证登录初始化自身没有副作用，亦不将本次决定延用至以后写入或执行。

恢复时 `git status --short --branch --untracked-files=all` 仅为 `## main...origin/main [ahead 1]`，本地 HEAD 为 `5d38502d607991cb344e5ef3bdff68be4c26958a`。origin/main 仍为上方授权版本。分派前重验生产源码、工作流、测试和探针与授权版本一致，直接取该版本的探针原始字节重算上表两项身份。再次核对原库存、账户、凭据引用与信任绑定。

| 实测项目 | 脱敏结果 |
|---|---|
| 连接与计时 | 2026-12-17 UTC 07:52:05.347 至 07:52:06.090。单调时钟计得本机传输调用 742.910 ms，系统 SSH **1 / 1 次**，重试 0，退出码 0 |
| 调用与响应 | 私下以 `transport.bounded([*transport.client_args(host), command], b"", timeout=20)` 分派。审计钩子限定唯一命令行和环境。严格验钥，stdin 关闭。stdout 一行 ASCII JSON，含末尾 LF 共 842 字节，结构、类型与一致性核验通过 |
| 系统与账户 | Linux x86_64。实际与有效 UID 相同且非 root，HOME 的规范路径与属主检查通过，模式 0755。共享 UID 无法证明个人身份或隔离同账户使用者 |
| 解释器 | 系统 Python **3.12.3**。/usr/bin/python3 解析为 /usr/bin/python3.12，与 sys.executable 及探针自身 /proc/self/exe 身份一致。root 所有、可执行 ELF、0755，单硬链接，已取得 SHA-256。符合解释器初筛，未验证完整 Runner 兼容性 |
| 进程接口 | procfs 身份匹配，boot ID 非零，启动计数为正，父进程匹配。UTC 与控制端接收时差在 60 秒内。EpollSelector 以及 setsid、pipe、waitpid、fsync、replace 可见。未测试分离、信号、同步或登出存活 |
| HOME 存储 | 匹配挂载类型 **ext4**，只读标志为否。普通用户可用空间快照 57,015,173,120 字节（向下取整 54,373 MiB）。未试写，未核实个人配额、跨节点可见性、原子性或掉电耐久性 |
| 目标对象 | Runner 根与测试目录均为 absent。父目录缺失，故 smoke.py 报告 absent，未读取脚本。只能观察 HOME 的挂载，两个尚不存在的目录没有独立挂载证据 |

原始观测和绑定保存在原控制端的仓库外私有目录，排他新建后同步、回读并离线复核。Git 中不保存真实用户名、UID、HOME 路径、地址、设备号、boot ID、可执行文件摘要、SSH 指纹或凭据。本次只发送固定探针。未探查 GPU、其他主机或其他使用者，未执行远端写入、安装、测试作业、取消或清理命令。

## 下一门槛 · B 未获批

ext4 仅支持列为本地盘候选。写入前请负责人确认实际后端、是否跨节点共享、排他新建、同目录替换和文件及目录同步语义。若共享或不明，暂停并先确认可用的节点本地位置。还需确认唯一控制端与其他使用者互不干预的时段、共用账户试验许可、两个确切位置、2 MiB 额度、短时普通 CPU 作业、调度及登出政策、后续核查和自建对象清理权限。

[申请 B](gates.md)限额外一次 SSH，仅独占创建 0700 的测试目录和 0600 的 134 字节脚本并同连接回读。不得覆盖已有对象或执行脚本。R04–R07、R28 · Q04–Q08、Q27 仍缺实机证据。安装、独立握手、断开后重连、确认丢失恢复、直接子进程取消、最终只读核查和清理均须分别授权。

## 本地验证与交接

```powershell
$python = (Resolve-Path '.venv/p00q-dev/Scripts/python.exe').Path
& $python -I -B -m pytest -q --tb=short -rs tests/test_execution.py tests/test_hosts.py tests/test_inspection.py -k 'preflight or qualification_script_bytes or change_invalidates or trust_failure_quarantines_execution or single_ssh_failure_no_retry_and_revoke or fixed_invocation or client_environment_allowlist or controlled_subprocess_errors or timeout_and_boundary or bounded_ssh_diagnostic'
& $python -I -B -m ruff check .
& $python -I -B -m ruff format --check .
git diff --check
git diff --cached --check
```

- R02、R19、R20、R23 · Q03、Q23。Windows 定向测试 28 项通过，166 项未选。初次 1.67 秒，实测后复验 1.87 秒。覆盖[探针字节、挂载解析与绑定](../../../tests/test_execution.py)、[身份变更和禁止重试](../../../tests/test_hosts.py)、[固定参数、子进程超时和输出上限](../../../tests/test_inspection.py)。只使用合成输入和本地受控进程。
- 另在内存中验证一次性结果过滤逻辑，一份合成响应通过并脱敏，11 份异常响应被拒，包括多行、截断、非 ASCII、重复字段、身份不符和超限。用本地 Python 子进程验证空 stdin 和单次调用限制，第二次启动被审计钩子阻止。合成数据不作为主机事实。

Ruff 检查通过，123 个文件格式合规。[索引与文档脚本](../P01/gb-verification.md)核对 135 个文件、31 个需求、32 个用例、21 个固定版本通过。差异空白检查通过。实测后的更新限 docs/status.md 和 docs/evidence/P02 下的 README.md、gates.md、本文。首次暂停记录另更新了 FILES.md。原探针、生产代码、工作流及历史托管记录保持不变。提交 SHA 和最终 Git 状态见交接消息，未推送。
