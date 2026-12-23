# P05 · 建立 SSH 连接前中断的过期单卡提交

起点 `aa38531`，含同一工作树内的 [ADR-0048 核验](submit-refusal.md)。本次单独授权见
[ADR-0049 提案](../../adr/0049-handshake-absence.md)。仅限本机 CLI、原站点一条记录的只读复核、
有充分证据后的预留恢复和另行安排。不在远端更换部署，不变更账户、协议、表结构、工作台或 MCP 权限。

## 需求与实证

|需求|验证|
|---|---|
|R04、R07、R14|原授权、计划、源码、审计、调用与传输必须一致。只接受已核对的 3.1 单卡归档和原通道。测试中更换目标、撤销记录丢失、未知授权、冲突调用及普通 SSH 错误全部保留预留。|
|R13、R19、R20|原提交必须留下握手中断的完整特征。所有状态失败都有绑定原请求的确切回包，且提交过期后另有一次成功握手及状态查询。仅过期、仅空目录或只有本地预览均不释放。|
|R21、R23、R24|终端的一次只读操作只做一项核验。拒绝混合权限、其他程序、不同输入、重放、工作台批准和不明确回包。另行确认核销时重验短时证据，旧摘要失效。无受理、取消、启动或远端拒绝事件。|
|R21、R28|单独的证明版本和原因码，原尝试不可复用。保留原始发送栅栏、诊断和费用。归档复核时可定位每次传输，丢失任一原件会导致核验失败。|
|R07、R24|Linux 实际文件描述符测试涵盖原归档、部署和机器摘要、目录或链接已存在、尝试名越界及未过期请求。模拟权限、I/O 和目录错误不能当作 ENOENT。|

## 本地验证

- 从开发环境执行 `python -m pytest -p no:cacheprovider -o tmp_path_retention_policy=none -q --tb=short -x tests/test_research_absence.py tests/test_research_refusals.py`，Windows 合成测试 61 项全部通过。首次联合运行遇到测试时钟跨秒，改在模拟部署建立后取基准时间，重新运行无误。
- WSL Ubuntu 24.04 非 root，系统 Python 3.12.3 运行 `unittest.main(module="test_research_absence_site")` 一项通过。未改动的站点程序按预期拒绝 wslfs。真实文件描述符正例仅在临时测试副本追加 wslfs 后跑通，沿用旧版 Worker 夹具的范围。无 Linux CI 或其他真实文件系统的覆盖声明。
- `python -m ruff check .`、`python -m ruff format --check .`、`python -m mypy src` 和 `git diff --check` 通过。格式检查 547 个文件，类型检查 175 个源文件。
- 本机已有受控工具链以 `python -I -B -X utf8 -m build --wheel --no-isolation` 从独立快照构建。wheel 的 SHA-256 为 `9d2ed0b73b6f0be8f2b0403ef9d50e91ef7214a88e75be0c3686b933141d319e`。核对 211 个非元数据文件，相对 0048 安装包只变更 9 个研究模块。3.1 和 3.4 归档分别为 122,037 和 125,403 字节，逐字节匹配原控制根。无新增依赖。
- Windows 从同一命令移去文件参数，运行完整套件，1,799 项和 118 个子测试通过，107 项跳过，用时 1,088.81 秒。使用独立的 pytest 临时目录。新装应用经已安装模块路径断言后，复跑 absence、absence_site、refusals、actions 和 access 五个测试文件，90 项通过，1 项 Linux 条件跳过。

## 本机切换与现场核验

- 2026-12-23 UTC。核对旧工作台父子进程、独占环回监听和无活动请求，确认无在途本地调用、未结束许可或其他写者。关闭原服务并保留旧安装。旧环境运行 `research check-controller`、`verify`、`dashboard` 和 `backup` 预览。原控制根含 178 项作业和 6 项部署。有 2 项正在训练和 1 项状态待定。按恢复流程备份并核对 290 个文件，71,717,252 字节。
- 使用 `tools/install-local.py --wheel … --sha256 … --app … --home … --expect-controller …` 并列安装。启动器自检成功，复核控制根标识、结构、原始核验结果和全部 178 行预留及运行状态均一致。无初始化、迁移或回滚。只启动一个新服务，观察到环回请求。浏览器控制不可用，未核实页签配对。
- 现场原始 hello 和 preflight 有完整回包。提交遇到等待 SSH 横幅超时，客户端退出 255，持续 5,054 毫秒，无输出，标准输入未确认完整。许可在 17:03:13 撤销，提交于 17:07:41 过期。17:06:43 和 17:38:51 结束的两次原通道查询均为绑定原请求的 UNAVAILABLE。前一次发生在过期之前，不能单独采用。
- 另行人工确认 `research inspect-absence --run …`。18:19:11 原账户、机器、启动、存储与挂载、目录、归档和部署凭据相符，指定尝试文件项为 ENOENT。没有远端状态修改。核对 `research reconcile-absence` 预览中的原作业、尝试、计划、证据、时间与单张卡范围后，以审核过的摘要确认。单项及全局 `verify` 均通过。逐行比较核验与仪表板，仅原记录成为 REJECTED、SUBMIT_NOT_DELIVERED 且不再持有计算预留，其余 177 项完全一致。
- 已按用户授权刷新原站点，另做新计划和新批准。18:21:21 收到新作业启动记录。后续同步出现有效训练进度。未覆盖旧提交的原始回执。随后一次独立的结果读取连接超时，使用原流程只读核实身份，临时巡检许可已撤销，原成功作业可继续按已验证位置收取文件。没有用本机制处理读取错误。

## 限制和待审阅事项

依赖可信本机和原站点单一写者，不能证明同账号无人回滚或清理过目录。仅检查该部署内一个 UUID，
不列举目录，也不检查进程。原 SSH 在等待版本横幅阶段退出，未收到随机 RPC ID 的回显。
保留传输与意图中的输入摘要，核对原帧的固定长度和原冻结源码，不能从摘要恢复实际写入量。
站点证据和原审批链缺一不可。未知错误、未完调用、时间或身份变化都应保留预留，不能将本机制外推到其他不确定提交。
确认后须使用支持新凭据的应用。常规升级备份不含全部传输证据，不能替代原控制根。
未向远端安装新版本，未做共享机器故障注入，未提交、推送或发布。提案待维护者审阅。

## 变更文件与本次核验时的状态

包括前一项 0048 已有的未提交改动。

```text
## main...origin/main
 M docs/23-research-workbench.md
 M docs/adr/README.md
 M src/labmoor/research/access.py
 M src/labmoor/research/actions.py
 M src/labmoor/research/commands.py
 M src/labmoor/research/control.py
 M src/labmoor/research/fences.py
 M src/labmoor/research/limits.py
 M src/labmoor/research/readmission.py
 M src/labmoor/research/records.py
 M src/labmoor/research/route_recovery.py
 M src/labmoor/research/route_registry.py
 M src/labmoor/research/usage.py
 M src/labmoor/research/verification.py
 M src/labmoor/research/views.py
?? docs/adr/0048-submit-refusal.md
?? docs/adr/0049-handshake-absence.md
?? docs/evidence/P05/handshake-absence.md
?? docs/evidence/P05/submit-refusal.md
?? src/labmoor/research/absence.py
?? src/labmoor/research/absence_evidence.py
?? src/labmoor/research/absence_site.py
?? src/labmoor/research/refusals.py
?? tests/test_research_absence.py
?? tests/test_research_absence_site.py
?? tests/test_research_refusals.py
```
