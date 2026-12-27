# dev27 本机候选 · 2026-12-27 UTC

冻结 `8d45e0e99eb27c9f17d73541a018d70b4b6570a6`，controller/1、local-cpu、SQLite 8011、
research v1。相对 [dev26](dev26.md) 的 `b2fba0a`，17 个提交含合并，48 个文件，
`git diff --name-status b2fba0a..8d45e0e` 给出清单。仅本机 candidate-released。
维护者未验收。15:31 UTC 复核远端 public，私有发行条件不满足。无推送、标签或托管 CI。

## 先选步，再复核测试结果

在本机 CPU 工作台的指标记录中点「验证集选步」。按[第 47 章](../../47-validation-selection.md)
选择共同的种子或折号、候选步和验证指标，先预览每个成员选中的步号，再查看同一片段
同一步的测试值。缺少测试测量时保留缺口。命令行用 `controller series-select`。
不会读模型、启动训练或重新计算指标。

## 试用和回退

Windows 独立 CPU 应用位于 `dist/Try-dev27-8d45e0e/App`。双击 `Open-LabMoor.cmd`
或用 `Manage-LabMoor.cmd` 查看状态、返回、停机。交付前实测 ONLINE → STOPPED。
浏览器配对页一次有效，限 3 分钟，每次会话最长 8 小时。只在个人浏览器配置中
选择记住，同一服务进程存活时可续期。重配、停机或清除浏览器数据后需重新配对。
研究 v1 前台保留原终端，按 `O` 回车回访。
[升级和回退](../../26-version-coexistence.md)先核对应用与根并停机，保留旧应用和库，
旧结构备份恢复到新目录。CPU 与研究控制根独立，现用应用及真实科研环境未切换。

## 构建和安装身份

```powershell
$Revision = "8d45e0e99eb27c9f17d73541a018d70b4b6570a6"
& $DevPython -I -B -X utf8 tools/build-candidate.py --commit $Revision --dest $NewDirectory
```

Python 3.13.7、build 1.6.1、setuptools 84.2.1、wheel 0.48.0。
产物位于 `dist/candidate-8d45e0e`。wheel 清单 300 项，sdist 617 项。

| 文件或组件 | SHA-256 |
|---|---|
| LabMoor-0.1.0.dev27-offline.zip | `7c74ca4a1b03658b23788d77b880fc834d21bf52ea61d884f2099b902b6cbe96` |
| labmoor-0.1.0.dev27-py3-none-any.whl | `7cbebd201169a338f445696e346dbd865885d63f24d89ef4109a506a995bb169` |
| labmoor-0.1.0.dev27.tar.gz | `169a329eeb6dcb086485b0144d8096602fac884ddb52a99aa7f75273180cf3d7` |
| 代码和静态资源 build | `8f8738a19b8e53a7ad6c40331f1837502b1ea72ec52b3d2d9a96306d7cb8ae83` |
| 内置分类程序 | `b7ea17b89b17090114cfacc5c10ca2bb88653351087ee1ab983381fb22b8d929` |
| git archive 测试 tar | `deb7dd5b6c4e4425a9bdb8fa1c858288dc9300f4eaceb7b8d57b2a82f400a67b` |

同一提交两次独立构建的 34 份文件逐字节一致。核对离线包 SHA-256、31 项内置摘要及安装身份。
相对 dev26，research 104、execution 10、snapshot 7、scheduling 11 件逐字节相同。
research-3.1 至 3.4 归档复建摘要均符合 [dev17](dev17.md#构建与身份)，无须更换 Runner。

## 场景和操作证据

[第 26 版场景说明](dev26.md#场景和操作证据)中的七组本机流程在本次冻结安装上复验。
以下列出本次范围，未使用真实科研数据。

| 场景 | 本次验证 |
|---|---|
| S1 | Windows 新目录离线安装、维护窗口、CLI 与 MCP，非 root WSL 独立安装与命令行 |
| S2 | 合成 CPU 任务、分轮搜索、比较、封存与报告回放，训练事件与逐项导入复核 |
| S3 | 原控制器重启、排空与恢复，实际关闭并重开 Chromium。8 小时边界在短测中推进时钟，另有独立长时观察 |
| S4 | 混合客户端竞争、授权撤销与过期，隔离的 Codex stdio 进程未调用在线模型 |
| S5 | 非 root WSL 本机 OpenSSH 回环断点续取、路由和 52 项文件测试，研究界面使用合成对端 |
| S6 | 两端各从 dev7、21、24、25、26 升级到 dev27 并验证回退，dev26 ↔ dev27 研究 v1 双向复验，Chromium 复核恢复的 dev26 报告 |
| S7 | 本机离线包、手册 21 章、116 段代码、438 个静态链接。`dist/preview-8d45e0e/index.html` 含 76 张脱敏截图。390 与 1440 像素离线检查 |

## 冻结树测试

- 在上述 tar 上执行 `python -B -X utf8 -u -m pytest -q --maxfail=8 -o tmp_path_retention_policy=failed --tb=short -p no:cacheprovider`，
  禁用插件自动加载。Windows 3.13.7 加 `-I`，4738 通过、109 跳过，另 118 个子测试，
  1488.73 秒。非 root WSL Ubuntu 24.04 Python 3.12.3，4818 通过、13 跳过，
  另 129 个子测试，1359.35 秒。主组排除的 test_gate_e.py、test_gate_f.py、
  test_snapshot_linux.py 在独立 venv 加 `-I`，16 通过，106.19 秒。
  跳过主要是操作系统和可选 Tk。保留 [dev19 首次失败及时序证据](../P08/receipt-race.md)。
- Windows `ruff check src tests tools`、`ruff format --check src tests tools` 487 文件，
  `mypy --strict src/labmoor` 241 模块，`npm run build` 37 项资源和依赖图，
  `npm test` 合成工作台 81.3 秒。均通过。
- Chromium 141.0.7390.37。`LABMOOR_TEST_PYTHON` 指安装版，截图放入独立空目录。
  `node tools/check-browser-return.mjs --require-wheel` 验证两类工作台。
  `node tools/controller-browser.mjs` 另跑 `--restore-dev26`，`node tools/check-manual.mjs --kit DIR`。
  其余 `tools/*.mjs --require-wheel` 包括 check-selection、check-tensorboard、check-research-matrix、check-file-preview、check-transfer-review、check-race-observer、check-racing、check-cohort、check-recovery、check-plan-watch、
  check-screening、check-controller-mixed（加 `--expiry`）、check-plan-review、
  check-grid-templates、check-report-share、measurements-browser 和 check-alignment。
- 安装版 `python -I -B -X utf8 tools/check-名称.py --require-wheel` 运行 selection、event-import、research-matrix、lightning、transfer-review、race-mcp、racing、cohort、watch-mcp、
  trainer-history、controller-desktop、controller-mcp、report-mcp、review-mcp、template-mcp、
  controller-series、alignment。模板组使用 dev14、15、17 固定模块。WSL 桌面另传
  `--expect-unavailable`。Windows 对 race、watch、controller、report MCP 加 `--codex`，
  旧模式使用 `tools/check-codex.py --legacy`。WSL 使用 `tools/check-local-transfer.py`、
  `tools/check-routes.py`。版本工具 `tools/check-controller-upgrade.py`、
  `tools/check-coexistence.py` 按上表安装独立 wheel 和核对各自摘要。
- 证据在本机忽略的 `.venv/p08-dev27`。开发分支和专项复现使用单独前缀。
  [现场累计与隔离](../P08/journal.md)见第 29、51、52 节。此版零新增现场访问。
  未覆盖其他浏览器、真实 GPU、多卡、生产切换、托管 CI 或私有发行。

## 专项核验

- Windows 和非 root WSL 分别运行 `tools/check-selection.py --require-wheel`。
  标准库最小二乘 SGD，训练集 256、验证与测试集各 128 条，学习率 0.015625 / 0.125、
  种子 11、23、41、67，共 8 次训练。候选步 0、1、2、4、8。按验证损失
  分别选中 4、4、4、8 及 1、1、2、2，测试准确率均值 0.830078125 和 0.8125，
  后者减前者均差 −0.017578125。只作描述性软件验证，两端原始日志摘要相同。
  将未选步的测试准确率改为 1 后，选择与配对统计不变。另验缺失、并列和四类证据变动。
- 安装版 Chromium 的 `tools/check-selection.mjs` 复核 9 份独立导入、设计文件重载、
  CLI 重放、迟到回执、能力缺失和 390 像素暗色页面。`tools/check-installed-return.mjs`、
  `tools/check-lightning-training.py`、`tools/check-pytorch-events.py` 与旧版本研究矩阵
  和搜索切换另按 [dev26](dev26.md#专项核验) 与 [dev25](dev25.md#专项核验) 运行。

## 首次失败与补测

冻结包的 `tools/check-tensorboard.mjs` 在第 627 行未通过。新增「验证集选步」后，
原选择器同时匹配了两个入口。`33895c7` 按文件预检链接定位并要求唯一。保留
`browser-check-tensorboard.log`。用该提交的检查脚本与版本表，对相同的 dev27
安装版重跑 `--require-wheel`，`browser-events-repeat` 通过。核对两份下载和
来源范围、拒绝后再批准、暂停后恢复。未更换运行代码、wheel、sdist 或离线包。
复现这项测试请使用修正脚本。

Windows 首次全量退出 1，4736 通过、109 跳过，另 118 个子测试，1881.06 秒。
`tests/test_research_discovery.py` 两项触发 `DISCOVERY_BOUNDARY`。临时目录设在
仓库内，测试项目上级包含 `.git`，命中了保护。改回仓库外的用户临时目录后，
同一冻结树该文件 3 通过、1 跳过，`win-full-repeat` 全量结果见上。
保留 `win-full.log` 和 `win-full-discovery.log`，未放宽项目边界。
