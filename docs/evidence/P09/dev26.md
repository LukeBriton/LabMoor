# dev26 本机候选 · 2026-12-27 UTC

冻结 `ad2568e7766877bef39472b4b6c97d9c53692357`，controller/1、local-cpu、SQLite 8011、
research v1。相对 [dev25](dev25.md) 的 `8258a4f`，30 个提交含合并，49 个文件，
`git diff --name-status 8258a4f..ad2568e` 给出清单。仅本机 candidate-released。
维护者未验收。14:27 UTC 复核远端 public，私有发行条件不满足。无推送、标签或托管 CI。

## 从事件文件核对训练标量

按[第 46 章](../../46-tensorboard-scalars.md)在 CPU 工作台中选择一个已经写完的
TensorBoard 事件文件。先读标签，再映射指标，明确确认后将数据发给本机服务。
检查来源索引和分段，导入时另行批准。也可在命令行离线运行
`controller tensorboard-convert`。不扫描目录，不打开图像或加载模型。

## 关闭浏览器后回来

1. 在新私有目录核对并解压离线包，按[独立安装](../../27-local-controller.md)运行
   `Install-LabMoor.cmd`。本机也可直接在 `dist/Try-dev26-ad2568e` 双击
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
   试用安装交付前已核对 ONLINE → STOPPED。dev23 至 dev26 均为 8011。
   旧合成控制器须先停机，备份后[恢复到新目录](../../30-controller-backup.md)，保留原根用于回退。
6. 已有研究工作台的[同步中心](../../42-transfer-review.md)区分原始副本和用于
   画图、报告的分析文本。按原 Run、Attempt 和文件做「离线核对」，再看「下一批」。
   建议不发起新连接，离线核对也不替换损坏文件。研究根和独立的 CPU 试用根分开管理。
   未更换现有应用或现场部署。

## 构建和安装身份

```powershell
$Revision = "ad2568e7766877bef39472b4b6c97d9c53692357"
& $DevPython -I -B -X utf8 tools/build-candidate.py --commit $Revision --dest $NewDirectory
```

Python 3.13.7、build 1.6.1、setuptools 84.2.1、wheel 0.48.0。
产物位于 `dist/candidate-ad2568e`。wheel 清单 298 项，sdist 610 项。

| 文件或组件 | SHA-256 |
|---|---|
| LabMoor-0.1.0.dev26-offline.zip | `03d698218c2ecdf6abad3d721ccac83b4667738b03d2ecae314564f675df69ff` |
| labmoor-0.1.0.dev26-py3-none-any.whl | `c7a1ede42408897215044aa29630dab327106e0c5b1db6dc2265c01d61443cc3` |
| labmoor-0.1.0.dev26.tar.gz | `6969dab7db1e900f6ff9003667c22e1ce18826f5d2c7bd8f8c3401b90775b80f` |
| 代码和静态资源 build | `0a60085da4679511469deca3cd44dfa9c772540e1a7e23c05670d04f3b749a0f` |
| 内置分类程序 | `b7ea17b89b17090114cfacc5c10ca2bb88653351087ee1ab983381fb22b8d929` |
| git archive 测试 tar | `530f176dcf4986442d8c2e2eca0b44912ae779a4417786942c6f9a3723d8f04d` |

同一提交两次独立构建的 33 份文件逐字节一致。核对离线包 SHA-256、30 项内置摘要及安装身份。
相对 dev25 的 wheel，research 104、execution 10、snapshot 7、scheduling 11 件逐字节相同。
research-3.1 至 3.4 归档复建摘要均符合 [dev17](dev17.md#构建与身份)，无须更换 Runner。

## 场景和操作证据

| 范围 | 实测 |
|---|---|
| S1 安装及连接 | Windows 批处理和 WSL 安装版通过。真实 Tk 维护界面切换、重配、冲突、停机、预演和恢复通过。WSL 缺 Tk 时按预期拒绝桌面，CLI 可用 |
| S2 实验和分析 | 两端各跑 14 项分轮训练。含提前关闭、重启、丢回执和恢复场景共执行 22 项、38 个 epoch，另有 4 个阻塞、2 份搜索退役。浏览器验证过期、改动后重新预览、翻页及独立关闭，真实请求回执丢失后未重发。另各跑 9 个合成训练、36 点、72 行、3 个共同种子和 2 项比较，拒绝 5 种证据改动。浏览器中 22 份隔离导入、3 组、重新载入与 Python 复验。报告筛选 15 项、2 份报告、4 指标，Trainer 离线转换 6 行和 2 条曲线 |
| S3 后台与返回 | 原服务运行时完整退出 Chromium 并用同一配置重开，空白配置拒绝。仅在隔离夹具中推进 28,890 秒，验证原页访问、已到期页刷新、末分钟撤销和旧凭据失效。默认关闭仍需配对。另验首页、窄屏、键盘、丢记录、清数据和未保存编辑。另验原队列重启、排空与暂缓。真实跨 8 小时另用 dev23 观察，未测断电 |
| S4 多客户端 | Windows 安装版 4 个混合客户端、4 项任务，4 次配对、单计划授权、实际 60 秒到期。单计划观察 2 个进程、4 项、32 点。两个系统均实测 4 个搜索客户端、2 份搜索、10 项任务、13 个点，重启原根再恢复到新根，3 份授权失效。Windows 隔离 Codex 测试单次搜索和单计划观察各 3、执行 10、提交 8 和报告 4 个工具，旧模式 2 静态、22 共享、5 受托，不调用在线模型 |
| S5 同步 | 非 root WSL OpenSSH 回环，5 次全新审批，33,619,969 B 在 32 MiB 处中断再取 65,537 B。拒绝变化源、退出 255 后需要复核原身份。双地址一次提交，回环文件组 52 项通过。两端安装版用合成传输各跑 32 次 CLI，按独立游标补齐 17 B，核对来源改变、声明冲突、本地副本损坏。浏览器验证取回和另行确认恢复。无现场 SSH 作业 |
| S6 升级与回退 | Windows 和 WSL 各从 dev7、20、21、24、25 升级到 dev26，在独立目录恢复并核对回退。dev21 非空历史含 2 份搜索、3 轮、14 点。恢复后不追加任务，两次新根各退役 1 份搜索并撤销 2 份授权。另做 dev25 ↔ dev26 研究 v1 双向兼容，含一次提交、丢回执、原 Attempt、512 KiB 日志和 32 MiB 对象。Chromium 打开恢复的 dev25 报告、核对原证据，只能另建草稿 |
| S7 发行 | 仅本机。离线手册 20 章、111 段代码、418 个静态链接，支持键盘、暗色和打印，检查 320 和 390 像素。`dist/preview-ad2568e/index.html` 选取 70 张合成截图，禁脚本、离线 390 和 1440 像素复核通过 |

## 冻结树测试

- 在上述 tar 上执行 `python -B -X utf8 -u -m pytest -q --maxfail=8 -o tmp_path_retention_policy=failed --tb=short -p no:cacheprovider`，
  禁用插件自动加载。Windows 3.13.7 加 `-I`，4579 通过、109 跳过，另 118 个子测试，
  2056.15 秒。非 root WSL Ubuntu 24.04 Python 3.12.3，4659 通过、13 跳过，
  另 129 个子测试，1589.28 秒。主组排除的 test_gate_e.py、test_gate_f.py、
  test_snapshot_linux.py 在独立 venv 加 `-I`，16 通过，109.90 秒。
  跳过主要是操作系统和可选 Tk。保留 [dev19 首次失败及时序证据](../P08/receipt-race.md)。
- Windows `ruff check src tests tools`、`ruff format --check src tests tools` 483 文件，
  `mypy --strict src/labmoor` 240 模块，`npm run build` 36 项资源和依赖图，
  `npm test` 合成工作台 85.84 秒。均通过。
- Chromium 141.0.7390.37。`LABMOOR_TEST_PYTHON` 指安装版，截图放入独立空目录。
  `node tools/check-browser-return.mjs --require-wheel` 验证两类工作台。
  `node tools/controller-browser.mjs` 另跑 `--restore-dev25`，`node tools/check-manual.mjs --kit DIR`。
  其余 `tools/*.mjs --require-wheel` 包括 check-tensorboard、check-research-matrix、check-file-preview、check-transfer-review、check-race-observer、check-racing、check-cohort、check-recovery、check-plan-watch、
  check-screening、check-controller-mixed（加 `--expiry`）、check-plan-review、
  check-grid-templates、check-report-share、measurements-browser 和 check-alignment。
- 安装版 `python -I -B -X utf8 tools/check-名称.py --require-wheel` 运行 event-import、research-matrix、lightning、transfer-review、race-mcp、racing、cohort、watch-mcp、
  trainer-history、controller-desktop、controller-mcp、report-mcp、review-mcp、template-mcp、
  controller-series、alignment。模板组使用 dev14、15、17 固定模块。WSL 桌面另传
  `--expect-unavailable`。Windows 对 race、watch、controller、report MCP 加 `--codex`，
  旧模式使用 `tools/check-codex.py --legacy`。WSL 使用 `tools/check-local-transfer.py`、
  `tools/check-routes.py`。版本工具 `tools/check-controller-upgrade.py`、
  `tools/check-coexistence.py` 按上表安装独立 wheel 和核对各自摘要。
- 证据在本机忽略的 `.venv/p08-dev26`。开发分支和专项复现使用单独前缀。
  [现场累计与隔离](../P08/journal.md)见第 29、49、50 节。此版零新增现场访问。
  未覆盖其他浏览器、真实 GPU、多卡、生产切换、托管 CI 或私有发行。

## 专项核验

- Windows 和非 root WSL 的 `tools/check-event-import.py --require-wheel` 均通过。
  每端 8 帧、4 个标签、2 段、6 个点和 4 条曲线。安装版 Chromium 另用 98,650 字节、
  1,029 帧的样本，核对 1,541 行、来源范围、下载和独立导入审批。
- `tools/check-pytorch-events.py --require-wheel --training-python PYTHON` 在 Windows
  独立环境使用 PyTorch 2.9.1+cpu、TensorBoard 2.20.0，单线程、学习率 0.03 / 0.3、
  种子 17、29、43。在第 0、1、3、6 步记录，6 次训练合计 11.667 秒，
  专项 43.544 秒。114 帧含 96 个标量和 12 个忽略的媒体项，生成 48 行。
  第 6 步验证损失均值分别为 0.760755 和 0.496811，后者减前者的配对均差
  −0.263944。两种校验和损坏均拒绝。仅作软件回归。
- 同时复跑 [dev25 矩阵和安装回访](dev25.md#专项核验)、旧版切换与
  [Lightning 训练](dev24.md#专项核验)。`w26-bound-before` 为修正前的反例。
  dev23 与 dev32 的实际长时回访独立核验。
