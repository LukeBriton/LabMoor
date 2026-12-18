# P05-C · Batch III 本地实现与复核证据

## 边界

[四格限定验收](batch-iii.md)后，`1c531692754718f8e85b1bbf243dfacfaf65e298` 只记录 P05-B Local。生产适配器受测提交 `6ced3c1ad3915eb1a7e873fcbf8771bab5e214c2`，`src/labmoor` 树 `9344509f706caac21d6354c502c1a9942cc3fd99`。该候选只在本机验证，待独立复核。[ADR-0017](../../adr/0017-queue-cpu.md) 为提案。未追加推送或 CI。无真实研究节点、GPU、外部环境、真实作业或现场清理操作。

本次实现涉及 [authority](../../../src/labmoor/scheduling/authority.py)、[production](../../../src/labmoor/scheduling/production.py)、[recovery](../../../src/labmoor/scheduling/recovery.py)、队列命令与主路由、队列视图、调度台账和共用执行意图、原控制器和执行台账的入口隔离、快照结果校验复用，以及 [32 项回归](../../../tests/test_production.py)。另更新 README、文件清单、ADR 和[操作手册](../../21-queue-cpu.md)。精确文件可用 `git diff --name-status 1c53169 6ced3c1ad3915eb1a7e873fcbf8771bab5e214c2` 复核。

## 需求、风险与用例

| 需求与用例（仅本地覆盖） | 核验内容与实际结果 |
|---|---|
| R13、R14、R23、R24 / Q02、Q16、Q21–Q23、Q25 | Approvals 验证等待 12 分钟、过期与拒绝不耗次、删除工作树后重新批准、旧批准保留、既有预留复用、换样本与损坏快照拒绝。原 31 项队列用例继续覆盖协作占用、顺序与重试预算。无实卡观测 |
| R02、R19、R20、R23 / Q03、Q21 | P01 系统许可、固定 profile、信任及凭据文件身份、能力到期与撤销、禁止换目标或扩预算。生产拒绝夹具、GPU、外部环境和逻辑映射。旧控制器或夹具不能驱动生产行。伪库存和本地 SSH 参数检查无法证明真实主机身份 |
| R04、R05、R07、R14、R28 / Q04–Q06、Q08、Q17 | Boundaries 验证两次并发 apply 只有一次 submit。握手前和提交放行后崩溃、传送时撤销或资源变化保持正确阶段。提交意图后崩溃、回执缺失、迟到、重复、矛盾、更换 boot、Attempt 或缺证明不导致盲重投。两次失败耗尽预算，原批准和历史可读。破坏授权链后两种视图均拒绝 |
| R06、R21 / Q07、Q21 | 过时运行证据不能取消。请求先落盘，模拟原直接子进程身份、信号及退出回执后才确认取消并释放。PREPARING 可另行阻止，已放行的写可能继续。残留只列候选，未发删除。未测试真实主机信号 |
| R08–R10、R24、R31 / Q09、Q10、Q12、Q22 | 日志跨块续取、本地冲突、损坏前缀、重复取回与产物变化。取回失败不修改退出结论。v1 行与生产记录共存。LocalPipe 在普通 Linux 临时目录实际运行冻结 v2，经本地管道丢提交响应，新进程读台账，再由原测试进程对原尝试核对并取回。未演练物理掉电 |

## 可复核命令及结果

Windows Python 3.13.7、pytest 9.2.0、Ruff 0.17.7、mypy 2.4.1。沿用 [P05-B Local](batch-iii.md) 和 [Batch II](batch-ii.md) 的离线构建、禁用安装索引和源目录注入隔离方式。

```powershell
$dev = '.venv/p00q-dev/Scripts/python.exe'
& $dev -I -B -m pytest -q -o addopts= -p no:cacheprovider tests/test_production.py --tb=short -rs
& $dev -I -B -m pytest -q -o addopts= -p no:cacheprovider --tb=short -rs
& $dev -I -B -m build --no-isolation --outdir .venv/p05-iii-final-dist
& $dev -I -B -m pip --isolated --disable-pip-version-check install --no-index --no-deps --no-compile --target .venv/p05-iii-final-installed .venv/p05-iii-final-dist/labmoor-0.1.0.dev0-py3-none-any.whl
```

- 开发期保留失败。第一组 11 项中 10 通过，等待测试仅推进 codec 与 P01 时间，ledger 独立导入的时钟仍在原点，触发意外的 APPROVAL_EXPIRED。统一测试时钟后，阶段性 26 项在 Windows 25 通过、1 跳过，WSL 与历史组共 153 通过。首轮静态检查的两处长行和未使用导入已修正。首次交接文档格式检查要求在小样中多插一空行。改为按原始文本展示，复核字节与摘要，保留受测的 81 B。
- 最终 Windows 新组 31 通过、1 跳过，18.87 秒。完整 678 项中 611 通过、67 跳过，118 子用例通过，143.97 秒。相对本批受审夹具候选新增 31 通过、普通 Linux CPU 管道 1 跳过。
- WSL Ubuntu 24.04、普通用户、系统 3.12.3，`PYTHONPATH=src` 下以 unittest 在本批原 10 组前加入 test_production，159 通过，87.671 秒。以 [P05-A 临时纯 Python 路径](README.md) 的 pytest 9.2.0 关闭自动插件和缓存，`--ignore=tests/test_gate_e.py --ignore=tests/test_gate_f.py -rs` 后 669 通过、1 跳过（Windows 盘符）、129 子用例通过，240.90 秒。
- 单独复制系统解释器到临时目录，以 `controller._pth` 仅列标准库、动态库与上述安装目录。先用 `-I -B` 断言真实导入来源，再为父进程加入临时 pytest 路径。`pytest -q -o addopts= -o pythonpath= -p no:cacheprovider --tb=short tests/test_gate_e.py tests/test_gate_f.py tests/test_dispatch.py tests/test_production.py` 全部 68 通过，41.69 秒。Gate E/F 以此组为准，重叠用例不相加。
- README 更新后重新构建、离线安装和隔离复测，核对 sdist 的 README 与 wheel 的 METADATA。逐字核对 58 模块、示例、测试清单、合成锁、入口、导入来源。Windows 安装目标的非交互能力确认与执行均返回 `OPERATOR_REQUIRED`，零 Attempt、零传输。`ruff check .`、`ruff format --check .`（实现 259，交接 261）、`mypy --strict src` 和 `mypy --platform linux --strict src`（各 58）、`labmoor validate examples/experiment.toml --json`（`not_submitted`）、文档检查（实现时 278 文件、交接 280 文件、31 需求、32 用例、21 固定版本）和 `git diff --check` 均通过。
- 冻结向量或身份 7 组、历史脚本 3 份、计量 6 组一致。相对 `713f531` 未改协议、两份 Runner 中的代码、CI、依赖或 P00–P04 证据。

| 本次实物 | 字节 | SHA-256 |
|---|---:|---|
| sdist | 218564 | `6bdb06ecea63084bfc28310a8da372af947fb4d422ea2fdad55ddc4a1b286cc0` |
| wheel | 150085 | `ab022eb07ecfad847ca8c9550147067813207b05c91268d2b9f4394d36cac263` |
| p02.1 / v1 | 34612 | `8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad` |
| p03.1 / v2 | 57461 | `aa97ea674d6d898e044fb789c057af5ea2e72a1e680a3b431fdf416abfc82604` |

## 现场申请前的小样

另用本机隔离解释器从安装目录导入，以 LocalPipe 同样的临时 HOME、虚构库存、替代 SSH 的本地管道和测试确认，按[现场提案](cpu-field.md)冻结 81 B 小样。移除原入口文件后才执行。实测 11 次本地请求，依次为 hello、put、submit，hello、reconcile，两组 hello、pull、pull。退出成功，stdout 与产物均为预期 3 B，stderr 空。已离线核对提案涉及的三份脚本、四个命令和小样身份。无真实 SSH。

限一个可信控制端与未回滚的完整私有存储，不能强制隔离同账户代码或防本地伪造。无跨控制端排他、真实多机竞争、实际网络中断或重启主机保证。能力声明依赖人工现场核对。连接预记账可能多计。无回执、无法核实启动或预算耗尽须停止另审。旧尝试只读，清点与删除需另批。
