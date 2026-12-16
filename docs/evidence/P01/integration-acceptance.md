# P01-N-I 限定验收与 P01 关闭 · 2026-12-16

**维护者确认 P01-N-I accepted in scope，P01 在当前已验证产品范围内关闭。** 维护者本人在交互式 PowerShell 中完成撤销演练及两次生产 CLI 巡检，并授权在离线复核通过后正式记录验收。所供终端记录与本机留存证据一致，未发现实质阻塞。[ADR-0011](../../adr/0011-managed-integration.md) 按下述范围接受。P00、[P01 Core](acceptance.md)、[内部 Gate B](trusted-overlay.md) 及 ADR-0008 至 0010 原裁决保持不变。P02–P09 待另行授权。

## 受测版本与工程证据

- 实施提交为 `79ec555b73cbe3ee6693c0908173071a9afd7003`。托管受测版本为 `fd78e48371a605bd5d164532dbe892df1beb7fa0`。[四项作业及检出核对](integration-qualification.md)见 [Local scaffold checks 49736426927](https://github.com/LukeBriton/LabMoor/actions/runs/49736426927)。Windows 3.11、3.13 各通过 370 项、跳过两个 Linux 专用测试。Ubuntu 3.11、3.13 各通过 371 项、跳过一个 Windows 专用测试。四项 Ruff、mypy、清单验证均通过。
- 本次起始 main 干净，HEAD 与本地 origin/main 均为 `92c13cc534aebb9c3447b2d2961b025433f137fa`。从受测版至此仅增加登记和托管证据并更新索引、台账。本次关闭也仅改文档。安装版 23 个 Python 文件按[原方法](integration.md)复算的源码摘要与 fd78e48 一致。沿用已通过的本地打包及安装验证，未重新构建或调度工作流。

## 操作与结果

适用环境为 Windows 10 x86_64 已提升控制端、已核验的 EasyTier v2.6.4 Core、CLI 和 Packet.dll，构建 2.6.4-8428a89d。沿用[原登记](integration-qualification.md)的指北 TOML、no-tun-paired-tcp、No-TUN、三个 TCP 对端、显式 elevated-explicit 及 trusted-overlay 一至两跳限制。只检查 p10 原有 SSH 服务。此处采用已批准的路由策略范围，不推断两次实际中继身份或精确跳数。

| 环节 | 维护者实际操作及终端记录 | 本次只读复核 |
|---|---|---|
| 本地撤销 | 从 NOT_AUTHORIZED 到交互批准，provider 显示 authorized=true。revoke 返回 revoked=true，随后 authorized=false、APPROVAL_REVOKED。期间未刷新 | 独立撤销决定、对应批准记录均存在，无该操作的巡检结果 |
| 系统巡检 | UTC 2026-12-16 06:58:43，system=true、gpu=false、env_count=0。Linux x86_64，40 逻辑 CPU，128544 MiB 内存。无缺项，退出 0 | 首次操作已消费。离线 doctor 当时返回同一时间的 fresh 观测。按首份请求、已核对的共同来源字段及该次离线数据在内存重建观测记录，与保留的首份结果摘要完全匹配 |
| 系统加 GPU 巡检 | UTC 2026-12-16 07:00:32，system=true、gpu=true、env_count=0，未选 gpu-details。系统数据一致，取得两张卡。PARTIAL，退出 6 | 第二次独立消费。当前受管缓存与第二份结果摘要、操作记录及当时离线 gpu list 的设备和工具数据相符。维护者确认离线 doctor 也返回同一次观测 |

两次均由维护者分别批准网络、巡检和本机提升风险。三个操作 ID 互异，窗口各 600 秒。复核登记文件身份、原计划、操作者、SSH 调用绑定、各自范围和目标绑定。两个消费决定的网络、覆盖网、提升及巡检绑定均分别匹配，均有对应的使用标记。首次结果落盘后才签发第二次会话许可。没有复用撤销或已消费的操作。两次结束后 provider 均报告 APPROVAL_CONSUMED、authorized=false、residual=false、controller_locked=false。

两份结果均确认严格 SSH 验钥、巡检完成、自有资源清理，identity_failed=false，未记录失败。两次各有五次 Windows 观察，windows_audit=unchanged、review_required=false。离线检查未见控制器锁、运行锁、临时 Core 配置、运行日志残留、复审或身份隔离标记。终端复制有截断，现有记录可以核实上述结论，无法独立还原每次会话的准确耗时、进程创建总数或逐包路径。未见额外操作记录。

## GPU 正常路径判定

| 设备 | 型号 | 总显存 MiB | 当时可用 MiB | 利用率 | 驱动 |
|---|---|---:|---:|---:|---|
| 0 | NVIDIA GeForce RTX 3090 | 24576 | 20221 | 0% | 575.57.08 |
| 1 | NVIDIA GeForce RTX 3090 | 24576 | 24107 | 0% | 575.57.08 |

两个设备身份不同。驱动报告 CUDA 能力 12.9。devices、capability 两项耗时分别为 55 ms、56 ms，退出码均为 0，类别均为 OK。复用 P01 观测校验器得到唯一缺项 `toolkit:no_metadata`。保留退出 6 和部分结果语义。维护者确认逐卡必需观测完整，接受本次 GPU 正常路径。缺少可选元数据不能推断 Toolkit 未安装，运行能力仍为 unverified。没有检查环境或执行 CUDA 负载。[p9 的 NVIDIA 基础设施故障](nvidia-incident.md)仍独立保留。

## 缓存及证据边界

- 当前受管缓存按登记、逻辑主机、计划、运行组件、目标和巡检范围绑定。第二次观测替换第一份受管缓存，第一份结果摘要仍在。离线 fresh 仅描述当时的 300 秒有效期。读取不恢复授权。
- 外部路径缓存仍为独立文件，保留 UTC 2026-12-15 07:54:48 的[原 GPU 观测](gpu-gate.md)，文件修改时间早于本轮操作，设备身份集合一致，范围与受管记录不同。外部路径许可仍缺席。依据时间、结构、观测与授权边界判断保留情况，未假定存在可比对的历史全文件摘要。
- R01、R02、R03、R19、R20、R21、R25 对应的审批、只读范围、真实观测、离线隔离和清理证据见上表。异常及破坏性条件沿用[既有回归映射](integration.md)。本轮仅在内存核对终端记录和现有本地记录，禁止联网、写入私有记录及创建子进程。未重复撤销、启动 EasyTier、发起 SSH 或还原缓存。未收录原始终端输出、设备唯一标识、地址、凭据或批准值。
- 保留[首次 Windows 路由差异](gate-b-operation.md)未解释。五次快照不证明完整操作系统或包路径隔离。普通用户实际受管组网、其他版本或配置、任意跳数、无人值守提升启动、自动崩溃恢复、CUDA 负载、远程 Runner 和实验执行均在范围外。残留处置仍由操作者核验并单独授权。验收不授予后续网络或执行权限。

## 交接

本次变更限 FILES.md、README.md、docs/status.md、docs/04-security.md、docs/05-roadmap.md、docs/15-managed-connectivity.md、docs/adr/README.md、docs/adr/0011-managed-integration.md 和本记录。使用 [gb-verification 文档检查](gb-verification.md)核对 114 个文件、相对链接、语法、31 项需求、32 个用例和 21 个固定版本，全部通过。git diff --check 通过，git diff --exit-code fd78e48 -- src tests .github/workflows pyproject.toml MANIFEST.in 退出 0。维护者另行授权本地提交，未授权推送。
