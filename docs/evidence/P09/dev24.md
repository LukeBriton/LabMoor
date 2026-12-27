# dev24 本机候选 · 2026-12-27 UTC

冻结 `3a639d86747e1cbc262236d3e198834e9b7aee60`，controller/1、local-cpu、SQLite 8011、
research v1。相对 [dev23](dev23.md) 的 `e045a72`，28 个提交含合并，48 个文件，
`git diff --name-status e045a72..3a639d8` 给出清单。仅本机 candidate-released。
维护者未验收。13:07 UTC 复核远端 public，私有发行条件不满足。无推送、标签或托管 CI。

## 在保留记录前查看数值

在「指标文件」打开「预检与转换」。选 Lightning CSV 和随包的 `lightning.synthetic.csv`，
先核对原件，允许发送整个文件到本机服务后才开始预检。7 条数据转为 train 和 val 各 3 行，
第 20 步验证准确率缺测。可分别下载 JSONL 和来源索引，按[第 44 章](../../44-file-preview.md)
核对落盘结果。选择导入时另填标签、审阅和批准。关闭预检无需保留原件。
预检文件不进入控制器备份，导入的文件与标签进入本机台账和明文备份。
若不宜将整份原件传入本机控制服务，请用离线转换命令。

## 关闭浏览器后回来

1. 在新私有目录核对并解压离线包，按[独立安装](../../27-local-controller.md)运行
   `Install-LabMoor.cmd`。本机也可直接在 `dist/Try-dev24-3a639d8` 双击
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
   试用安装交付前已核对 ONLINE → STOPPED。dev23 至 dev24 均为 8011。
   旧合成控制器须先停机，备份后[恢复到新目录](../../30-controller-backup.md)，保留原根用于回退。
6. 已有研究工作台的[同步中心](../../42-transfer-review.md)区分原始副本和用于
   画图、报告的分析文本。按原 Run、Attempt 和文件做「离线核对」，再看「下一批」。
   建议不发起新连接，离线核对也不替换损坏文件。研究根和独立的 CPU 试用根分开管理。
   未更换现有应用或现场部署。

## 构建和安装身份

```powershell
$Revision = "3a639d86747e1cbc262236d3e198834e9b7aee60"
& $DevPython -I -B -X utf8 tools/build-candidate.py --commit $Revision --dest $NewDirectory
```

Python 3.13.7、build 1.6.1、setuptools 84.2.1、wheel 0.48.0。
产物位于 `dist/candidate-3a639d8`。wheel 清单 291 项，sdist 588 项。

| 文件或组件 | SHA-256 |
|---|---|
| LabMoor-0.1.0.dev24-offline.zip | `0929d3c6f69dbb5f3dc7fafcc8564d09373de1bab658b9d5f0e2dca241d30ca5` |
| labmoor-0.1.0.dev24-py3-none-any.whl | `cf592dbcf045003c39b2d7df1d0fe1cba3fbdc816e47e010d0945cf15205c65a` |
| labmoor-0.1.0.dev24.tar.gz | `e7f5121e47bb9bee8f9d39637ecc44a21b80515fcaf907c44691fd5c0611ffcb` |
| 代码和静态资源 build | `92055d10073800589bd8d87cba34d4a82cc39baca0346438130622a0fe5b7fd3` |
| 内置分类程序 | `b7ea17b89b17090114cfacc5c10ca2bb88653351087ee1ab983381fb22b8d929` |
| git archive 测试 tar | `97beb81dfa50d0195fa9734b3f433bce81f9526d03e06b574f75bcf4892ec7ee` |

同一提交两次独立构建的 31 份文件逐字节一致。核对离线包 SHA-256、28 项内置摘要及安装身份。
相对 dev23 的 wheel，research 101、execution 10、snapshot 7、scheduling 11 件逐字节相同。
research-3.1 至 3.4 归档复建摘要均符合 [dev17](dev17.md#构建与身份)，无须更换 Runner。

## 场景和操作证据

| 范围 | 实测 |
|---|---|
| S1 安装及连接 | Windows 批处理和 WSL 安装版通过。真实 Tk 维护界面切换、重配、冲突、停机、预演和恢复通过。WSL 缺 Tk 时按预期拒绝桌面，CLI 可用 |
| S2 实验和分析 | 两端各跑 14 项分轮训练。含提前关闭、重启、丢回执和恢复场景共执行 22 项、38 个 epoch，另有 4 个阻塞、2 份搜索退役。浏览器验证过期、改动后重新预览、翻页及独立关闭，真实请求回执丢失后未重发。另各跑 9 个合成训练、36 点、72 行、3 个共同种子和 2 项比较，拒绝 5 种证据改动。浏览器中 22 份隔离导入、3 组、重新载入与 Python 复验。报告筛选 15 项、2 份报告、4 指标，Trainer 离线转换 6 行和 2 条曲线 |
| S3 后台与返回 | 原服务运行时完整退出 Chromium 并用同一配置重开，空白配置拒绝。仅在隔离夹具中推进 28,890 秒，验证原页访问、已到期页刷新、末分钟撤销和旧凭据失效。默认关闭仍需配对。另验首页、窄屏、键盘、丢记录、清数据和未保存编辑。另验原队列重启、排空与暂缓。真实跨 8 小时另用 dev23 观察，未测断电 |
| S4 多客户端 | Windows 安装版 4 个混合客户端、4 项任务，4 次配对、单计划授权、实际 60 秒到期。单计划观察 2 个进程、4 项、32 点。两个系统均实测 4 个搜索客户端、2 份搜索、10 项任务、13 个点，重启原根再恢复到新根，3 份授权失效。Windows 隔离 Codex 测试单次搜索和单计划观察各 3、执行 10、提交 8 和报告 4 个工具，旧模式 2 静态、22 共享、5 受托，不调用在线模型 |
| S5 同步 | 非 root WSL OpenSSH 回环，5 次全新审批，33,619,969 B 在 32 MiB 处中断再取 65,537 B。拒绝变化源、退出 255 后需要复核原身份。双地址一次提交，回环文件组 52 项通过。两端安装版用合成传输各跑 32 次 CLI，按独立游标补齐 17 B，核对来源改变、声明冲突、本地副本损坏。浏览器验证取回和另行确认恢复。无现场 SSH 作业 |
| S6 升级与回退 | Windows 和 WSL 各从 dev7、17、20、21、23 升级到 dev24，在独立目录恢复并核对回退。dev21 非空历史含 2 份搜索、3 轮、14 点。恢复后不追加任务，两次新根各退役 1 份搜索并撤销 2 份授权。另做 dev23 ↔ dev24 研究 v1 双向兼容，含一次提交、丢回执、原 Attempt、512 KiB 日志和 32 MiB 对象。Chromium 打开恢复的 dev23 报告、核对原证据，只能另建草稿 |
| S7 发行 | 仅本机。离线手册 18 章、98 段代码、380 个静态链接，支持键盘、暗色和打印，检查 320 和 390 像素。`dist/preview-3a639d8/index.html` 选取 60 张合成截图，禁脚本、离线 390 和 1440 像素复核通过 |

## 冻结树测试

- 在上述 tar 上执行 `python -B -X utf8 -u -m pytest -q --maxfail=8 -o tmp_path_retention_policy=failed --tb=short -p no:cacheprovider`，
  禁用插件自动加载。Windows 3.13.7 加 `-I`，4400 通过、109 跳过，另 118 个子测试，
  2264.59 秒。非 root WSL Ubuntu 24.04 Python 3.12.3，4480 通过、13 跳过，
  另 129 个子测试，1746.40 秒。主组排除的 test_gate_e.py、test_gate_f.py、
  test_snapshot_linux.py 在独立 venv 加 `-I`，16 通过，101.57 秒。
  跳过主要是操作系统和可选 Tk。保留 [dev19 首次失败及时序证据](../P08/receipt-race.md)。
- Windows `ruff check src tests tools`、`ruff format --check src tests tools` 468 文件，
  `mypy --strict src/labmoor` 235 模块，`npm run build` 34 项资源和依赖图，
  `npm test` 合成工作台 112.97 秒。均通过。
- Chromium 141.0.7390.37。`LABMOOR_TEST_PYTHON` 指安装版，截图放入独立空目录。
  `node tools/check-browser-return.mjs --require-wheel` 验证两类工作台。
  `node tools/controller-browser.mjs` 另跑 `--restore-dev23`，`node tools/check-manual.mjs --kit DIR`。
  其余 `tools/*.mjs --require-wheel` 包括 check-file-preview、check-transfer-review、check-race-observer、check-racing、check-cohort、check-recovery、check-plan-watch、
  check-screening、check-controller-mixed（加 `--expiry`）、check-plan-review、
  check-grid-templates、check-report-share、measurements-browser 和 check-alignment。
- 安装版 `python -I -B -X utf8 tools/check-名称.py --require-wheel` 运行 lightning、transfer-review、race-mcp、racing、cohort、watch-mcp、
  trainer-history、controller-desktop、controller-mcp、report-mcp、review-mcp、template-mcp、
  controller-series、alignment。模板组使用 dev14、15、17 固定模块。WSL 桌面另传
  `--expect-unavailable`。Windows 对 race、watch、controller、report MCP 加 `--codex`，
  旧模式使用 `tools/check-codex.py --legacy`。WSL 使用 `tools/check-local-transfer.py`、
  `tools/check-routes.py`。版本工具 `tools/check-controller-upgrade.py`、
  `tools/check-coexistence.py` 按上表安装独立 wheel 和核对各自摘要。
- 证据在本机忽略的 `.venv/p08-dev24`。开发分支和专项复现使用单独前缀。
  [现场累计与隔离](../P08/journal.md)见第 29、45、46 节。此版零新增现场访问。
  未覆盖其他浏览器、真实 GPU、多卡、生产切换、托管 CI 或私有发行。

## 专项核验

- 两端实测 `tools/check-race-switch.py --dev21-wheel FILE --candidate-wheel FILE --candidate-sha256 SHA`，
  核对未完成搜索退役、已完成搜索、恢复与原应用回退。
- 安装版通过四类原件预检，四份下载经 CLI 核对，验证 172,118 B 暂停与续传、
  独立审批、内容变化与回执丢失不重投。Lightning 稀疏宽表 6 行、3 条曲线，
  两次单独批准、停止重开、来源复验。Windows 另用
  `python -I -B -X utf8 tools/check-lightning-training.py --require-wheel --training-python PYTHON`
  指向临时 CPU 环境。PyTorch 2.9.1+cpu 和 Lightning 2.6.0，6 次独立训练，
  学习率 0.03125、0.25 各 3 个共同种子，4 个 epoch，120 行合并 24 次后保留 96 行。
  控制服务重启后复验 6 份来源和两份比较文件。第 11 步验证损失均值 0.59521、0.33639，
  配对均差 −0.25882，样本标准差 0.03649。数据为本机构造，只验证工作流。
  用户应用不依赖该训练环境。长时回访是 [dev23 的独立补测](dev23.md#专项核验)。
