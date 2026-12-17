# P02-Q5 · p10 首次安装 C

2026-12-17 · 维护者已接受 [A 只读预检](p10-preflight.md)和 [B 测试文件创建](p10-file.md)。P00 已接受，P01 已关闭。P02 保持 **awaiting qualification**，协议 v1 和 ADR-0012 仍为候选，未进入 P03。

## 基线与精确材料

初始 `git status --short --branch --untracked-files=all` 仅有 `## main...origin/main`。HEAD 与 origin/main 均为 `9e46d5a6416e0c3f061cbec710434878c32ae9ff`。对照[托管复验](hosted-839083e.md)版本 `839083e18a087c396b56af5a3b63dc907f1ebf45`，生产源码、工作流与 pyproject.toml 无差异。没有重新触发 CI。

| 对象 | 长度 | SHA-256 |
|---|---:|---|
| [专用首次安装工具](first_install.py) | 7352 字节 | `2c776a62146df99cdd8076e0ba39b01d65017f87f618028a4d7f60dfdca861eb` |
| 完整远端命令 | 7391 字节 | `ba5f58c50fb4bb402a511da448a81f04adc8f95bb5d258a2fe2f20cbd0ada541` |
| p02.1 归档 | 34612 字节 | `8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad` |

本机以 `git show 839083e:<路径>` 核对 32 个 Python 源文件。用源码和既有 .venv/p02-wheel 环境分别调用 [bundle](../../../src/labmoor/execution/bundle.py) 的 build 和 archive，在内存中核实版本、长度、摘要及全部字节一致，未重新打包发行版。原 installation() 的 968 字节命令允许复用根目录，仅用于离线复核。

命令为固定前缀 `exec /usr/bin/python3.12 -I -S -B -c ` 加工具完整 ASCII 原文的 shlex.quote，保留末尾 LF。stdin 恰为 **34740 字节**，依次为与 B 一致的 A 身份绑定、B 回执中目录与文件两条身份记录组成的数组的绑定、上表归档原始字节。每个绑定为紧凑 ASCII JSON 数组的 SHA-256 小写十六进制 64 字节。B 两条记录各含设备、inode、UID 和含类型的模式。无分隔符、额外换行、路径参数或脚本。完整输入摘要仅留在控制端私有记录。仅本次 bounded 调用指定 request_limit=34740，默认 4096 不变。

## 授权与分派

- 操作者确认该固定根位于适用的节点本地存储，无既有 Runner 冲突及跨节点写入者。依据是本次明确确认，A 的 ext4 观测本身不足以判定。操作者确认有权使用原共用账户安装上表归档，批准指定位置和原 2 MiB 总预算，只有本控制端写入，其他使用者已协调不干预，没有站点禁令。操作者接受共享 UID 风险及非交互登录初始化仍未核实的风险。
- 在临时 Linux 目录验证后，操作者按上表工具、命令、输入构成、目标和模式明确批准一次安装及同连接核验，禁止执行。Python 和 PowerShell 分别从原始字节复算工具及命令长度和 SHA-256，核对固定单引号包裹和 shlex.split 往返结果。发送前复验版本、材料摘要、输入总长和私有操作绑定。
- 核对 Windows 令牌与原配置目录，按原别名静态导入并逐项匹配唯一 p10 库存。核对原普通账户、端点、凭据引用和文件标识、精确端点的三条已知主机公钥、完整信任绑定、原历史缓存与隔离状态。离线检查没有读取私钥内容。按原 A、B 记录重新核验两次操作的版本、结果和 B 创建清单，匹配原 B 操作绑定。C 绑定覆盖操作者、原目标、版本、A/B 记录摘要及精确工具、命令、输入摘要和长度。
- 本机 GetBestInterfaceEx 和活动路由表均指向原 EasyTier 网卡上的非默认直达路由。沿用 external-overlay，未启动受管组网。[系统 OpenSSH](../../../src/labmoor/transport.py) 仅按原端点调用 client_args，严格验钥、仅公钥、禁用代理、交互、转发、复用和信任更新。审计钩子限制进程数、命令行和环境。连接 5 秒，客户端 20 秒，零重试。

## 实机结果 · 安装已确认

2026-12-17 UTC 08:25:55.757 至 08:25:56.479，单调时钟测得传输调用 **721.270 ms**。分派和启动均为 **1 / 1 次 SSH**，退出码 0。调用 `transport.bounded([*client_args, command], request, timeout=20, request_limit=34740)`。远端实际输入 34740 字节。stdout 含末尾 LF 共 333 字节。仅在[本机校验器](install_receipt.py)确认一行至多 8192 字节的规范 ASCII JSON、ok=true、stage=complete 和完整一致的证据后确认安装。

| 顺序 | 同一连接取得的证据 |
|---|---|
| 变更前 | 完整归档长度和 SHA-256 符合。非 root 的实际和有效 UID 一致。原 UID、boot、规范 HOME 路径、设备和模式、系统 Python 3.12.3、真实 /usr/bin/python3.12 路径、解释器摘要和元数据均与 A 绑定相符。HOME 路径与已打开的目录身份一致 |
| B 的对象 | 写入前后分别按原设备、inode、属主和模式验证目录及脚本。仅用不跟随链接、禁止更新 atime 的只读描述符读取单硬链接 smoke.py，134 字节和原摘要均匹配。两次读取期间及前后比较的大小、ctime 和 mtime 未变 |
| 根 | 不跟随链接检查缺失后，通过 HOME 描述符排他 mkdir 创建 `$HOME/.labmoor-runner-v1`。首次取得的目录身份与打开的目录描述符匹配。目录 0700，原 UID，与 HOME 同设备 |
| 包 | 通过新根描述符以 O_CREAT、O_EXCL、O_NOFOLLOW 排他新建 `<上表归档 SHA-256>.pyz`，普通文件 0600，原 UID、同设备，单硬链接。初始长度 0，写入 34612 字节。新根、包及 B 的两个对象身份互异 |
| 同步与回读 | 归档、根、HOME 的 fsync 依次成功。另开只读描述符，验证名称和文件身份，回读 34612 字节，原始内容及 SHA-256 均匹配。复验文件及根目录元数据稳定，HOME 身份仍一致 |

安装工具仅创建上列两个对象，归档保持静置。两份文件的内容合计 34746 字节，不含文件系统开销。未重复 A 或 B，未启动 Runner、监督者或 smoke.py，未进行握手、作业、GPU、环境、其他主机、取消或清理操作。

原控制端在仓库外排他保存 C 记录，包含完整输入摘要、操作绑定、实际分派结果、根及归档的设备、inode、UID 和模式。同步回读后，另一次禁用网络、进程启动和写入的本地检查核对三份记录及其绑定，A、B 原记录未变。真实账户、主机地址、凭据、对象标识和原始响应不进入 Git。以后如获准清理，须先按私有清单核实对象。

## 本机验证

```powershell
wsl.exe --distribution Ubuntu-24.04 --exec /usr/bin/env -i PATH=/usr/bin:/bin LC_ALL=C.UTF-8 /usr/bin/python3.12 -I -S -B -m unittest discover -s tests -p test_gate_c_install.py -v
$python = (Resolve-Path '.venv/p00q-dev/Scripts/python.exe').Path
& $python -I -B -m pytest -q --tb=short -rs
& $python -I -B -m ruff check .
& $python -I -B -m ruff format --check .
& $python -I -B -m mypy --strict src
& $python -I -B -m mypy --strict --platform linux src
& $python -I -B -m labmoor validate examples/experiment.toml --json
git diff --exit-code 839083e -- src .github pyproject.toml
git diff --check
git diff --cached --check
```

- R02、R19、R23 · Q03、Q21、Q23 的安装前提。[Gate C 测试](../../../tests/test_gate_c_install.py)在本机 WSL1、Ubuntu 24.04 非 root 系统 Python 3.12 临时目录先通过 15 项。接入本机回执校验器后 16 项通过，1.017 秒。实际 /bin/sh 命令覆盖空格、单引号、Unicode、命令替换字符、固定包、两个绑定、短输入和超长输入、同内容换 inode、硬链接、已有兼容根、悬空链接、成功同步回读和再次创建拒绝。未执行包或脚本。
- R19、R20、R21 · 保留失败现场和区分未确认结果。本地注入 mkdir 竞争、归档链接、17 字节短写、根目录同步失败、回读损坏、增设硬链接及 B 权限漂移。核对报告、原对象及残留物，未自动回滚。合成正常回执通过，38 份异常答复被拒。Windows 用本地 Python 子进程验证 34740 字节模拟输入及摘要、默认限制和 34739 字节上限拒绝、第二次启动拦截。以上模拟均未连接主机。
- Windows 全量 445 项通过、33 项跳过、41 个子测试通过，19.59 秒。跳过 B 和 C 的 22 项 Linux 文件测试、9 项 Linux Runner 集成测试、管道和目录描述符各 1 项。Ruff 检查通过，130 个文件格式合规。两个严格类型目标各 32 个生产文件通过。示例清单返回 execution=not_submitted。[索引和文档脚本](../P01/gb-verification.md)核对 142 个文件、31 个需求、32 个用例和 21 个固定版本。Git 差异检查通过。

## 限制与交接

共享 UID 不能隔离使用者。mkdir 到首次取得目录身份之间仍有竞态，同账户进程也能事后改写包或记录。A 未保存 HOME inode，本次只对照 A 已有字段，并在本次操作内核对路径与描述符。未检查登录启动文件或独立测量配额、跨节点可见性、同目录替换和掉电耐久性。fsync 成功只记录本次系统调用结果。若回执丢失、无效或不完整，安装按未确认处理，禁止重装、覆盖或自动删除。

A、B、C 安装累计 **3 / 38 次 SSH**，余下 35 次为上限。下一步仅[申请独立生产握手](gates.md)。离线核对源码与原 wheel 的 bootstrap 命令均为 781 字节，hello 请求为 127 字节。获批后才可用原生产 CLI 单次核验 p02.1、包摘要、UID 和 boot。没有脱离会话的作业许可。R04–R07、R28 · Q04–Q08、Q27 仍缺实机证据。CPU 作业须先独立核实站点负责人许可、调度和登出政策，实际断开后的存活留到 D。

变更限 FILES.md、docs/status.md、docs/evidence/P02 下的 README.md、gates.md、first_install.py、install_receipt.py、本文和 tests/test_gate_c_install.py。生产代码、协议、工作流、A/B 原始证据及脚本样本保持不变。最终提交和 Git 状态见交接消息，未推送。
