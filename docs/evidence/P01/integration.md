# P01-N-I · 本地集成及操作申请 · 2026-12-16

**in progress**。维护者已接受 [Gate B 的限定会话](trusted-overlay.md)，详见 [ADR-0008](../../adr/0008-managed-easytier.md)。ADR-0008、0009、0010 均部分接受。保留[首次真实会话未解释的 Windows 路由差异](gate-b-operation.md)。P00 和 [P01 Core](acceptance.md) 验收不变。新 CLI 及存储见 [ADR-0011 提案](../../adr/0011-managed-integration.md)和[操作指南](../../15-managed-connectivity.md)。未进入 P02。

起始 main 干净，HEAD 和本地 origin/main 都是 `8f2ae2ec5735faa936d022b86c413c7815cf95af`。最近三次提交作者 Montagnard，已有尾注 `Assisted-by: Codex:GPT-6.3 Astra`。本轮仅本地实现、文档和合成测试。未使用真实主机或私有网络配置，未运行 EasyTier、入网、连接 SSH、提升权限或修改系统。未暂存、提交、推送或调度 Actions。未新增依赖。

## 证据映射

| 需求及用例子集 | 实现与实际测试 |
|---|---|
| R01、R02、R19、R20，Q01–Q03 | [provider](../../../src/labmoor/provider.py) 和 [operation](../../../src/labmoor/operation.py)。[test_provider](../../../tests/test_provider.py) 的 test_registration_is_offline、test_replacement、test_expire_and_revoke、test_cross_host_and_policy_replay、test_approval_requires_operator、test_no_redirected_consent 覆盖单机选择、显式策略、版本、私有引用、替换、跨范围、终端及失效。未使用真实令牌或 ACL |
| R02、R03、R25 | test_repeated_cli_and_provenance、test_ordinary_direct_details_and_freshness、test_failures。模拟两个独立消费、两次启动及清理、严格 HostKeyAlias、固定公钥认证、系统或 GPU v2、可选详情、NVML 故障及重复 UUID。沿用 [P01 校验](../../../src/labmoor/observations.py)，不授予环境访问 |
| R03、R21，Q30 子集 | [独立缓存](../../../src/labmoor/managed_cache.py)。test_backup_quarantine_and_provider_switch、test_one_gpu_source_per_view、test_forced_exit_blocks_restore 覆盖恢复与身份隔离、禁止双计、复审期间隐藏备份。按来源读取，无统一资源汇总 |
| R19、R20、R21 | test_revoke_during_confirmation、test_two_controllers、test_residual_and_competing_writer、test_failures、test_interrupt_reaps_owned_local_child。覆盖竞争、外部实例、端口、启动、SSH、强制中断、清理、缺样和变化。受控本地 Python 子进程验证中断收尾，Core 及 SSH 会话均为模拟。保留 [test_managed](../../../tests/test_managed.py)、[test_observer](../../../tests/test_observer.py) 和 [test_winroutes](../../../tests/test_winroutes.py) 的过期证据、归属、路由及故障回归 |

首次回归发现普通权限直达的历史 GPU 测试受新增限制影响。保留原内部资格用例，同时对生产入口强制独立范围绑定。首次新增测试中模拟拒绝状态未复位，已修正。修正类型检查后再次检查两个目标。以下为最终结果。

## 本地工程

Windows 10 19045 AMD64，Python 3.13.7，pytest 9.2.0，Ruff 0.17.7，mypy 2.4.1，build 1.6.1，setuptools 84.2.1，wheel 0.48.0，pip 25.2。按名称排序，将 src/labmoor 每个 .py 的文件名与字节 SHA-256 二元列表传入 private.digest，结果 `8b131af7b5c7e533658c84d6ac3386c0bb2a2a5957b2b7ae9485b452f2e25848`。

```powershell
$dev='.\.venv\p00q-dev\Scripts\python.exe'
$clean='.\.venv\p01-ni-wheel\Scripts\python.exe'
$env:PIP_CONFIG_FILE='nul'
& $dev -I -B -VV
& $dev -I -B -m pip --isolated --disable-pip-version-check list --format=freeze
& $dev -I -B -m pip --isolated --disable-pip-version-check check
& $dev -I -B -m pytest -q --tb=short -rs
& $dev -I -B -m ruff check .
& $dev -I -B -m ruff format --check .
& $dev -I -B -m mypy --strict src
& $dev -I -B -m mypy --strict --platform linux src
& $dev -I -B -m labmoor validate examples/experiment.toml --json
& $dev -I -B -m venv .venv\p01-ni-wheel
& $dev -I -B -m build --no-isolation --outdir .venv\p01-ni-dist
New-Item -ItemType Directory -Path .venv\p01-ni-unpack
& $dev -I -B -m tarfile -e .venv\p01-ni-dist\labmoor-0.1.0.dev0.tar.gz .venv\p01-ni-unpack --filter data
Get-FileHash -Algorithm SHA256 -Path .venv\p01-ni-dist\*
& $clean -I -B -m pip --isolated --disable-pip-version-check install --no-index .venv\p01-ni-dist\labmoor-0.1.0.dev0-py3-none-any.whl
& $clean -I -B -m pip --isolated --disable-pip-version-check check
& $clean -I -B -m pip --isolated --disable-pip-version-check list --format=freeze
```

- 源码与解包各 370 passed、3 subtests passed、2 skipped，0 失败。Windows 跳过 tests/test_gpu.py:140 的 Linux 管道选择器和 tests/test_inspection.py:210 的 Linux 目录描述符。Ruff 与 100 文件格式、两项目标的 23 源文件 strict mypy、清单和两环境 pip check 通过。Linux 只做静态检查。
- 使用 [gb-verification](gb-verification.md) 的解包、前两段安装检查和文档脚本，目录使用 p01-ni，解释器加 -B，解包 pytest 增加 -rs。核对 22 个已加载模块来自解包源，源文件、测试、4 个示例逐字节一致。干净环境仅含 LabMoor 和 pip。安装入口、版本、帮助、Unicode、清单、JSON 错误、离线 GPU 缓存、备份恢复和合成计划通过。额外验证四个新命令帮助、未登记状态和拒绝批量受管。未重做系统 SSH 调查。
- 以开发解释器将干净 wheel 的 Lib/site-packages 插入 sys.path 首位并预载 labmoor，pytest.main 使用 tests/test_provider.py -q -rs，40 passed。核实 22 个模块均来自安装目录，全部源文件字节一致。未向干净环境添加测试依赖。

| 本地产物 | SHA-256 |
|---|---|
| wheel | `95703eba986b4b05c0b3daa91e89d50aafd038e009691586d14142898bc4e377` |
| sdist | `3a6e60081eaac446289f66bd25d42faf2cf06239f109195c2c07c8fa49265ebc` |

## 待批的一份 p10 实测申请

**本记录不构成许可。** 请求仅针对上列受检源码、既有 Windows 10 x64 控制端和原 p10。实测前私下核对安装来源、操作者及令牌、现有库存、原目标端口对应的 HostKeyAlias、信任文件与公钥身份引用、[固定三件套](gate-b-resolution.md)及指北原 TOML。对照已通过解析的 1522 字节计划，使用 no-tun-paired-tcp 原三项 TCP 和省略三项配对 UDP。按[登记步骤](../../15-managed-connectivity.md)使用原路径并选 --retain-differences。任何变化先停。不得把本申请或原 Gate B 消费标记用作批准。

1. 请求一次纯本地撤销演练。另发独立待用许可，network revoke 后查 network provider，应显示 APPROVAL_REVOKED。无刷新、无子进程。该许可不得用于以下任何会话。
2. 会话 1 另批网络、trusted-overlay、已提升本机风险及 system=true、gpu=false、envs=[]。通过 network approve --host p10 --valid-for 600 和 doctor --host p10 --refresh --via managed --json。成功后立即用 doctor --host p10 --cached --via managed --json 复查来源、范围、UTC、清理和审计，确认无剩余锁及资源、旧许可已消费。任何异常停止。
3. 会话 2 仅在上一步检查通过且另获全套批准后执行。重新生成 ID 与 600 秒窗口，network approve --host p10 --gpu --valid-for 600，运行同一刷新及离线核对。只增加 P01 GPU v2 固定只读范围，无 --gpu-details、环境、负载或分配。逐卡核验，工具或基础设施故障单列，不能宣称受管 GPU 成功。

每次请求独立明确批准 UTC 起止、外部实例缺席、一个自有 No-TUN Core、动态地址、已知 TCP 对端及必要握手、控制通信和受信覆盖网一至两跳动态选路，接受无地址中继、路径无法逐包强制、可写 RPC、原始套接字、供应链及高权限风险。只开回环 50222 到原目标 SSH 与 50223 管理端口。Core、CLI 各一次 --version 各限 2 秒，启动 30 秒最多 30 组，非详细路由及转发查询含前后各最多 32 次，每组 2 秒。一次严格验钥公钥 SSH，连接 5 秒、本机等待 20 秒、远端 12 秒。观察器异常退出等待 2 秒，自有 Core 句柄强制退出等待 10 秒。五阶段 Windows 观察及获准的私有差异留存，确认监听、临时配置及进程清理。禁止重试、换路、提权操作和系统变更。终端确认与私有目录依赖可信同机用户，不能隔离管理员。残留、缺样或变化按指南保留现场，人工核验及处置另批，无自动崩溃恢复。

## 托管与停止条件

[Local scaffold checks](../../../.github/workflows/ci.yml) 仅 workflow_dispatch。git rev-parse HEAD:.github/workflows/ci.yml 和 git hash-object 均为 `880faee435ebfa0502cdc0f3ce9853e0034b1cc9`，这是工作流文件 Git blob。当前没有包含本次集成的提交、工作流运行 SHA、作业链接或跳过报告。旧 Core 矩阵不适用。

| 作业 | Python 3.11 | Python 3.13 |
|---|---|---|
| windows-latest | 未调度 | 未调度 |
| ubuntu-latest | 未调度 | 未调度 |

另获提交、推送及调度许可后，在 LukeBriton/LabMoor 核对最终 main 完整 SHA，手工运行一次。核对 head_sha、检出 SHA 和工作流版本，逐项记录链接、环境、pytest 及跳过、Ruff、mypy、清单。两项 Linux 专用测试应在 Ubuntu 实跑。若发现实质缺陷，仅修复相关项并保留回归。停止在实测授权门槛，集成暂不具备 review-ready 条件。

## Git 交接

文件索引、相对链接、语法、31 项需求、32 个用例和 21 个固定版本检查通过，共 112 个文件。git diff --check 及 git diff --cached --exit-code 均退出 0。

`git status --short --branch --untracked-files=all` 兼作变更清单。

```text
## main...origin/main
 M FILES.md
 M README.md
 M docs/04-security.md
 M docs/05-roadmap.md
 M docs/14-host-inspection.md
 M docs/15-managed-connectivity.md
 M docs/adr/0008-managed-easytier.md
 M docs/adr/0009-managed-windows-policy.md
 M docs/adr/0010-route-evidence.md
 M docs/adr/README.md
 M docs/status.md
 M src/labmoor/cli.py
 M src/labmoor/commands.py
 M src/labmoor/managed.py
 M src/labmoor/observer.py
 M src/labmoor/route_audit.py
 M src/labmoor/state.py
 M src/labmoor/transport.py
?? docs/adr/0011-managed-integration.md
?? docs/evidence/P01/integration.md
?? src/labmoor/managed_cache.py
?? src/labmoor/operation.py
?? src/labmoor/provider.py
?? tests/test_provider.py
```

建议提交顺序为 `feat(network): integrate one-shot managed doctor and isolated observations`（含回归）与 `docs(p01-n): record scoped Gate B acceptance and integration gate`。
