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

## A 在连接前暂停

| 观察项目 | 实际结果 |
|---|---|
| 本机到原端点的选路 | Windows GetBestInterfaceEx 和活动路由表显示选中接口仅匹配默认路由。UTC 07:39:37 再用 Find-NetRoute 和 Get-NetAdapter 对照，仍为默认路由，未能确认所选接口属于原 external-overlay |
| 远端 shell 与非交互启动 | P01 的另一条固定巡检命令曾成功，现有证据仍不能确认当前启动配置不会写文件或触发其他任务。未读取远端启动文件 |
| SSH 尝试、重试 | **0 / 1**，重试 0 次。未启动 SSH 客户端，未发送命令。没有在线验钥、认证或远端响应 |
| 实际 SSH 耗时与退出码 | 均不适用，未创建客户端进程。离线核验耗时不作为 SSH 时间，未取得退出码 |
| 系统与解释器 | 本次未观测 Linux、架构、UID、Python 版本、路径、ELF 或摘要。Runner 兼容性未定 |
| HOME、权限与存储 | 未观测 HOME 属主、模式、挂载、可用空间、只读状态或配额。未知是否跨节点共享 |
| 系统接口与进程 | 未观测 procfs、boot、启动计数、父进程、选择器或系统接口。未验证脱离会话或登出存活 |
| Runner 根、测试目录与 smoke.py | 三者均未检查，存在性与归属未知。尚未证实缺失，不能据此申请创建 |

默认路由本身不能确定实际经过的网络。库存标签与旧缓存也不能证明原路径当前就绪。依据本轮授权第 4 节，在连接前停止。没有证据表明 p10 不可达、验钥失败或程序执行失败。未启动受管 EasyTier、切换目标或路径，未修改信任、查看 GPU、创建远端对象、执行作业、取消或清理。

## 恢复条件

仍停在 A。原外部覆盖网由操作者确认就绪后，在原控制端仅对原端点复核选路，并由操作者或负责人确认可信 POSIX shell 和无写入的非交互启动配置。保持原授权对象、连接限制及字节身份，重新核对无变化后方可使用这一次机会。无后台等待或自动连接。

R04–R07、R28 · Q04–Q08、Q27 仍缺实机证据。写入前还须核实单控制端协作、共享账户试验许可、短时普通 CPU 进程、调度及登出政策、节点本地存储与原子性、2 MiB 额度、确切路径和后续核查及清理权限。若 A 发现网络盘或跨节点共享，先核实可用的节点本地位置。若已有对象，先核实来源与用途。后续创建、安装、独立握手、CPU 验证、取消和清理均未获批。

## 本地验证与交接

```powershell
$python = (Resolve-Path '.venv/p00q-dev/Scripts/python.exe').Path
& $python -I -B -m pytest -q --tb=short -rs tests/test_execution.py tests/test_hosts.py tests/test_inspection.py -k 'preflight or qualification_script_bytes or change_invalidates or trust_failure_quarantines_execution or single_ssh_failure_no_retry_and_revoke or fixed_invocation or client_environment_allowlist or controlled_subprocess_errors or timeout_and_boundary or bounded_ssh_diagnostic'
& $python -I -B -m ruff check .
& $python -I -B -m ruff format --check .
git diff --check
git diff --cached --check
```

- R02、R19、R20、R23 · Q03、Q23。Windows 定向测试 28 项通过，166 项未选，1.67 秒。覆盖[探针字节、挂载解析与绑定](../../../tests/test_execution.py)、[身份变更和禁止重试](../../../tests/test_hosts.py)、[固定参数、子进程超时和输出上限](../../../tests/test_inspection.py)。只使用合成输入和本地受控进程。
- 另在内存中验证一次性结果过滤逻辑，一份合成响应通过并脱敏，11 份异常响应被拒，包括多行、截断、非 ASCII、重复字段、身份不符和超限。合成数据不作为主机事实。

Ruff 检查通过，123 个文件格式合规。[索引与文档脚本](../P01/gb-verification.md)核对 135 个文件、31 个需求、32 个用例、21 个固定版本通过。差异空白检查通过。改动限 FILES.md、docs/status.md 和 docs/evidence/P02 下的 README.md、gates.md、本文。原探针、生产代码、工作流及历史托管记录保持不变。提交 SHA 和最终 Git 状态见交接消息，未推送。
