# dev20 本机候选 · 2026-12-27 UTC

冻结 `19f33359a27bb3f9d3ead6f18a626ea9bc7f690e`，controller/1、local-cpu、SQLite 8009、
research v1。相对 [dev19](dev19.md) 的 `e57a118`，43 个提交含合并，64 个文件，
`git diff --name-status e57a118..19f3335` 给出清单。仅本机 candidate-released。
维护者未验收。10:10 UTC 复核原仓库为 public，私有发布条件不满足。无推送、标签或托管 CI。

## 关闭工作台后怎么回来

1. [安装与启停](../../27-local-controller.md)。在新私有目录核对并解压离线包，
   Windows 运行 `Install-LabMoor.cmd`。也可以使用本机独立试用目录
   `dist/Try-dev20-19f3335`。双击 `App\Open-LabMoor.cmd`，在侧栏下方选
   「记住此浏览器」并确认。只限自己使用的浏览器配置。未选择时延续原规则，
   一次性配对页 3 分钟有效，短会话最多 8 小时。
2. 记住后，原服务运行期间同一配置可从配对后的网址返回，短会话到期按需更新。
   合成根的启动器和维护窗口默认重新打开原网址，浏览器仍需证明身份。研究工作台
   须保持原服务运行，原交互终端 `O` 回车返回，`R` 回车主动重配。关页不停止后台。
3. 「已记住浏览器 → 取消记住」只保留当前短会话，其他旧页失效。换浏览器、清理
   站点数据、服务停止或重启时需要新配对。维护窗口「重新配对」、绑定启动器
   `--no-open`、`controller open` 均撤销原访问。不会重发不明结果的写入。
   见[回访设计](../../adr/0079-browser-return.md)。没有扩大 Agent 或实验批准范围。
4. 新增[按共同种子或折号比较](../../40-measurement-cohorts.md)。在「指标文件」
   选择已有 CSV 或 JSONL，按一致切分、步号、指标和单位审阅 2 至 6 组设计。
   导出方案和证据后可用 `series-cohort --verify` 复算。只在本机提供此操作，
   没有把指标文件共享给 Agent。对测试集只做描述，不据此筛选配置。
5. 双击 `App\Manage-LabMoor.cmd` 可查看状态、停机和预演恢复。命令行入口为
   `App\Scripts\python.exe -I -B App\workbench.py --status`，停止换成 `--stop`。
   测试安装已核对 ONLINE → STOPPED。独立试用无需维护窗口。dev18 至 dev20 的合成根
   同为 8009，[同根切换](../../26-version-coexistence.md)仍须先停机核对、备份，
   旧授权不重置期限。早期结构使用[新目录恢复](../../30-controller-backup.md)。
   研究根由原安装管理，不能交给合成启动器。未切换现用服务或正式研究根。

## 构建和安装身份

```powershell
$Revision = "19f33359a27bb3f9d3ead6f18a626ea9bc7f690e"
& $DevPython -I -B -X utf8 tools/build-candidate.py --commit $Revision --dest $NewDirectory
```

Python 3.13.7、build 1.6.1、setuptools 84.2.1、wheel 0.48.0。
产物位于 `dist/candidate-19f3335`。wheel 清单 280 项，sdist 549 项。

| 文件或组件 | SHA-256 |
|---|---|
| LabMoor-0.1.0.dev20-offline.zip | `80912364e98b58c70f89017075e212b0e32554fa714644d4a9fa857f8581e466` |
| labmoor-0.1.0.dev20-py3-none-any.whl | `98839dc45ea43165154732cf1d326c4674d17bfd9b02bd8983e34c5c6d33ee41` |
| labmoor-0.1.0.dev20.tar.gz | `846202c1462d965be7635cc27416ef4585ebb6404b2026cbbd2061d67e752354` |
| 代码和静态资源 build | `555aa8a8059a32811ea55615d443231f44c5f4b581cdfd1896a2772f0213be76` |
| 内置分类程序 | `b7ea17b89b17090114cfacc5c10ca2bb88653351087ee1ab983381fb22b8d929` |
| git archive 测试 tar | `fff1fe0a85d8f3b2a2f8c4dee0d12c28f433176c09d336b71402400e81ef0ab2` |

同一提交两次独立构建的 26 份文件逐字节一致。核对离线包 SHA-256、23 项内置摘要及安装身份。
相对 dev19 的 wheel，research 99、execution 10、snapshot 7、scheduling 11 件逐字节相同。
research-3.1 至 3.4 归档复建摘要均符合 [dev17](dev17.md#构建与身份)，无须更换 Runner。

## 场景和操作证据

| 范围 | 实测 |
|---|---|
| S1 安装及连接 | Windows 批处理和 WSL 安装版通过。真实 Tk 维护界面切换、重配、冲突、停机、预演和恢复通过。WSL 缺 Tk 时按预期拒绝桌面，CLI 可用 |
| S2 实验和分析 | 两端各 9 个合成训练、36 点、72 行、3 个共同种子和 2 项比较，拒绝 5 种证据改动。浏览器中 22 份隔离导入、3 组、重新载入与 Python 复验。报告筛选 15 项、2 份报告、4 指标，Trainer 离线转换 6 行和 2 条曲线 |
| S3 后台与返回 | 原服务运行时完整退出 Chromium 并用同一配置重开，空白配置拒绝。仅在隔离夹具中推进 28,890 秒，验证原页访问、已到期页刷新、末分钟撤销和旧凭据失效。默认关闭仍需配对。另验原队列重启、排空与暂缓。没有真实等待 8 小时或测试断电 |
| S4 多客户端 | Windows 安装版 4 个混合客户端、4 项任务，4 次配对、单计划授权、实际 60 秒到期。观察组 2 个进程、4 项、32 点。隔离 Codex 测试观察 3、执行 10、提交 8 和报告 4 个工具，旧模式 2 静态、22 共享、5 受托，不调用在线模型 |
| S5 同步 | 非 root WSL OpenSSH 回环，5 次全新审批，33,619,969 B 在 32 MiB 处中断再取 65,537 B。拒绝变化源、退出 255 后需要复核原身份。双地址一次提交，回环文件组 52 项通过。无真实 SSH 作业 |
| S6 升级与回退 | Windows 与 WSL 各从 dev7、14、17、18、19 到 dev20，核对所选代表版本的升级或同根切换、重恢复与旧版回退。另做 dev19 ↔ dev20 的研究 v1 兼容，含一次提交、丢回执、原 Attempt、512 KiB 日志和 32 MiB 对象。Chromium 打开恢复的 dev19 报告并复核原证据 |
| S7 发行 | 仅本机。离线手册 14 章、64 段代码、272 个静态链接，支持键盘、暗色和打印，检查 320 和 390 像素。`dist/preview-19f3335/index.html` 选取 32 张合成截图，禁脚本、离线 390 和 1440 像素复核通过 |

## 冻结树测试

- 在上述 tar 上执行 `python -B -X utf8 -u -m pytest -q --maxfail=8 -o tmp_path_retention_policy=failed --tb=short -p no:cacheprovider`，
  禁用插件自动加载。Windows 3.13.7 加 `-I`，3722 通过、109 跳过，另 118 个子测试，
  1755.43 秒。非 root WSL Ubuntu 24.04 Python 3.12.3，3802 通过、13 跳过，
  另 129 个子测试，1266.13 秒。主组排除的 test_gate_e.py、test_gate_f.py、
  test_snapshot_linux.py 在独立 venv 加 `-I`，16 通过，106.27 秒。
  跳过主要是操作系统和可选 Tk。保留 [dev19 首次失败及时序证据](../P08/receipt-race.md)。
- Windows `ruff check src tests tools`、`ruff format --check src tests tools` 440 文件，
  `mypy --strict src/labmoor` 226 模块，`npm run build` 32 项资源和依赖图，
  `npm test` 合成工作台 93.07 秒。均通过。
- Chromium 141.0.7390.37。`LABMOOR_TEST_PYTHON` 指安装版，截图放入独立空目录。
  `node tools/check-browser-return.mjs --require-wheel` 验证两类工作台。
  `node tools/controller-browser.mjs` 另跑 `--restore-dev19`，`node tools/check-manual.mjs --kit DIR`。
  其余 `tools/*.mjs --require-wheel` 包括 check-cohort、check-recovery、check-plan-watch、
  check-screening、check-controller-mixed（加 `--expiry`）、check-plan-review、
  check-grid-templates、check-report-share、measurements-browser 和 check-alignment。
- 安装版 `python -I -B -X utf8 tools/check-名称.py --require-wheel` 运行 cohort、watch-mcp、
  trainer-history、controller-desktop、controller-mcp、report-mcp、review-mcp、template-mcp、
  controller-series、alignment。模板组使用 dev14、15、17 固定模块。WSL 桌面另传
  `--expect-unavailable`。Windows 对 watch、controller、report MCP 加 `--codex`，
  旧模式使用 `tools/check-codex.py --legacy`。WSL 使用 `tools/check-local-transfer.py`、
  `tools/check-routes.py`。版本工具 `tools/check-controller-upgrade.py`、
  `tools/check-coexistence.py` 按上表安装独立 wheel 和核对各自摘要。
- 证据在本机忽略的 `.venv/p08-dev20`。w22、w23 前缀另属后继开发组。
  [现场累计与隔离](../P08/journal.md)见第 29、36 节。此版零新增现场访问。
  未覆盖其他浏览器、真实 GPU、多卡、生产切换、托管 CI 或私有发行。
