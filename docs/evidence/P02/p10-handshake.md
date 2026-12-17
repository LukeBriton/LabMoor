# P02-Q6 · p10 生产 Runner 握手

2026-12-17。维护者接受 [C 首次安装](p10-install.md)。P00 保持 accepted，P01 已关闭，P02 保持 **awaiting qualification**。协议 v1 和 ADR-0012 仍为候选，未进入 P03。

## 原控制端的离线核对

初始 `git status --short --branch --untracked-files=all` 仅为 `## main...origin/main`。HEAD 与 origin/main 均为 `7cf74d93014a9e363acf58b79710ef83648f6a67`。对照[托管受测版本](hosted-839083e.md) `839083e18a087c396b56af5a3b63dc907f1ebf45`，生产源码、工作流和 pyproject.toml 未变。没有重复托管 CI、构建或安装。

| 核对对象 | 结果与 SHA-256 |
|---|---|
| 原 wheel | 0.1.0.dev0，`586205e2086a41f0b8d0dd4d07fe7949ff448ed87347471b5144f0a9454f4f45` |
| 源码 | `git show 839083e:<路径>`、工作树、原 wheel 内和原安装目录的 32 个 Python 模块逐字节相同。[原排序与摘要算法](verification.md)得到 `4db548c4b031489ad4837d524e62f7f7c1c7f9a6dbae89994bb82fdadbfb6c21` |
| 已安装的 labmoor.exe | 与发行包安装记录 RECORD 一致，`52c683f482dacfe7ec31af170526392028032d66bd79e84f598fdaad7c9674b1`。核验进程加载的 LabMoor 模块均来自原安装目录 |
| Runner | 原安装版离线生成的 p02.1 共 34612 字节，`8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad`，与 C 实机回读一致。离线不推断远端此刻仍未变化 |
| [生产启动命令](../../../src/labmoor/execution/bundle.py) | 781 字节，`cf8c8b963b704c171aa8e7ad0cebe215778b2cd0c971216d02cc563f1d4d6e79`。核对 shlex.split 的固定参数和包摘要 |
| [协议向量](../../../src/labmoor/execution/codec.py) | 新 UUIDv4、operation=hello、空对象 payload，协议及 schema 版本 1，127 字节含 LF。离线验证帧未发送。生产控制器在交互确认后生成自己的请求 ID |

1. 以原 Windows 令牌和用户目录核对唯一 p10 库存，重新静态导入 SSH 别名。核对原共用普通账户、端点、凭据引用和文件身份、精确端点三条已知主机公钥、完整信任文件摘要、原历史绑定、两种来源的隔离状态及执行绑定。未读取私钥内容。
2. 复核 [A](p10-preflight.md)、[B](p10-file.md)、[C](p10-install.md) 仓库外私有记录的规范字节、版本、分派和结果，复算 B 和 C 的精确输入及操作绑定。核验原 UID、boot、HOME、系统解释器、两个位置的已创建对象身份及归档回读证据。保留操作者确认的节点本地存储、单控制端和共享 UID 协作条件。未复做三次操作。
3. GetBestInterfaceEx 和活动路由表均确认原端点使用已就绪 EasyTier 接口的非默认直达路由。未启动受管组网。核验身份和路由时以本机审计钩子拒绝子进程、网络与写入。原执行台账基线为 p10 的 hello 审计 0、Run 0、计划 0。

## 交互与证据边界

Q6 仅允许原操作者在真实终端审阅并确认一次生产握手。沿用原私有库存、普通账户、端点、凭据引用和 external-overlay。系统 OpenSSH 严格验钥，禁用转发、代理、复用和信任更新。连接 5 秒，客户端 20 秒，至多一次 SSH，无重试。仅允许短暂启动已装包处理 hello。不得提交程序、创建 Attempt、启动监督者、重装、执行脚本、运行 GPU 作业、取消或清理。

生产 [inspect](../../../src/labmoor/execution/controller.py) 要求本人在原 stdin 和 stderr 终端核对预览，按提示键入 `INSPECT p10`。通过后在本机 SQLite 记录操作者、p10、hello 和绑定，再生成请求。该审计行只能证明本机确认步骤已通过。程序校验答复请求 ID、操作、协议、错误、版本及摘要，对 UID 和 boot 只检查范围与格式。

原控制端在仓库外排他准备了一次性 PowerShell 入口。它先复验材料、私有绑定、零次基线和路径，再排他创建本地调用标记，仅收集 CLI 的 JSON stdout、退出码和时间。终端输入与确认提示直接交给操作者。仅对该 CLI 进程，通过私有目录的 sitecustomize 副本加载[本机审计代码](hello_audit.py)，不修改 wheel、协议、确认函数、解释器安装或传输代码。此目录不进入 SSH 子进程环境。

- 在 subprocess.Popen 事件发生时检查实际 [bounded](../../../src/labmoor/transport.py) 调用者、原目标完整 argv 摘要、命令字节、系统客户端参数、子进程环境、时限和待发帧，限制一次分派。只在该阶段记录请求 ID、长度及摘要，不读取确认输入。
- 在传输返回时记录退出码、原始答复长度和摘要。单调时钟计时从分派前至 bounded 返回，另记含人工确认的 CLI 总时长。只有生产 CLI 和 SSH 都退出 0、审计行匹配、原操作和请求 ID 对应的规范成功帧与实收字节摘要相同，以及私下逐值比对 UID 和 boot 通过时，才可确认握手。
- 控制端保留真实标识和值。已接受的 B、C 操作绑定均含 A 的身份，核对时以 A 原 UID 和 boot 为准，另查 B、C 目录与文件属主。失败、证据缺失或不一致时停止并保留现场，禁止补连。共享 UID 仍无人员隔离，登录初始化的副作用未经独立核实。

## 实机结果 · 一次握手成功，授权已用

离线准备提交为 `faa9ced852ad47ee33c4b7a3a07cab898d4323b9`。恢复时工作树干净，`## main...origin/main [ahead 1]`，origin/main 仍是上方基线。首次提交后，私有入口的一处重复版本检查仍要求 HEAD 停在原基线，离线复验拦截，未调用 inspect。修正后对照初始版本、提交父节点和七个允许变更的文件，重新通过生产源码、原安装版、私有记录、信任和路由检查。

原控制端打开真实可见的 PowerShell 窗口。窗口明示本次确认仅同意一次 p10 hello，沿用共享 UID、节点本地存储和不干预约定，接受非交互登录初始化仍未核实的风险。生产 CLI 显示实际预览，原终端完成 `INSPECT p10` 交互确认。未代填、模拟终端或修改确认逻辑。窗口内唯一联网命令为 `& $lm --home $store runner inspect --host p10 --json`。入口、确认提示和本机审计可以核对确认流程，不能独立鉴别键入者的自然人身份。

| 2026-12-17 UTC | 观察结果 |
|---|---|
| 12:41:30.133 至 12:41:46.236 | 原安装版 CLI 退出 0，含交互等待的单调计时 16099.721 ms |
| 12:41:45 | SQLite 新增且仅新增一条 p10 的 hello 审计。操作者与原 Windows 令牌匹配，outcome 与复算的生产绑定及 A 的记录相同。此时计划和 Run 均为 0 |
| 12:41:45.433 | 创建客户端前，检查生产调用者、原 p10 完整参数、严格验钥、允许的环境及上表 781 字节命令。唯一请求为新 UUIDv4 的规范 v1 hello，空载荷，含 LF 实测 127 字节 |
| 12:41:45.434 至 12:41:46.209 | 系统 SSH **1 / 1 次**，零重试，退出 0。单调时钟计得 774976700 ns，约 **774.977 ms**。实收一帧 290 字节 |

生产 bootstrap 校验已装包后短暂启动 Runner。[运行时](../../../src/labmoor/execution/runtime.py)复算归档摘要并仅处理 hello。响应版本 p02.1、摘要与上表完全一致。生产解析验证了请求 ID、操作、协议版本及 error=null。另在本机依据实际请求 ID 和私有预期值独立重建规范请求与成功响应，两者的长度和 SHA-256 均与分派及返回时记录相符。真实 ID、帧摘要、原始 CLI 输出和可复用绑定仅留在私有目录。

返回 UID 为有效非 root 整数，与 A 的 UID 以及 B、C 共四个已记录对象的属主逐值相同。返回 boot 是有效非零 UUID，与 A 原值相同，B、C 私有绑定均已按 A 的原值重验。未追加远端文件探查。此次证明原归档能处理握手，未验证断开后存活。未重装、运行 smoke.py、提交作业、创建远端 Attempt、启动监督者、操作其他主机、取消或清理。没有追加 SSH。

## D 的实际离线预览 · 未提交

先核对已保存的握手回执及原台账。按 A 的私有身份和 B 的原脚本生成控制端私有 TOML，原远端脚本未改写。用既有 wheel 的 `labmoor.cli.main(["--home", str(root), "plan", str(file), "--json"])` 运行生产 plan，审计钩子禁止网络和子进程。退出 0。核对实际计划与 [controller.proposal](../../../src/labmoor/execution/controller.py) 重算结果、规范计划摘要及 SQLite 记录的完整字节。私下保存声明、预览、计划 ID 和摘要。台账新增 1 条 preview、1 份计划，仍为 **0 个 Run**，未调用 apply。

| 实际预览项 | 脱敏值 |
|---|---|
| 时间 | 2026-12-17 UTC 12:48:51 生成，12:53:51 到期，300 秒。此份仅作证据，无提交授权 |
| 目标与入口 | p10，external-overlay，existing，snapshot=null。UID、执行绑定和操作者匹配。A 核验的 /usr/bin/python3.12（3.12.3）及其原始 SHA-256。B 的 134 字节 smoke.py，摘要 `fd655600a8de56840df9aeb69ee7bcab2ae9b33a88bbe6c26f9935392a8dc062`，cwd 为脚本所在目录 |
| 启动与环境 | 原解释器加 `-I -S -B -u`、原绝对入口和唯一参数 `disconnect`。PATH=/usr/bin:/bin，LC_ALL=C.UTF-8，CUDA_VISIBLE_DEVICES 为空，OMP_NUM_THREADS=1 |
| 限制 | 原样本睡眠 45 秒。运行上限 90 秒，TERM 后宽限 3 秒，允许按契约升级 KILL，双流各 4096 字节。无 GPU 预留。提交动作自身最多 2 次 SSH，后续校对和日志另计 |

累计 **4 / 38 次 SSH**，余下 34 次仅为上限。[D 独立申请及计时步骤](gates.md)最多 10 次。尚缺普通用户短时脱离会话的作业许可与调度政策确认。断开后的存活是 D 的实测目标。实际申请时必须核对原输入和使用有效计划。计划过期而从未提交时可按原声明重新预览，禁止借新计划重投结果不明的作业。R04–R07、R28 · Q04–Q08、Q27 仍缺实机证据。

## 本地验证与变更

```powershell
git diff --exit-code 839083e HEAD -- src .github pyproject.toml
$lm = (Resolve-Path '.venv/p02-wheel/Scripts/labmoor.exe').Path
& $lm runner bundle --json
$python = (Resolve-Path '.venv/p00q-dev/Scripts/python.exe').Path
& $python -I -B -m pytest -q --tb=short tests/test_gate_c_hello.py
& $python -I -B -m pytest -q --tb=short tests/test_gate_c_hello.py tests/test_gate_c_install.py tests/test_gate_b_file.py tests/test_execution.py -k 'GateBytes or GateCBytes or HelloEvidence or qualification_script_bytes or preflight_request_bytes or vectors_and_fixed_command or cli_offline_and_repeated_apply or changed_approval_and_noninteractive or expiry_while_operator_is_reviewing or frame_strict_version or terminal_replay_gap_stale_and_conflict'
& $python -I -B -m pytest -q --tb=short -rs
& $python -I -B -m mypy --strict src
& $python -I -B -m mypy --strict --platform linux src
& $python -I -B -m labmoor validate examples/experiment.toml --json
& $python -I -B -m ruff check .
& $python -I -B -m ruff format --check .
git diff --check
git diff --cached --check
```

- R02、R19、R20、R21、R23 · Q03、Q21、Q23 的握手前提。[离线测试](../../../tests/test_gate_c_hello.py) 3 项通过，覆盖固定命令、环境、请求格式、标识、错误答复、非零退出码及格式有效但与原值不同的 UID 和 boot。另用本地 Python 管道子进程验证计时、返回长度及摘要。实际安装版的 runner bundle 加载审计模块后仍返回原版本和摘要。测试不调用 inspect 或 SSH。
- 握手与离线计划生成后，Windows 定向复验 20 项和 38 个子测试通过，80 项未选，用时 1.06 秒。覆盖 A/B/C 固定字节、hello 请求与响应、确认变更及过期、计划与重放。仅复用已获取的实机证据。
- Windows 全量 448 项通过、33 项 Linux 专用测试跳过，另有 41 个子测试通过，用时 21.44 秒。两个严格类型目标各 32 个生产文件通过。示例清单返回 execution=not_submitted。Ruff 检查及格式通过。[索引与文档检查](../P01/gb-verification.md)核对 145 个文件、31 个需求、32 个用例和 21 个固定版本。Git 差异检查通过。
- 改动限 FILES.md、docs/status.md、docs/evidence/P02 下的 README.md、gates.md、hello_audit.py、本文和 tests/test_gate_c_hello.py。A/B/C 原始记录及生产实现不变。最终提交和状态见交接消息，未推送。
