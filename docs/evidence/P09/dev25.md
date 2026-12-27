# dev25 本机候选 · 2026-12-27 UTC

冻结 `4a7d254783f4ee0df3adcb70165d4955a6f1f2b6`，controller/1、local-cpu、SQLite 8011、
research v1。相对 [dev24](dev24.md) 的 `9122edc`，34 个提交含合并，54 个文件，
`git diff --name-status 9122edc..4a7d254` 给出清单。仅本机 candidate-released。
维护者未验收。13:49 UTC 复核远端 public，私有发行条件不满足。无推送、标签或托管 CI。

## 用两档参数准备一组实验

在**研究工作台**的「实验队列」选择未提交的原离线草稿，打开「参数矩阵」。
按[第 45 章](../../45-research-matrix.md)选择参数位置和两个值，配上 2–4 个
共同 seed 或 fold，核对每份参数，再保存 4–16 份草稿。记下整个批次的摘要，
回执丢失先回查。保存不预留设备、不接触研究服务器。各成员仍须分别重评和批准。
本机 CPU 练习根与研究根相互独立。原应用和旧账本保持不变。

## 关闭浏览器后回来

1. 在新私有目录核对并解压离线包，按[独立安装](../../27-local-controller.md)运行
   `Install-LabMoor.cmd`。本机也可直接在 `dist/Try-dev25-4a7d254` 双击
   `App\Open-LabMoor.cmd`。在首页或侧栏的「记住此浏览器」阅读风险并确认。
   仅限自己使用的浏览器配置，其使用者可代表你审批。共享电脑请保留默认。
2. 初次配对页仅可使用一次，3 分钟有效。默认短会话最多 8 小时。记住后，在同一服务
   进程运行期间可关闭所有标签，用相同配置返回，按需更新短会话。无需重发上次操作。
   首页、诊断和侧栏均显示状态，可以复制不含凭据的回环根网址。
3. 双击原启动器、在维护窗口选「打开工作台」，或在本机 CPU 应用使用
   `labmoor controller --home ROOT revisit --no-browser` 只显示原网址。省略
   `--no-browser` 可尝试直接打开。`revisit` 不启动服务、不撤销绑定。
   返回 `BROWSER_NOT_REMEMBERED` 时可从仍有效的原页启用记住，或从原安装重新配对。
   研究 v1 保持原前台进程运行，在交互终端按 `O` 回车回访，`R` 回车主动重配。
4. 在「已记住浏览器」取消记住，其他旧页随即失效，当前页仅保留原剩余期限。
   清除站点数据、切换浏览器配置、服务重启后要重新配对。维护窗口的「重新配对」、
   绑定启动器 `--no-open` 和 `controller open` 会使原访问失效。详见
   [回访命令](../../adr/0081-revisit.md)与[记住范围](../../adr/0079-browser-return.md)。
5. `App\Manage-LabMoor.cmd` 可查看状态、停止服务或预演恢复。命令行可用
   `App\Scripts\python.exe -I -B App\workbench.py --status`，停止换成 `--stop`。
   试用安装交付前已核对 ONLINE → STOPPED。dev23 至 dev25 均为 8011。
   旧合成控制器须先停机，备份后[恢复到新目录](../../30-controller-backup.md)，保留原根用于回退。
6. 已有研究工作台的[同步中心](../../42-transfer-review.md)区分原始副本和用于
   画图、报告的分析文本。按原 Run、Attempt 和文件做「离线核对」，再看「下一批」。
   建议不发起新连接，离线核对也不替换损坏文件。研究根和独立的 CPU 试用根分开管理。
   未更换现有应用或现场部署。

## 构建和安装身份

```powershell
$Revision = "4a7d254783f4ee0df3adcb70165d4955a6f1f2b6"
& $DevPython -I -B -X utf8 tools/build-candidate.py --commit $Revision --dest $NewDirectory
```

Python 3.13.7、build 1.6.1、setuptools 84.2.1、wheel 0.48.0。
产物位于 `dist/candidate-4a7d254`。wheel 清单 295 项，sdist 600 项。

| 文件或组件 | SHA-256 |
|---|---|
| LabMoor-0.1.0.dev25-offline.zip | `6d01831b057dce6485fe37ca3696f508a8e257b01b9121f48a20a205e5efe12c` |
| labmoor-0.1.0.dev25-py3-none-any.whl | `a4d1604978e69a85d2c0039dda04e61effb8cde67fb42742d7c726ec89af24eb` |
| labmoor-0.1.0.dev25.tar.gz | `2b47faff6ce15d02cb57922ee7e6451f6fb54e3a0171821c7eecbfaf7a736a5c` |
| 代码和静态资源 build | `8611947d0003a44b8e20bb0fece12fb2c8cb883b15db21a79c173d9950513f02` |
| 内置分类程序 | `b7ea17b89b17090114cfacc5c10ca2bb88653351087ee1ab983381fb22b8d929` |
| git archive 测试 tar | `d58eb54d926f6b3e33a2bcff7e9a3b929fb6aed890392773caf625186b9fc10d` |

同一提交两次独立构建的 32 份文件逐字节一致。核对离线包 SHA-256、29 项内置摘要及安装身份。
相对 dev24，research 从 101 件到 104 件，新增 matrix、matrix_design、matrix_history，
并更新 commands、planning、records、verification 和 views。execution 10、snapshot 7、scheduling 11 件逐字节相同。
research-3.1 至 3.4 归档复建摘要均符合 [dev17](dev17.md#构建与身份)，无须更换 Runner。

## 场景和操作证据

| 范围 | 实测 |
|---|---|
| S1 安装及连接 | Windows 批处理和 WSL 安装版通过。真实 Tk 维护界面切换、重配、冲突、停机、预演和恢复通过。WSL 缺 Tk 时按预期拒绝桌面，CLI 可用 |
| S2 实验和分析 | 两端各跑 14 项分轮训练。含提前关闭、重启、丢回执和恢复场景共执行 22 项、38 个 epoch，另有 4 个阻塞、2 份搜索退役。浏览器验证过期、改动后重新预览、翻页及独立关闭，真实请求回执丢失后未重发。另各跑 9 个合成训练、36 点、72 行、3 个共同种子和 2 项比较，拒绝 5 种证据改动。浏览器中 22 份隔离导入、3 组、重新载入与 Python 复验。报告筛选 15 项、2 份报告、4 指标，Trainer 离线转换 6 行和 2 条曲线 |
| S3 后台与返回 | 原服务运行时完整退出 Chromium 并用同一配置重开，空白配置拒绝。仅在隔离夹具中推进 28,890 秒，验证原页访问、已到期页刷新、末分钟撤销和旧凭据失效。默认关闭仍需配对。另验首页、窄屏、键盘、丢记录、清数据和未保存编辑。另验原队列重启、排空与暂缓。真实跨 8 小时另用 dev23 观察，未测断电 |
| S4 多客户端 | Windows 安装版 4 个混合客户端、4 项任务，4 次配对、单计划授权、实际 60 秒到期。单计划观察 2 个进程、4 项、32 点。两个系统均实测 4 个搜索客户端、2 份搜索、10 项任务、13 个点，重启原根再恢复到新根，3 份授权失效。Windows 隔离 Codex 测试单次搜索和单计划观察各 3、执行 10、提交 8 和报告 4 个工具，旧模式 2 静态、22 共享、5 受托，不调用在线模型 |
| S5 同步 | 非 root WSL OpenSSH 回环，5 次全新审批，33,619,969 B 在 32 MiB 处中断再取 65,537 B。拒绝变化源、退出 255 后需要复核原身份。双地址一次提交，回环文件组 52 项通过。两端安装版用合成传输各跑 32 次 CLI，按独立游标补齐 17 B，核对来源改变、声明冲突、本地副本损坏。浏览器验证取回和另行确认恢复。无现场 SSH 作业 |
| S6 升级与回退 | Windows 和 WSL 各从 dev7、16、21、23、24 升级到 dev25，在独立目录恢复并核对回退。dev21 非空历史含 2 份搜索、3 轮、14 点。恢复后不追加任务，两次新根各退役 1 份搜索并撤销 2 份授权。另做 dev24 ↔ dev25 研究 v1 双向兼容，含一次提交、丢回执、原 Attempt、512 KiB 日志和 32 MiB 对象。Chromium 打开恢复的 dev24 报告、核对原证据，只能另建草稿 |
| S7 发行 | 仅本机。离线手册 19 章、105 段代码、396 个静态链接，支持键盘、暗色和打印，检查 320 和 390 像素。`dist/preview-4a7d254/index.html` 选取 66 张合成截图，禁脚本、离线 390 和 1440 像素复核通过 |

## 冻结树测试

- 在上述 tar 上执行 `python -B -X utf8 -u -m pytest -q --maxfail=8 -o tmp_path_retention_policy=failed --tb=short -p no:cacheprovider`，
  禁用插件自动加载。Windows 3.13.7 加 `-I`，4450 通过、109 跳过，另 118 个子测试，
  2003.25 秒。非 root WSL Ubuntu 24.04 Python 3.12.3，4530 通过、13 跳过，
  另 129 个子测试，1654.91 秒。主组排除的 test_gate_e.py、test_gate_f.py、
  test_snapshot_linux.py 在独立 venv 加 `-I`，16 通过，112.41 秒。
  跳过主要是操作系统和可选 Tk。保留 [dev19 首次失败及时序证据](../P08/receipt-race.md)。
- Windows `ruff check src tests tools`、`ruff format --check src tests tools` 476 文件，
  `mypy --strict src/labmoor` 238 模块，`npm run build` 35 项资源和依赖图，
  `npm test` 合成工作台 97.29 秒。均通过。
- Chromium 141.0.7390.37。`LABMOOR_TEST_PYTHON` 指安装版，截图放入独立空目录。
  `node tools/check-browser-return.mjs --require-wheel` 验证两类工作台。
  `node tools/controller-browser.mjs` 另跑 `--restore-dev24`，`node tools/check-manual.mjs --kit DIR`。
  其余 `tools/*.mjs --require-wheel` 包括 check-research-matrix、check-file-preview、check-transfer-review、check-race-observer、check-racing、check-cohort、check-recovery、check-plan-watch、
  check-screening、check-controller-mixed（加 `--expiry`）、check-plan-review、
  check-grid-templates、check-report-share、measurements-browser 和 check-alignment。
- 安装版 `python -I -B -X utf8 tools/check-名称.py --require-wheel` 运行 research-matrix、lightning、transfer-review、race-mcp、racing、cohort、watch-mcp、
  trainer-history、controller-desktop、controller-mcp、report-mcp、review-mcp、template-mcp、
  controller-series、alignment。模板组使用 dev14、15、17 固定模块。WSL 桌面另传
  `--expect-unavailable`。Windows 对 race、watch、controller、report MCP 加 `--codex`，
  旧模式使用 `tools/check-codex.py --legacy`。WSL 使用 `tools/check-local-transfer.py`、
  `tools/check-routes.py`。版本工具 `tools/check-controller-upgrade.py`、
  `tools/check-coexistence.py` 按上表安装独立 wheel 和核对各自摘要。
- 证据在本机忽略的 `.venv/p08-dev25`。开发分支和专项复现使用单独前缀。
  [现场累计与隔离](../P08/journal.md)见第 29、47、48 节。此版零新增现场访问。
  未覆盖其他浏览器、真实 GPU、多卡、生产切换、托管 CI 或私有发行。

## 专项核验

- Windows 和 WSL 运行 `tools/check-research-matrix.py --require-wheel --dev24-wheel FILE --dev24-sha256 SHA`。
  每端 38 次 CLI，六份批次草稿和一次 16 项上限测试，旧应用可逐项访问。
  重评两份和撤回两份、丢回执回查、缺项拒绝，未派发任何真实任务。
  [审计合并读取](../P08/matrix-reading.md)另用 10、100、1,000 项合成历史测量。
- 安装版 Chromium 在 1440 和 390 像素核对普通及深色窗口。含真实保存丢回执后
  按摘要找回 16 项、另一写者改动后阻止旧复核、单项批准只送往合成对端。
  另用 `tools/check-installed-return.mjs --wheel FILE --sha256 SHA` 在全新 CPU 试装中
  关闭整个浏览器再用原配置返回，确认独立配置被拒绝、重配撤销和重启后失效。
  系统打开动作由测试接管，未使用个人配置。[dev23 长时观察](dev23.md#专项核验)独立运行。
- 两端另跑 `tools/check-race-switch.py --dev21-wheel FILE --candidate-wheel FILE --candidate-sha256 SHA`。
  Windows 重跑[隔离 Lightning 合成训练](dev24.md#专项核验)，6 次训练保留 96 行，
  第 11 步验证损失配对均差 −0.25882。仅作软件回归。
