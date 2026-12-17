# P02-Q4 · p10 测试文件创建 B

2026-12-17 · 维护者接受[预检 A](p10-preflight.md)，限定 B 为一次创建和同连接核验。P02 仍为 awaiting qualification，协议 v1 和 ADR-0012 未冻结。P00 已接受，P01 已关闭，未进入 P03。

## 源码与固定字节

起始 `git status --short --branch --untracked-files=all` 仅为 `## main...origin/main`。HEAD 和 origin/main 均为 `df556515725879660e2785fa34d3df91441c1c24`。生产源码、工作流和 pyproject.toml 与[托管受测版本 839083e](hosted-839083e.md)无差异。本次不重复托管调度或预检 A。

| 对象 | 长度 | SHA-256 |
|---|---:|---|
| [固定创建工具](create_smoke.py) | 5536 字节 | `3eec2a24ed40235baf19981b9541734d809d95a773ad15aff23e2cec8f2f9d88` |
| 完整远端命令 | 5575 字节 | `21bc310195979eae248539c7a976e63345e384b0ef9689237f9ae1ff45c669e6` |
| [原始 smoke.py 样本](gates.md) | 134 字节 | `fd655600a8de56840df9aeb69ee7bcab2ae9b33a88bbe6c26f9935392a8dc062` |

命令为 `exec /usr/bin/python3.12 -I -S -B -c ` 加创建工具完整 ASCII 原文的 shlex.quote，保留最后一个 LF。输入为 64 字节小写十六进制身份摘要紧接 134 字节原样本，合计 198 字节后关闭 stdin。样本取自受测基线的 gates.md，UTF-8、LF、含末行换行。工具不接受路径、任意内容、命令或脚本参数。

## 授权与分派前检查

维护者明确将本次小文件写入与部署和脱离会话的作业分开。操作者逐项确认共用账户下的合法写入权限、指定位置、操作期间没有其他用户或控制端干预、原 2 MiB 预算、没有已知的站点禁令，并承认 HOME 可能共享且这两个对象无归属冲突。依据是本次操作者确认。未独立核实站点政策、存储共享或登录启动配置，未将 A 的成功解释为启动过程没有副作用。

- 在授权的 df55651 工作树上准备上表工具，完整审查源码，先记录字节身份并通过本机 Linux 测试。分派前从 `git show df55651:docs/evidence/P02/gates.md` 提取样本与工作树逐字节比较，重新计算三组长度及 SHA-256。命令与固定前缀、原文单引号包裹的字节一致，shlex.split 往返一致。
- 核对本机 Windows 操作者令牌与原配置目录，静态导入原 SSH 别名并核对唯一 p10 库存、原账户、地址、端口、身份文件引用与文件标识、三条已知主机公钥、完整信任文件绑定和两种来源的隔离标记。比对 A 的私有证据及绑定，核对原用量、结果和两个目录缺失的历史观测。操作、操作者、A 记录、目标绑定和精确输入的本机摘要在分派时复核一致。
- Windows GetBestInterfaceEx 和活动路由表复核到原端点所选的 EasyTier 接口及非默认直达路由。未启动或控制组网。系统 OpenSSH 复用 [client_args 和 bounded](../../../src/labmoor/transport.py)，严格验钥、仅公钥、禁用转发、复用、交互和信任更新。审计钩子限定一个进程、精确命令行和允许的环境，连接 5 秒、客户端 20 秒。
- 远端重算身份摘要。字段依次为 UID、boot ID、规范 HOME、HOME 设备和模式、系统 Python 版本、真实解释器路径、可执行文件 SHA-256、设备、长度和模式，使用紧凑 ASCII JSON 数组的 SHA-256。实际和有效 UID 必须相同且非 root。A 未保存 HOME inode，本次核对 A 已有字段，并在 B 内核对打开的目录描述符与路径指向同一对象。

## 实机结果 · 仅创建两个对象

2026-12-17 UTC 08:08:04.937 至 08:08:05.398。单调时钟测得传输调用 **461.019 ms**，SSH **1 / 1 次**，重试 0，退出码 0。stdout 为一行含 LF 的 295 字节 ASCII JSON。核验 8192 字节上限、规范编码、字段类型及下列结果。退出码 0 仅表示工具返回了报告。必须同时有 ok=true、stage=complete 和完整一致的证据才算成功。

| 核验项 | 实际观察 |
|---|---|
| 写入前 | UID、boot、HOME、设备、模式、系统 Python 3.12.3 及解释器身份与 A 一致。Runner 根与测试目录均不存在 |
| 新建目录 | `$HOME/labmoor-qualification` 由排他 mkdir 创建。目录类型，0700，原 UID，与 HOME 同设备。无跟随打开并核对名称和描述符身份 |
| 新建文件 | 上述目录内 `smoke.py` 经目录描述符以 O_CREAT、O_EXCL、O_NOFOLLOW 新建。普通文件，0600，原 UID，同设备，硬链接数 1 |
| 内容与同步 | 写入 134 字节，文件、测试目录、HOME 的 fsync 依次返回成功。独立只读描述符复核同一文件，内容逐字节匹配，SHA-256 与上表一致，读回期间大小及变更时间稳定 |
| 收尾 | 再验目录及 HOME 身份，Runner 根仍缺失。仅保留本次新建的目录与脚本。没有报告部分写入或未确认的对象。未执行脚本，未安装或启动 Runner，未操作 GPU、其他主机或清理资源 |

原控制端在仓库外私有位置排他保存回执并同步回读。真实路径、账户和对象标识、主机密钥及操作绑定均不进入 Git。工具没有覆盖、回滚或删除路径。若工具报告失败须保留已确认创建的对象与完成的同步步骤。答复丢失或无效时按创建未确认处理，禁止重试或自行清理。

本次核验依赖协作使用者遵守约定。mkdir 与首次取得目录身份之间仍有竞态，同 UID 可以干预或随后修改对象。模式、摘要和回读不能提供人际隔离。同步调用成功仅是本次运行证据，无法证明断电持久性或配额。

## 本地测试与边界

```powershell
wsl.exe --distribution Ubuntu-24.04 --exec /usr/bin/env -i PATH=/usr/bin:/bin LC_ALL=C.UTF-8 /usr/bin/python3.12 -I -S -B -m unittest discover -s tests -p test_gate_b_file.py -v
$python = (Resolve-Path '.venv/p00q-dev/Scripts/python.exe').Path
& $python -I -B -m pytest -q --tb=short -rs
& $python -I -B -m ruff check .
& $python -I -B -m ruff format --check .
& $python -I -B -m mypy --strict src
& $python -I -B -m mypy --strict --platform linux src
& $python -I -B -m labmoor validate examples/experiment.toml --json
git diff --exit-code 839083e HEAD -- src .github pyproject.toml
git diff --check
git diff --cached --check
```

- R02、R19、R21、R23 · Q03、Q21、Q23。[Gate B 测试](../../../tests/test_gate_b_file.py)在本机 WSL1、Ubuntu 24.04、非 root 系统 Python 3.12 下两次均 9 项通过，最终 0.571 秒。仅操作私有临时目录。用实际 /bin/sh 执行固定工具，核对带空格、单引号与 Unicode 的 HOME、身份不符、输入漂移、真实同步回读、重复创建、既有 Runner 根及悬空链接拒绝。文件创建竞争、17 字节短写、目录同步和回读故障为本地注入，核对既有目标及部分结果未遭覆盖或删除。无 SSH 或样本执行。
- 首次 Windows 定向检查中，命令断言误用本机路径分隔符。测试改为 EXE.as_posix()，没有修改工具或命令。复验 4 项通过、8 项 Linux 专用跳过。独立本地模拟验证 198 字节输入、单次调用、正常及部分失败报告，拒绝 13 份异常响应。
- Windows 全量 443 通过、19 跳过、3 子测试通过，19.31 秒。跳过 8 项 Gate B Linux 文件测试、9 项 Linux Runner 测试和两项 Linux 管道或目录描述符测试。Ruff 检查通过，126 文件格式合规。两个严格类型目标各 32 个生产文件通过。清单返回 execution=not_submitted。[文档和索引检查](../P01/gb-verification.md)覆盖 138 个文件、31 个需求、32 个用例及 21 个固定版本。Git 差异检查通过。

## 下一门槛 · C 未获批

本次已用额外一次，整套方案的 SSH 上限为 38 次，A、B 各用 1 次。后续 36 次是规划上限，不构成许可。[安装申请 C](gates.md)仅涉及一次固定版本安装。离线复算 bundle.installation() 并逐字节对照原安装版生成的 p02.1 包，命令及包摘要均与原记录一致。未发送安装材料。

C 前仍须确认节点本地存储、跨节点可见性、排他创建、同目录替换、同步与配额，核实单控制端、无既有根冲突、部署位置和权限、普通用户短时 CPU 作业、调度与登出清理政策以及后续核查和自建对象清理权限。R04–R07、R28 · Q04–Q08、Q27 仍缺实机证据。握手、实际作业、取消、残留核查与清理分别另批。

改动限 FILES.md、docs/status.md、docs/evidence/P02 下的 README.md、gates.md、create_smoke.py、本文及 tests/test_gate_b_file.py。A 原始证据、生产实现、工作流及测试脚本字节保持不变。最终提交和工作树状态见交接消息，未推送。
