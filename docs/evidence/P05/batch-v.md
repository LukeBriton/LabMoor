# P05-D · Batch V 放置修订资格记录

## 基线与范围

启动时 `git status --short --branch --untracked-files=all` 仅 `## main...origin/main`。本地 HEAD、跟踪 origin/main、`git ls-remote --exit-code origin refs/heads/main` 一致为 `ae580b6f79113c894bb8392519e8ac5a62c88ead`。首笔 `cf83cd208e01b6d616ffd0e6d14ce1c404554742` 单独记录 [P05-C 限定裁决](acceptance-c.md)。保留原现场首次 accepted、START_UNVERIFIED、停止及补批后原 Attempt 校对。下述故障只在本地注入。

## 缺口与选择

| 能力 | 审查基线 | 本批结果与边界 |
|---|---|---|
| 多机与许可 | 已有。spec.inputs 绑定声明，spec.observations 分别复查各直接库存和许可。authority 仅给所选节点生产 CPU 能力 | 复用同一流程，三份临时 P01 库存与独立信任、凭据引用和缓存。撤除一份许可、隔离另一份后只剩第三份。已入队项不会跟着切换 |
| 观测来源和时效 | 已有逐机 profile、凭据文件身份、信任、范围、隔离、样本时间及 1–300 秒门限。无主动刷新 | 新增明确 GPU 范围拒绝。把原样本顺序检查延续到同 Run 各端点，保留失败预览和确认期间的新样本下限。同秒矛盾要求更新。缓存可信度依赖私有目录 |
| 排序和协作占用 | 已有主机偏好、最小余显存、剩余 CPU/内存及名称定序，已按规范地址或合成 profile 合并，UUID 跨同来源占用 | 补强声明内跨组同 UUID、别名同时容量相悖、设备消失与未知容量判据。按 UUID 选多卡和重查。无 DNS 推断、跨控制端锁或实际闲置保证 |
| 解释与变更 | 已有 WAITING、BLOCKED 理由与指定目标复检。缺少冻结后修订 | [双阶段命令](../../19-local-queue.md)仅改尚无执行意图的 QUEUED 项。新摘要覆盖原输入、前版、当前状态、观测、占用、绑定、设备和期限。交互前后串行复查。过期、替换、回滚、竞争和旧批准均不能授权新动作 |
| 历史与重试 | 原 ledger、queue_history 保留执行尝试。核实失败或明确未提交可在预算内另批原目标 | 未发送的预留可先释放，次数不退。修订归档旧计划、批准、复查、合同授权及预览，撤销其后续用途，保留连接上限。已创建意图永不改派，含中断上传，避免跨机遗留与错取结果 |
| 不可达与歧义 | 已有 PREPARING、IN_FLIGHT、AMBIGUOUS 隔离与原尝试恢复 | 不把断网当终态。已放行的提交不可再次发送，协作占用继续保留，旧回执不得改变新尝试。无自动提交或重试 |

## 需求与回归

[新增 27 项](../../../tests/test_placement.py)配合原[队列](../../../tests/test_queue.py)、[派发](../../../tests/test_dispatch.py)、[生产](../../../tests/test_production.py)和[传输](../../../tests/test_transport_evidence.py)回归。使用临时本机 Git、SQLite 和虚构 .invalid 库存。模拟终端确认，真实 Linux 管道仅替换 SSH。

- R02、R03、R13、R23 / Q02、Q03、Q16、Q25。三机独立排序、两指定 UUID、容量不足或未知、重复和换卡、同组异名、另队竞争、变更信任引用及隔离。GPU 计划对 authorize、plan、apply 全部拒绝，客户端零调用。
- R01、R08、R14、R21、R23、R24 / Q21–Q23、Q25。删除原声明和源码后连续修订三版，复核原快照及历史，篡改归档连同重算队项摘要仍拒绝。并发确认只产生一个修订。修订与 CPU 确认相撞、旧授权和摘要均无发送权。7 格旧上限拒绝改为 8 格，重新批准后模拟成功计 3 格。
- R04–R07、R14、R28 / Q04–Q06、Q17、Q25。模拟丢 submit 回执并取消本地许可，保留原占用，仅观察到 hello、put、submit。中止上传止于 put。已证失败后同机新尝试累计 6 格，旧回执被拒。Linux 新用例用修订目标的原生产参数、临时 HOME 与真实 p03.1 执行冻结代码，重查并核对结果字节。未使用站点登录、真实 GPU 或外部环境。

## 本地实测

候选 `06e28ac39d06b6ae007b0422649cdb478832c033`，源码树 `88f8547ebfb0977615ba737474d7ebf54949486d`，测试树 `4a2926cb330ecfffb0eb4208914209bc8c283ec7`，ci.yml blob `880faee435ebfa0502cdc0f3ce9853e0034b1cc9`。只改 scheduling、增加测试和相关文档。既有测试、依赖、打包声明、CI、协议、Runner 及 P00–P04 证据未改。

沿用[此前本机方法](cpu.md)。Windows Python 3.13.7、pytest 9.2.0、Ruff 0.17.7、mypy 2.4.1。WSL Ubuntu 24.04 普通用户系统 Python 3.12.3 和同版 pytest。开发时严格类型检查发现可空的历史列表，补显式校验和类型收窄。早期 14、25 项分组仅作开发记录。加入同地址同刻容量冲突和归档篡改后以下表为准。

| 最终组 | 通过 | 跳过 | 另计通过子用例 | pytest 秒 |
|---|---:|---:|---:|---:|
| Windows 全量 | 655 | 69 | 118 | 183.44 |
| WSL 源码，分出 Gate E/F | 715 | 1 | 129 | 282.29 |
| WSL 独立 wheel，含 Gate E/F | 145 | 0 | 29 | 76.93 |

- Windows 用 `python -I -B -m pytest -q -o addopts= -p no:cacheprovider --tb=short -rs`。跳过与托管 Windows 同类。WSL 源码组 `PYTHONPATH=src` 关闭插件自动加载，临时纯 Python 测试依赖，pytest 同选项加 `--ignore=tests/test_gate_e.py --ignore=tests/test_gate_f.py`，只跳过盘符。独立组复制系统解释器，`controller._pth` 限标准库、动态库和安装目标，断言导入路径。父进程另引入临时 pytest，`-o pythonpath=`，运行 test_gate_e、test_gate_f、test_dispatch、test_production、test_transport_evidence、test_queue、test_placement。两组重叠，不累计。
- `python -I -B -m build --no-isolation --outdir .venv/p05-v-d-dist`，pip 用 `--isolated --disable-pip-version-check install --no-index --no-deps --no-compile --target .venv/p05-v-d-installed` 安装该 wheel。核对 sdist 测试和示例、三处 59 模块字节、导入来源、控制台入口、环境示例锁、独立 queue 示例 beta 合格、alpha 显存不足、explain 一致、非 TTY 入队拒绝。两份归档从安装包重建，7 个历史向量或身份、3 个脚本、6 组计量复核一致。
- `ruff check .`、`ruff format --check .`（275 文件）、`mypy --strict src` 与 `mypy --platform linux --strict src`（各 59）、`labmoor validate examples/experiment.toml --json`（not_submitted）、`git diff --check`、[文档一致性](../P01/gb-verification.md)（294 文件、31 需求、32 资格用例、21 固定版本）全部通过。

| 本次构建 | 字节 | SHA-256 |
|---|---:|---|
| sdist | 232020 | `fc17c877d7c0d31f60f82446c985aeb4d44dd2f08f953e439bbc11f27b911801` |
| wheel | 155581 | `7f366ac76650ebae144aaf6d8deabb664cfd7c6334e0ac2f547840f2704ad553` |
| p02.1 / v1 | 34612 | `8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad` |
| p03.1 / v2 | 57461 | `aa97ea674d6d898e044fb789c057af5ea2e72a1e680a3b431fdf416abfc82604` |

## 托管四格

本机通过后仅普通快进 `ae580b6..06e28ac`。HEAD、跟踪和远端 main 核实一致，候选 SHA 无适用记录，仅派发一次 [ci.yml #50383832057](https://github.com/LukeBriton/LabMoor/actions/runs/50383832057)。main、workflow_dispatch、attempt 1，2026-12-18 UTC 20:39:30 启动，20:43:49 更新为 success。REST 读取运行和各 job 的 head_sha，再逐格核对 checkout 输出 `git log -1 --format=%H`。表中每个 H 均实读为 `06e28ac39d06b6ae007b0422649cdb478832c033`。无重跑。

| Job / setup-python | 检出 | UTC 起止 | 收集 | 通过 | 跳过 | pytest 秒 |
|---|---|---|---:|---:|---:|---:|
| [155443488906](https://github.com/LukeBriton/LabMoor/actions/runs/50383832057/job/155443488906) Ubuntu 3.13.18 | H | 20:39:39–20:41:37 | 724 | 685 | 39 | 99.87 |
| [155443489228](https://github.com/LukeBriton/LabMoor/actions/runs/50383832057/job/155443489228) Windows 3.11.9 | H | 20:39:33–20:43:49 | 724 | 655 | 69 | 214.92 |
| [155443489304](https://github.com/LukeBriton/LabMoor/actions/runs/50383832057/job/155443489304) Ubuntu 3.11.18 | H | 20:39:38–20:41:33 | 724 | 685 | 39 | 98.92 |
| [155443489414](https://github.com/LukeBriton/LabMoor/actions/runs/50383832057/job/155443489414) Windows 3.13.17 | H | 20:39:33–20:43:34 | 724 | 655 | 69 | 203.41 |

- Actions runner 2.338.2，provisioner 20261207.648。Ubuntu 26.04.1 LTS、ubuntu-26.04 20261214.36.1，Windows Server 2025 Datacenter 10.0.26100、windows-2025-vs2026 20261213.340.1。上表是测试进程解释器。Linux 的 p03.1 由系统 `/usr/bin/python3` 执行，日志未列该解释器精确版本。
- 每格 12 步均成功。editable 安装后使用 pytest 9.2.0、pluggy 1.7.0、Ruff 0.17.8、mypy 2.5.0。逐格核实 lint、格式 275 文件、mypy src 59 文件及示例 `not_submitted`。四格均实际执行 Gate E 6、F 2、队列 31、快照 17、快照预算 3。
- 按各文件测试标记和跳过原因核对，Ubuntu 每格 placement 27、dispatch 28、production 32、transport_evidence 19、runner_linux 9、snapshot_install 7、snapshot_linux 8 全部通过，含改选后的真实 Runner 管道。Windows 对应通过 26、27、31、18、0、2、0。
- 共同跳过 38 项，需 Linux 普通用户与系统 3.12 的历史夹具 10、Gate B 8、Gate C 14、清点 6。Ubuntu 另跳过 Windows 盘符 1。Windows 另跳过 POSIX 链接、Linux 解释器链接、管道选择、目录描述符、链接与权限各 1，脱离进程 9、安装与快照 13、夹具及生产 CPU、传输取证、修订的 Linux 管道各 1。未见意外跳过。

## 交接

P05-D 限 T0–T2 证据可供审查，[ADR-0018](../../adr/0018-placement.md) 待维护者裁决。本批研究主机 SSH 0 次。未授权多机现场操作、真实设备、环境、安装或清理。P04 Field 仍受阻，Advanced 延期。P05 开放，P06 未启动。
