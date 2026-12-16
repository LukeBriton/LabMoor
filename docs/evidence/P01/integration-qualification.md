# P01-N-I-Q · 托管矩阵与真实登记 · 2026-12-16

**in progress**。托管四项通过，p10 私有登记完成。停在操作者本人终端确认门槛。尚无真实撤销、生产 CLI 受管巡检或连续运行证据。P00、[P01 Core](acceptance.md) 和[限定 Gate B](trusted-overlay.md) 验收不变。此前的 [NVML 故障](nvidia-incident.md)和[首次系统路由差异](gate-b-operation.md)仍保留。限定 Gate B 的内部调用不计入本次 CLI 资格。

## 版本及范围

起始 `git status --short --branch --untracked-files=all` 仅显示 `## main...origin/main`。HEAD、本地 origin/main 及 GitHub main 均核实为 `fd78e48371a605bd5d164532dbe892df1beb7fa0`。该版本与实施提交 `79ec555b73cbe3ee6693c0908173071a9afd7003` 的 src、tests、pyproject.toml 和工作流无差异。两条提交的 Assisted-by 尾注未变。

用 git show 读取 23 个已提交 Python 文件，按文件名排序，对文件名与字节 SHA-256 的二元列表计算 private.digest。提交、工作树和已安装 wheel 的源码均为 `8b131af7b5c7e533658c84d6ac3386c0bb2a2a5957b2b7ae9485b452f2e25848`，与[本地工程记录](integration.md)一致。沿用原始源码及解包各 370 项、3 子测试通过、2 跳过和安装版 40 项通过的记录，本轮没有重跑打包或换版。

## GitHub Actions 实测

[Local scaffold checks · 49736426927](https://github.com/LukeBriton/LabMoor/actions/runs/49736426927) 首次运行成功。UTC 06:37:08 至 06:38:21。用已有认证两次按完整 head_sha 查询该工作流，均为零项。调度前复核远端 main、工作流 active 及 ci.yml Git blob `880faee435ebfa0502cdc0f3ce9853e0034b1cc9`。仅一次 POST dispatches，ref 为 main，HTTP 204。GET 运行、jobs 和 logs，核实 workflow_dispatch、运行及四个作业 head_sha、各作业检出日志均匹配上述 fd78e48 完整 SHA。未更改工作流、权限或设置。只在内存筛选日志。

| 作业 | Python | pytest 9.2.0 | 跳过 |
|---|---|---|---|
| [Windows 3.11](https://github.com/LukeBriton/LabMoor/actions/runs/49736426927/job/153214519488) | 3.11.9 | 370 通过，2 跳过，26.35 s | Linux 管道选择器、目录描述符 |
| [Windows 3.13](https://github.com/LukeBriton/LabMoor/actions/runs/49736426927/job/153214519845) | 3.13.17 | 370 通过，2 跳过，13.41 s | 同上 |
| [Ubuntu 3.11](https://github.com/LukeBriton/LabMoor/actions/runs/49736426927/job/153214519825) | 3.11.18 | 371 通过，1 跳过，5.51 s | Windows 盘符 |
| [Ubuntu 3.13](https://github.com/LukeBriton/LabMoor/actions/runs/49736426927/job/153214519796) | 3.13.18 | 371 通过，1 跳过，6.43 s | Windows 盘符 |

四项各收集 372 个测试，零失败。对照该提交的用例和日志，Ubuntu 的 test_gpu.py、test_inspection.py 全部执行，含 test_concurrent_pipe_limits 和 test_linux_metadata_links。唯一跳过为 test_hosts.py:561。Windows 跳过 test_gpu.py:140 和 test_inspection.py:210。四项 test_provider.py 各 40 个通过。Ruff check、format --check（101 文件）、mypy（23 源文件）和示例清单校验全部成功，JSON 返回 ok=true、execution=not_submitted。覆盖 R01、R02、R03、R19、R20、R21、R25 的[既有回归映射](integration.md)，真实操作及故障证据单列。

## p10 本机离线预检与保存

- 使用上述安装版，确认原库存 external-overlay 主机与指定 SSH 别名重新导入结果相同，按历史完整范围重算的信任与账户绑定匹配外部缓存。仅核对私钥引用和文件标识。原外部缓存存在，未发现待用直接许可。未授予或恢复直接权限。
- 本机已有提升令牌 1/1，未改变权限。专用应用及 runtime 目录的所有者、DACL、文件标识、链接限制和目录内容检查通过。普通库存沿用独立权限约定。其 ACL 含所有者权限、SYSTEM、管理员组及沙箱读执行条目，不能套用专用运行目录的双条目断言。未修改 ACL。登记后新增 managed 目录和记录未见继承该沙箱读执行条目。
- 三件套完整散列匹配[核定版本](gate-b-resolution.md)。使用原指北 TOML，未读取或假设 GUI 实际配置相同。生成 1522 字节，3 个 TCP、配对省略 3 个 UDP。用历史 gate-b-v6 的既有截止时间及当前计划、目录、令牌等绑定只读比对原已消费标记，匹配。未复用旧许可。未执行程序版本查询、启动 Core 或接入覆盖网。
- 初查未登记。按[登记流程](../../15-managed-connectivity.md)对 p10 执行 network register 预览，选择 no-tun-paired-tcp、trusted-overlay、elevated-explicit、回环转发 50222、管理口 50223、retain_differences=true。维护者审阅后明确同意仅保存此登记。再次核对相同预览与历史计划后，在禁止创建子进程与网络套接字的本地进程内调用同一 CLI 入口保存一次。UTC 06:44:22 核实 saved=true、authorized=false，原清单和外部缓存字节未变，runtime 目录项未变，仅新增私有提供方记录。前后已知实例和两项 TCP 监听冲突数均为零。实际启动前仍须本人重新确认外部路径缺席。
- 安装版 network provider --host p10 返回 registered=true、configuration_available=true、authorized=false、reason=NOT_AUTHORIZED、network=unknown、controller_locked=false、residual=false、review_required=false。doctor --host p10 --cached --via managed 退出 4，cached=true、state=unavailable、data=null，符合首次观测前的状态。未读取为在线状态，未恢复备份。

## 本人终端门槛

执行通道的 stdin 和 stderr 均非 TTY，无法交由操作者本人输入。未调用真实 approve、revoke 或 refresh，未模拟确认。以下 PowerShell 命令供操作者在原有已提升交互终端逐步执行。从仓库根目录使用已核验安装版，$store 为原私有清单根目录。

```powershell
$lm = (Resolve-Path '.\.venv\p01-ni-wheel\Scripts\labmoor.exe').Path
& $lm --home $store network provider --host p10 --json
& $lm --home $store network approve --host p10 --valid-for 600 --json
& $lm --home $store network provider --host p10 --json
& $lm --home $store network revoke --host p10 --json
& $lm --home $store network provider --host p10 --json
```

此次只做离线撤销。批准前须无其他待用许可。本人逐项确认后，核实 authorized=true，再撤销，检查 revoked=true 和最终 authorized=false、reason=APPROVAL_REVOKED。provider 状态与 refresh 共用 operation.verify，撤销先于现场确认和启动被拒。禁止用刷新试验撤销。另核对无新增 Core、监听、SSH 或消费标记。当前尚未取得这些结果。

| 后续门槛 | 本次证据 |
|---|---|
| 会话 1 | 未批准、未执行。撤销演练通过后，按[原申请](integration.md)独立确认网络信任、TCP 与控制面通信、一至两跳动态路径、两项监听、一次启动、已提升本机风险、五阶段 Windows 审计、清理和一次严格 HostKeyAlias 公钥 SSH。新 ID 和 600 秒窗口，仅 system=true、gpu=false、envs=[] |
| 会话 1 离线核对 | 未执行。须核对已消费、进程结束、两口释放、临时文件及锁清除、五份快照、观测范围、来源、时间与新鲜度、身份隔离及外部缓存不变。任何未决异常阻止下一步 |
| 会话 2 及离线 GPU | 未进入。仅在前项全部通过后独立申请新 ID、窗口、提升和系统加 GPU v2 权限。无详情、环境或负载。核实逐卡数据、两次独立消费与结果、缓存替换及来源隔离。基础设施故障与非关键元数据缺失分开判断 |

本轮没有真实会话耗时、新的 Windows 路由采样或退出清理结果。快照不能证明完整隔离。保留人工恢复边界，禁止按名称或 PID 清理、回滚系统路由、自动重试或放宽策略。普通用户实际联网、其他发行版或网络和无人值守启动均在本次范围外。

## Git 交接

按 [gb-verification](gb-verification.md) 的文档校验脚本核对 113 个文件、相对链接、语法、31 项需求、32 项用例和 21 个固定版本，全部通过。git diff --check 与暂存前 git diff --cached --exit-code 通过。提交前状态如下。

```text
## main...origin/main
 M FILES.md
 M docs/status.md
?? docs/evidence/P01/integration-qualification.md
```

本轮冻结功能，仅更新 FILES.md、docs/status.md 和本记录。建议提交 `docs(p01-n): record hosted qualification and p10 provider registration`，沿用维护者指定尾注。只做本地提交，不推送。该文档提交不改变上表受测源版本。P01-N-I 不具备 review-ready 条件。[ADR-0011](../../adr/0011-managed-integration.md) 保持 proposed，待完整实测后再建议按已验证范围接受。未进入 P02。
