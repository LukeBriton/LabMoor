# dev19 本机离线候选 · 2026-12-27 UTC

**candidate-released（本机）**。冻结 `2adfc317a7058bd3abd1aa9592c44a5bcd4069b6`，
controller/1，local-cpu，SQLite 8009，research v1。相对 [dev18](dev18.md)
发证点 `3096665` 共 26 个提交含合并，50 个文件。
`git diff --name-status 3096665..2adfc31` 给出完整变更清单。维护者尚未验收。
本轮只允许私有发行。原仓库可见性为公开，未推送、打标签或触发托管 CI。

## 交接与使用

- [安装步骤](../../27-local-controller.md)。在 `dist/Try-dev19-2adfc31` 打开
  `App\Open-LabMoor.cmd`。也可解压到全新私有目录，核对摘要后运行 `Install-LabMoor.cmd`。
  `App\Manage-LabMoor.cmd` 可看状态、停止及演练恢复。离线手册共 13 章。
  本轮试用根已验证 ONLINE → STOPPED，正式应用未切换。关页不停止后台。
  dev19 一次性配对页 3 分钟内有效，浏览器最长 8 小时，重开要配对。
- **原研究根的操作员**可打开「预留核对」，或通过
  `python -I -B -m labmoor --home ROOT research recovery --limit 10 --json`
  查询原 Run、Attempt 与资源，单条用 `--run UUID` 替换分页选项。
  [操作说明](../../39-research-recovery.md)列出状态与检查步骤。源记录缺失、
  出现相互矛盾的发送意图时拒绝判断。提交失联不得再投，取消请求仍需终态回执。
  无连接、写入、核销、迁移或 MCP 授权。不要把研究根交给练习启动器。
- 合成控制器与 dev18 同为 8009。试用独立空根不需要维护窗口。同根切换先在原应用停机、
  确认身份和状态并备份，再用新目录绑定。原授权按原期限生效。在新目录恢复备份时
  原共享凭据不迁移、排队工作需重审。8001 至 8008 使用停机备份和新根恢复。
  研究根与 Runner 无需升级。详细操作见[共存矩阵](../../26-version-coexistence.md)和
  [MCP 限时共享](../../28-controller-mcp.md)。未迁移正式研究环境。

## 身份与复建

```powershell
$Revision = "2adfc317a7058bd3abd1aa9592c44a5bcd4069b6"
& $DevPython -I -B -X utf8 tools/build-candidate.py --commit $Revision --dest $NewDirectory
```

Windows Python 3.13.7、build 1.6.1、setuptools 84.2.1、wheel 0.48.0。
相同工具链两次独立构建的 25 份文件逐字节一致。已核对 SHA256SUMS、离线包 22 项摘要、
安装身份与 RECORD。wheel 清单 275 项、sdist 535 项。产物在 `dist/candidate-2adfc31`。

| 交付 | SHA-256 |
|---|---|
| LabMoor-0.1.0.dev19-offline.zip | `1caf3a4a365725cde8717082f6fc274bfcf49f6a6d72d78a4845b09523521c49` |
| labmoor-0.1.0.dev19-py3-none-any.whl | `a0dbde5c60fd5cfb6076dcc95c3a498be81e186735d83398652eddcf502c59c3` |
| labmoor-0.1.0.dev19.tar.gz | `7796b1a51196ad478038f679555404d93d4e22e809d123ba1c9cc495468dd746` |
| 代码及静态资源 build | `7488cb8dbbb877a0a30497ca58816350362bb5bf24fdbe4223d32631394faea4` |
| 内置分类程序 | `b7ea17b89b17090114cfacc5c10ca2bb88653351087ee1ab983381fb22b8d929` |
| git archive 的完整测试 tar | `cc462870c27cbdae18030da06f9d1a84146f83fd3d0b6a192b935bddd2835c5d` |

相对 dev18，wheel 内 research 从 98 增至 99 件，差异位于 commands、control、fences、
records、recovery、verification。execution 10 件、snapshot 7 件、scheduling 11 件同一。
research-3.1 至 3.4 原归档重建 SHA-256 逐项匹配 [dev17 身份表](dev17.md#构建与身份)。

## 本机构建验证

下列结论只适用于所述环境和合成数据。跨服务、进程和安装使用独立临时根。

| 场景 | 结果与范围 |
|---|---|
| S1 启动 | 通过。Windows 批处理离线安装与 WSL 独立安装均核对版本、服务、停止。混合客户端发现同一服务 |
| S2 实验 | 内置分类器通过。操作员创建、批准、运行、逐轮查看和取回报告。另验观察任务。筛选流程 15 项、4 指标、2 报告，转换后核对 6 行两条曲线 |
| S3 后台 | 本机通过。关闭客户端、失联后阻止旧写、重开服务重新配对、跟踪原计划，核对持久队列、回执与观测。未做现场断电 |
| S4 协作 | 通过。4 个客户端、4 次配对、4 项任务，限定一次批准，实等 60 秒到期。独立观察测试 2 个客户端、4 项任务、32 个点，核对 MET 与 MISSED、单独撤销 |
| S5 同步 | WSL 非 root 回环通过。双地址 OpenSSH 原 Attempt 一次提交，验钥错误与断线拒绝。对象 33,619,969 B 在 32 MiB 处中断，续传 65,537 B。源变化拒绝发布，退出 255 后要求核对身份，文件组 52 通过 |
| S6 恢复 | 通过所选代表版本。Windows 和 WSL 各自从 dev7、15、17、18 安装版切换或恢复到 dev19，含回退和再次恢复。以 dev18、dev19 双向检查 v1 原 Attempt、丢回执、原发送围栏、512 KiB 日志、32 MiB 对象、共享预算与撤销。未逐版重测其余旧版 |
| S7 发行 | 本地离线包通过。手册及启动器实测，Windows Tk 控件、备份预演和恢复通过，WSL 无 Tk 按预期拒绝。无私有发布目标 |

## 复验命令和限制

- 对冻结 tar 在 Windows 与非 root WSL Ubuntu 24.04 运行
  `python -B -X utf8 -u -m pytest -q --maxfail=8 -o tmp_path_retention_policy=failed --tb=short -p no:cacheprovider`，
  禁用插件自动加载。Windows 加 `-I`，3469 通过、109 跳过、另 118 个子测试通过，
  2043.91 秒。WSL Python 3.12.3 第一轮 3548 通过、13 跳过、另 129 个子测试通过，
  1 失败，1665.78 秒。`test_input_drift_proof_and_untrusted_results` 的状态读取返回
  `RUNNER_INPUT_CHANGED`。保留首轮日志，同一冻结树的 worker 和时序组 18 通过
  （18.84 秒），主组复验 3549 通过、13 跳过、另 129 个子测试通过，930.59 秒。
  独立 venv 以 `-I` 另跑主组排除的 test_gate_e.py、test_gate_f.py 和
  test_snapshot_linux.py，16 通过，105.87 秒。跳过主要是平台差异和 WSL 缺少 Tk。
  [时序实验](../P08/receipt-race.md)解释一个充分条件，不能断言首次失败的唯一原因。
- Windows `ruff check src tests tools`、`ruff format --check src tests tools`
  覆盖 432 文件，`mypy --strict src/labmoor` 检查 224 模块，`npm run build`
  检查 29 个静态资产及模块依赖。首轮 `npm test` 的旧断言假设每条预留只有一个链接，
  现有实验详情与预留核对两个目标，严格定位失败。`79f5c42` 仅修正并加强断言，
  对冻结源码重跑通过，107.14 秒。原 sdist 保留旧脚本，复跑该项请使用后续测试脚本。
  wheel、ZIP 及其余资格输入没有修改。
- Chromium 141.0.7390.37。`LABMOOR_TEST_PYTHON` 指安装版，`LABMOOR_TEST_SHOTS`
  在独立目录。运行 `node tools/controller-browser.mjs`，另传 `--restore-dev18`
  用旧安装复验 8009 历史。`node tools/check-manual.mjs --kit <目录>` 核对 60 段代码、
  251 个静态链接、320 / 390 像素、暗色和打印。`tools/*.mjs --require-wheel` 运行
  check-recovery、check-plan-watch、check-screening、check-controller-mixed（另传 `--expiry`）、
  check-plan-review、check-grid-templates、check-report-share、measurements-browser、
  check-alignment。均退出 0。本机 `dist/preview-2adfc31/index.html` 选取 24 张图，含原研究根的合成记录，双宽度离线复核通过。
- 两端安装版 `python -I -B -X utf8 tools/check-名称.py --require-wheel` 运行 watch-mcp、
  trainer-history、controller-desktop、controller-mcp、report-mcp、review-mcp、template-mcp、
  controller-series、alignment。模板组使用固定 dev14、15、17 旧模块，检查 8006 至 8009。
  WSL 桌面项使用 `--expect-unavailable`。Windows 给 watch、controller、report MCP 传
  `--codex`，隔离 Codex 验证观察 3、execute 10、submit 8、报告 4 项工具。
  另以 `tools/check-codex.py --legacy` 验证 2 静态、22 共享、5 受托工具。
  无在线模型调用。WSL 回环使用 `tools/check-local-transfer.py` 和 `tools/check-routes.py`。
- 升级使用 `tools/check-controller-upgrade.py --devN-wheel ... --candidate-wheel ... --candidate-sha256 ...`。
  两代研究应用另用 `tools/check-coexistence.py` 传两个 wheel 及独立摘要。

- 现场[只读记录](../P08/journal.md)见第 29 节。该候选未新增站点访问、远程任务、
  部署、下载或生产写入。现场 GPU、真实多卡、任意模型训练及托管 CI 均未验收。
  规模与负例记录见开发台账第 34 至 35 节。
