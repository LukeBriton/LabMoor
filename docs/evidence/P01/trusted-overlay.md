# P01-N-T · 受信覆盖网单次资格记录 · 2026-12-16

**Windows 上一次受管 Gate B 端到端成功，提请维护者评审。** p10 的目标路由连续三次显示两跳且下一跳 IPv4 为空。一次严格验钥、公钥认证和只读系统巡检成功，清理已确认。五次系统路由快照间未发现差异。本次没有验证无人值守启动、长期稳定性、普通用户真实组网或其他目标。

起始 main 干净，HEAD 和本地 origin/main 均为 `96864b41e851c0304a737e29dca2811be6b10f9b`。本次实测使用本地修改后的源码。按路径排序，对 src/labmoor 下各 .py 文件名及字节 SHA-256 的二元列表计算 private.digest，结果为 `be14f26b13464f5e5deab8fdb4b09ac7385058351a7ee29cb255350915ae3cc4`。P00 和 [P01 Core](acceptance.md) 维持 accepted。仅 [ADR-0010](../../adr/0010-route-evidence.md) 的设计原则获部分接受。ADR-0008 仍为 proposed，ADR-0009 仍为 accepted in part。未进入 P02。

## 为什么不等待下一跳地址

[官方配置说明](https://www.easytier.cn/guide/network/configurations.html)允许无 IPv4、无 TUN 的纯转发节点。[共享节点集群说明](https://easytier.cn/guide/network/host-public-server.html)也允许省略虚拟 IPv4。固定版 [CLI 路由投影](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/easytier-cli.rs#L1742-L1782)先按 next_hop_peer_id 找到对应记录，找不到时跳过该行。一跳返回 DIRECT，间接路径取关联记录的可选地址，无地址时输出空串。有目标行且下一跳为空可以是正常状态。无法从这项投影判断地址将来是否会出现。本次没有另做延时诊断。

| 证据 | 适用范围和限制 |
|---|---|
| [RoutePeerInfo](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/proto/peer_rpc.proto#L22-L49) 与 [PeerManager](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/peers/peer_manager.rs#L233-L241) | 数字 Peer ID 在管理器创建时随机生成。下一跳 ID 只用于当前路由关系。实例 UUID、名称、可选地址和 Noise 静态公钥是分离的字段。前几项不能代替密钥认证 |
| [非详细 peer 视图](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/easytier-cli.rs#L1314-L1356) | 可见 ID、代价及隧道协议等信息。直邻与连接信息可以帮助会话内关联，无法单凭该视图将无地址目标下一跳唯一绑定到受信密钥 |
| [连接认证字段](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/peers/peer_conn.rs#L1554-L1567) | 可选握手结果含远端静态公钥、认证等级和身份类型，缺失时存在默认值。本次未验证这些字段。未来若需指定无地址中继，可另审同一会话内的目标下一跳 ID、直连记录、认证级别和预先核准公钥的一致性，换连接即失效 |

仅使用两种已有非详细查询。未读 [verbose NodeInfo](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/easytier-cli.rs#L1814-L1827)、未新增 RPC 客户端，未保留整表、原始响应、私有地址、身份、配置或审批摘要。

## 批准与实测

此前[首次会话](gate-b-operation.md)和[无转发诊断](route-diagnostics.md)许可已消费。此次私下提交新审核编号，关联源码、原始计划、网络、覆盖网信任、提升风险、系统巡检、实际 SSH 参数及截止时间。维护者分别确认以下三项。授权自确认至 2026-12-16 06:17:48 UTC，已消费，不可重用。

1. 外部路径未启用。独立 No-TUN 实例、动态地址、指北网络及原有 3 个 TCP 对端，明确省略 3 个配对 UDP。允许必要握手、加密、保活、控制通信及 trusted-overlay 一至两跳动态路由，接受中间节点身份和实际包路径限制。只批准 127.0.0.1 的 50222 至 p10 原 SSH 服务和独立 50223 管理 RPC。允许五次 Windows 观察及必要的私有逐项留存。
2. 当前 Windows 10 19045 AMD64 已提升操作员，令牌 1/1，显式 elevated-explicit。限定[已核验的发行组件](gate-b-resolution.md)、专用目录、强制退出和自有文件清理。接受高权限第三方程序、可写本地 RPC、原始套接字及额外通信风险。应用 ACL 不提供完整系统隔离。
3. 确认 p10 原账户、可信主机记录、身份引用和权限仍有效。独立批准一次系统巡检。系统 OpenSSH 使用原目标 HostKeyAlias、严格验钥和指定公钥认证，禁用 Agent。只发送 system=true、gpu=false、envs=[]。无 GPU、环境检查、实验或额外连接测试。

复核本地 p10 登记、选取的 SSH 条目及 A-G 历史信任摘要。历史摘要仅用于比较。核验私有目录 ACL、文件标识、重解析点、三件套完整散列、令牌、无已知实例、无锁和监听冲突。使用原指北 profile.toml，no-tun-paired-tcp 转换的 1522 字节计划与[已通过官方解析的计划](gate-b-operation.md)匹配。未更改原文件，未假定与 GUI 完全相同。没有扩展 UDP、P2P、打洞、发现、KCP 或 QUIC。

UTC 05:50:21.707711 开始，在独立审批后仅调用一次 [managed.refresh](../../../src/labmoor/managed.py)，external=absent。控制端审计钩子限制了本次创建子进程的命令行和次数。以下操作合计 6092 ms，含审计及收尾。

| 操作和预算 | 实际记录 |
|---|---|
| Core 与 CLI 各一次 --version，分别 2 秒 | 匹配 2.6.4-8428a89d。自建 Core 一次，持有自有进程句柄和受保护的临时配置。启动预算 30 秒、最多 30 组观察 |
| 非详细 JSON route list 和 port-forward list，含 SSH 前后各最多 32 次，每组共 2 秒 | 各 4 次。05:50:24.255862 为 local-pending，05:50:25.426910 就绪，05:50:25.615073 与 05:50:26.742589 分别在 SSH 前后复核。后三次 path_len=2，has_next_hop=false，direct_neighbor 未知，均符合本次策略。核验两项监听所属进程和唯一目标 TCP 映射 |
| 系统 SSH 连接 5 秒、本机等待 20 秒、远端 12 秒 | 1 次。05:50:26 收到通过完整校验的 Linux 系统记录，架构、CPU 和内存均有值，缺项 0。cached=false。未写直连缓存，无重试或切换 |
| 观察子进程异常退出收尾 2 秒，Core 强制退出等待 10 秒 | 仅结束自建 Core，退出已确认。已知实例和两个端口的 TCP 监听均为 0。独占目录和临时配置已清除，保留单次消费标记。组件和执行上下文复验通过 |

本次确认该路径可承载一次经严格验钥的 SSH。没有观察到路径长度变化，动态换路仅有合成测试。即使连续三次投影相同，也无法据此确认中继始终相同。首次失败时未记录跳数，不作反推。

## Windows 活动路由

沿用[五阶段采样及逐项比较](route-diagnostics.md)。启动前与稳定期各等待一秒。双栈快照按接口、前缀、下一跳、度量和协议来源等比较，忽略自然年龄和寿命变化。

| 阶段 | 2026-12-16 UTC | 相对上次新增 / 删除 / 变化 |
|---|---|---|
| baseline | 05:50:21.742939 | 起点 |
| prestart | 05:50:23.027640 | 0 / 0 / 0 |
| running | 05:50:25.431616 | 0 / 0 / 0 |
| cleaned | 05:50:26.795176 | 0 / 0 / 0 |
| stable | 05:50:27.796848 | 0 / 0 / 0 |

windows_review_required=false。没有具体下一跳地址或系统差异可留存，private_record_saved=false。未发出系统配置或路由修改命令。采样间变化仍可能漏检。[首次会话的系统路由差异](gate-b-operation.md)只有布尔记录，仍无法归因。不能用两次后续零差异排除历史影响。

如出现差异，按获批范围仅在受保护目录留存下一跳和逐项变动。基线至启动前的变化可能属于背景活动，运行时出现且清理后消失的变化可能为瞬态，稳定期仍在的变化须独立核对。默认路由、目标覆盖、接口、下一跳和度量影响须逐项评估。时序不能单独证明因果。SSH 前有差异即停止，事后差异或缺样进入复审，无法解释的实质变化阻止无条件通过。不自动恢复路由。

## 本地验证

[策略与审批规则](../../15-managed-connectivity.md)适用于资格专用入口。默认直达，原 via 模式不接受无地址中继。gate-b-v6 绑定路由策略，trusted-overlay-v1 附加独立信任许可，managed-inspection-v4 绑定该项确认和权限许可。拒绝从失败或未知状态切换到受管执行。无新增运行依赖。

| 范围 | 确定性回归 |
|---|---|
| R01、R02、R19 与 Q02、Q03 子集 | [test_managed](../../../tests/test_managed.py) 中 test_overlay_route_matrix、test_overlay_malformed、test_conflicting_policies 验证一跳、指定及未指定中继、空串、非法或重复记录、超长路径。test_overlay_grants 和 test_overlay_evidence_identity 验证跨策略、缺许可、请求、策略、本地身份和路由缺失 |
| R02、R19、R20 | test_controller 通过模拟进程和 CLI 验证两跳无地址、转直达再转有地址中继、超限、目标或映射变化、错误监听、SSH 前拒绝零连接和 SSH 后拒绝零重试。保留严格验钥、令牌、过期、DLL 替换和退出失败测试 |
| R21 与 Q30 子集 | test_system_route_review_before_or_after_ssh、test_route_only_and_rejection 和 [test_winroutes](../../../tests/test_winroutes.py) 验证分阶段差异、先停后审、脱敏和私有留存。仅覆盖受管会话范围 |

本地 Windows 10，Python 3.13.7、pytest 9.2.0、Ruff 0.17.7、mypy 2.4.1、build 1.6.1、setuptools 84.2.1、wheel 0.48.0、pip 25.2。实际组网前用 p01-t 目录完成全套检查。更新 README 后用 p01-t-final 目录再做一次完整工程验证，未再次组网。以下为最后一轮主要命令。

```powershell
$dev='.\.venv\p00q-dev\Scripts\python.exe'
$clean='.\.venv\p01-t-final-wheel\Scripts\python.exe'
$env:PIP_CONFIG_FILE='nul'
& $dev -I -B -VV
& $dev -I -B -c "import platform; print(platform.system(), platform.release(), platform.version(), platform.machine())"
& $dev -I -B -m pip --isolated --disable-pip-version-check list --format=freeze
& $dev -I -B -m pip --isolated --disable-pip-version-check check
& $dev -I -B -m pytest -q -rs
& $dev -I -B -m ruff check .
& $dev -I -B -m ruff format --check .
& $dev -I -B -m mypy --strict src
& $dev -I -B -m mypy --strict --platform linux src
& $dev -I -B -m labmoor validate examples/experiment.toml --json
& $dev -I -B -m venv .venv\p01-t-final-wheel
& $dev -I -B -m build --no-isolation --outdir .venv\p01-t-final-dist
New-Item -ItemType Directory -Path .venv\p01-t-final-unpack | Out-Null
& $dev -I -B -m tarfile -e .venv\p01-t-final-dist\labmoor-0.1.0.dev0.tar.gz .venv\p01-t-final-unpack --filter data
Get-FileHash -Algorithm SHA256 -Path .venv\p01-t-final-dist\* | Format-List Hash,Path
& $clean -I -B -m pip --isolated --disable-pip-version-check install --no-index .venv\p01-t-final-dist\labmoor-0.1.0.dev0-py3-none-any.whl
& $clean -I -B -m pip --isolated --disable-pip-version-check check
& $clean -I -B -m pip --isolated --disable-pip-version-check list --format=freeze
```

解包验证、安装后测试与文档检查使用 [gb-verification 的内嵌脚本](gb-verification.md)，目录前缀改用 p01-t-final，解释器加 -B，解包 pytest 增加 -rs。源码和解包各 330 通过、3 子测试通过、0 失败，Windows 各跳过 Linux 管道选择器及目录描述符两项。94 文件格式、Ruff、两种目标的严格 mypy（20 源文件）、清单与 pip check 均通过。解包 19 个已加载模块来源和四个示例通过。干净环境仅含 pip 和 LabMoor，安装入口、机器可读错误、合成缓存、离线计划及两个端口的合成 ssh -G 检查通过。Linux 仅静态检查。

| 最终产物 | SHA-256 |
|---|---|
| wheel | `bdce13ddc5e91a710676a5cd4fc4372f1ba75d8f432b099db494bf56fb70343a` |
| sdist | `2744791738521d4340912c3df6f0631ef6c3d6b44756f6d7004ed3e8b0a38538` |

## 待评审和后续工作

- 维护者可单独评审本次 Windows 已提升控制端、固定三件套、选定网络、p10 系统只读会话。保留首次 Windows 差异未决项。普通用户真实会话、其他版本及重复操作仍缺证据。当前没有新操作许可。
- [托管矩阵](../../../.github/workflows/ci.yml)未调度。当前已推送基线不含本次修改。另批提交与推送后，在 LukeBriton/LabMoor 核对 main 最新完整 SHA。获准后在 Actions 的 Local scaffold checks 选择 Run workflow 和 main 一次。核实 head_sha 与检出 SHA。保存 Ubuntu 和 Windows 各 Python 3.11、3.13 的作业链接、依赖、pytest 和跳过项、Ruff、mypy、清单结果，确认两项 Linux 专用测试在 Ubuntu 实跑。无需修改触发器或重跑旧基线。
- **最小后续提案**。另审私有主机记录与提供方的显式关联，只保存受保护的本地引用、可撤销的许可范围、期限和版本。组件、配置、信任、账户、权限、监听或策略变更使许可失效。导入和普通离线读取不得授权联网。保留每次独立的提升风险确认和单次消费机制。
- 在另批验证并发拒绝、连续两次独立授权、到期、撤销、中断、残留和端口冲突后，才考虑让 `labmoor doctor --host HOST --refresh` 使用同一单次入口。优先明确就绪的已批准外部路径，未知或失败即停，不试探、不回退。受管结果独立存储，绑定目标信任、提供方、策略、计划、检查范围、UTC、有效期、清理和系统审计状态。身份异常隔离旧值，未确认清理不得作为可复用成功。无需常驻进程。本轮未实现该集成。

## Git 交接

文件索引、文档相对链接、语法和矩阵检查通过，共 106 个文件、31 项需求、32 项用例和 21 个原始固定版本。`git diff --check` 与 `git diff --cached --exit-code` 通过。未暂存、提交、推送或发布。以下为 `git status --short --branch --untracked-files=all`。

```text
## main...origin/main
 M FILES.md
 M README.md
 M docs/05-roadmap.md
 M docs/15-managed-connectivity.md
 M docs/adr/0010-route-evidence.md
 M docs/adr/README.md
 M docs/status.md
 M src/labmoor/managed.py
 M src/labmoor/observer.py
 M src/labmoor/routes.py
 M tests/test_managed.py
?? docs/evidence/P01/trusted-overlay.md
```

建议提交顺序为 `feat(network): gate bounded trusted-overlay routing on explicit approval`（含测试）和 `docs(p01-n): record scoped route decision and managed Gate B evidence`。
