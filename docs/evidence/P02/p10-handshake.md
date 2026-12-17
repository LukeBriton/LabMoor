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

## 现场状态 · 等待本人操作

原操作者对本次 hello、共享 UID 协作条件和登录初始化风险的确认尚未收到。当前执行通道无法由操作者本人直接输入终端确认。未代填、未模拟终端、未启动 inspect。Q6 已用 **0 / 1 次 SSH**。未取得实际分派、耗时、退出码、响应、独立 UID/boot 比对结果或新增 hello 审计行。上述离线核对不能证明 Runner 已在 p10 启动。A、B、C 安装累计 **3 / 38 次**，余下 35 次是规划上限。

只在原控制端、原操作者同意上述条件后，用 PowerShell 7 执行以下入口一次。入口定位既有私有库存并保留核对用的证据。先核对本次入口 SHA-256，不向他人发送预览或终端内容。若已有调用标记或 CLI 已运行，直接使用留存结果，禁止重试。

```powershell
$entry = @(Get-ChildItem -Path "$HOME\*LabMoor*\state\handshake-P02-Q6-p10\inspect.ps1" -Force)
if ($entry.Count -ne 1) { throw 'Expected the original private Q6 entry' }
$expected = '2b070f9bee155dd54fd0ce9f3140604a3f88a8aa36050cdd30f25881afa86d80'
if ((Get-FileHash -LiteralPath $entry[0].FullName).Hash -ne $expected) { throw 'Entry changed' }
pwsh.exe -NoProfile -File $entry[0].FullName
```

入口内的唯一网络调用为 `& $lm --home $store runner inspect --host p10 --json`，不要再单独执行该命令。须看到 `Q6 local pre-dispatch audit active.` 和正确的生产预览后才能亲自确认。核验时在原控制端读取同目录 dispatch.json、transport.json、cli.json 和本机台账。若信息不完整，不推断连接结果。

握手尚未通过，未生成 Gate D 的真实计划或发起作业。[后续范围](gates.md)保留原脚本、45 秒时长和 10 次 SSH 上限。成功后再准备独立申请。D 提交前须明确站点许可、调度要求和共用账户协调。实际断开后存活由 D 验证。

## 本地验证与变更

```powershell
git diff --exit-code 839083e HEAD -- src .github pyproject.toml
$lm = (Resolve-Path '.venv/p02-wheel/Scripts/labmoor.exe').Path
& $lm runner bundle --json
$python = (Resolve-Path '.venv/p00q-dev/Scripts/python.exe').Path
& $python -I -B -m pytest -q --tb=short tests/test_gate_c_hello.py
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
- Windows 全量 448 项通过、33 项 Linux 专用测试跳过，另有 41 个子测试通过，用时 21.44 秒。两个严格类型目标各 32 个生产文件通过。示例清单返回 execution=not_submitted。Ruff 检查及格式通过。[索引与文档检查](../P01/gb-verification.md)核对 145 个文件、31 个需求、32 个用例和 21 个固定版本。Git 差异检查通过。
- 改动限 FILES.md、docs/status.md、docs/evidence/P02 下的 README.md、gates.md、hello_audit.py、本文和 tests/test_gate_c_hello.py。A/B/C 原始记录及生产实现不变。最终提交和状态见交接消息，未推送。
