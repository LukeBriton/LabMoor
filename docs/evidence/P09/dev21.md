# dev21 本机候选 · 2026-12-27 UTC

冻结 `4ba411c299499c5f364b009594690859bb48cd93`，controller/1、local-cpu、SQLite 8010、
research v1。相对 [dev20](dev20.md) 的 `3c02142`，31 个提交含合并，61 个文件，
`git diff --name-status 3c02142..4ba411c` 给出清单。仅本机 candidate-released。
维护者未验收。11:07 UTC 复核原仓库为 public，私有发布条件不满足。无推送、标签或托管 CI。

## 试一次分轮搜索

1. 在新私有目录核对并解压离线包，按[独立安装](../../27-local-controller.md)运行
   `Install-LabMoor.cmd`。本机也可直接在 `dist/Try-dev21-4ba411c` 双击
   `App\Open-LabMoor.cmd`。从「项目登记」建立本机合成项目。
2. 在[分轮搜索](../../41-bounded-racing.md)填种子 11、23，学习率 0.025、0.080、
   0.180、0.350，轮数 1、3、5。预览按验证损失比较的三轮预算，最多 14 个任务、
   30 个 epoch。核对完整方案后由操作员单独批准。每一项从头训练，固定合成数据。
   两端实测首轮选出 0.180 和 0.350，下一轮保留 0.350。早期筛选可能错过后期才改善的设置。
3. [审批边界](../../adr/0077-bounded-racing.md)为最多 28 项、5600 个 epoch，
   单项 120 秒，原批准后 300 秒内准入各轮，暂停或停机不延长。关闭搜索只终止后续
   晋级，既有任务如需取消仍须逐项核对。记下搜索 ID 查回原批次，不能凭相同摘要重发。
   没有新增可审批的 Agent 角色，不接受外部训练脚本或真实数据集。
4. 可在个人浏览器选择[记住此浏览器](../../adr/0079-browser-return.md)。
   默认配对页有效 180 秒，短会话 8 小时。记住后，只要原服务仍在运行，就可在原配置
   回访，超时按需续短会话。清除站点数据、服务重启、更换配置或手动重配时须重新配对。
   原研究工作台的交互终端用 `O` 回车回访，`R` 回车主动重配。
5. `App\Manage-LabMoor.cmd` 可查看状态、停止服务或预演恢复。命令行可用
   `App\Scripts\python.exe -I -B App\workbench.py --status`，停止换成 `--stop`。
   试用安装已核对 ONLINE → STOPPED。dev20 和更早合成根需停机备份，
   [恢复到新目录](../../30-controller-backup.md)，保管原应用和原根用于回退。
   研究模式继续用原应用和原根。未切换正式服务或生产研究根。

## 构建和安装身份

```powershell
$Revision = "4ba411c299499c5f364b009594690859bb48cd93"
& $DevPython -I -B -X utf8 tools/build-candidate.py --commit $Revision --dest $NewDirectory
```

Python 3.13.7、build 1.6.1、setuptools 84.2.1、wheel 0.48.0。
产物位于 `dist/candidate-4ba411c`。wheel 清单 284 项，sdist 559 项。

| 文件或组件 | SHA-256 |
|---|---|
| LabMoor-0.1.0.dev21-offline.zip | `4fbbce501794a3443987076a6285df483bb54859ddf67d7ee2742e4432d0d2ca` |
| labmoor-0.1.0.dev21-py3-none-any.whl | `62415d2444381fa679697d9ebbd9378d949308a8e4ce0d8714eaa8b8d603006a` |
| labmoor-0.1.0.dev21.tar.gz | `764c5e5f80be60cd89fdfa4d789500179b5b65d7f5c95d185fc16a7fe13e36d9` |
| 代码和静态资源 build | `dfe081026ada7a6e9065b1f114967b841a3971ad9cd17e29d726cce0ead7dac8` |
| 内置分类程序 | `b7ea17b89b17090114cfacc5c10ca2bb88653351087ee1ab983381fb22b8d929` |
| git archive 测试 tar | `c3c72bd04202459570d8a4612f24dab1a95c0b90c10cf39f6f4e5195a147d832` |

同一提交两次独立构建的 27 份文件逐字节一致。核对离线包 SHA-256、24 项内置摘要及安装身份。
相对 dev20 的 wheel，research 99、execution 10、snapshot 7、scheduling 11 件逐字节相同。
research-3.1 至 3.4 归档复建摘要均符合 [dev17](dev17.md#构建与身份)，无须更换 Runner。

## 场景和操作证据

| 范围 | 实测 |
|---|---|
| S1 安装及连接 | Windows 批处理和 WSL 安装版通过。真实 Tk 维护界面切换、重配、冲突、停机、预演和恢复通过。WSL 缺 Tk 时按预期拒绝桌面，CLI 可用 |
| S2 实验和分析 | 两端各跑 14 项分轮训练。含提前关闭、重启、丢回执和恢复场景共执行 22 项、38 个 epoch，另有 4 个阻塞、2 份搜索退役。浏览器验证过期、改动后重新预览、翻页及独立关闭，真实请求回执丢失后未重发。另各跑 9 个合成训练、36 点、72 行、3 个共同种子和 2 项比较，拒绝 5 种证据改动。浏览器中 22 份隔离导入、3 组、重新载入与 Python 复验。报告筛选 15 项、2 份报告、4 指标，Trainer 离线转换 6 行和 2 条曲线 |
| S3 后台与返回 | 原服务运行时完整退出 Chromium 并用同一配置重开，空白配置拒绝。仅在隔离夹具中推进 28,890 秒，验证原页访问、已到期页刷新、末分钟撤销和旧凭据失效。默认关闭仍需配对。另验原队列重启、排空与暂缓。没有真实等待 8 小时或测试断电 |
| S4 多客户端 | Windows 安装版 4 个混合客户端、4 项任务，4 次配对、单计划授权、实际 60 秒到期。观察组 2 个进程、4 项、32 点。隔离 Codex 测试观察 3、执行 10、提交 8 和报告 4 个工具，旧模式 2 静态、22 共享、5 受托，不调用在线模型 |
| S5 同步 | 非 root WSL OpenSSH 回环，5 次全新审批，33,619,969 B 在 32 MiB 处中断再取 65,537 B。拒绝变化源、退出 255 后需要复核原身份。双地址一次提交，回环文件组 52 项通过。无真实 SSH 作业 |
| S6 升级与回退 | Windows 与 WSL 各从 dev7 至 dev20 逐版到 dev21，核对全部 14 版的升级、重恢复与旧版回退。另做 dev20 ↔ dev21 的研究 v1 兼容，含一次提交、丢回执、原 Attempt、512 KiB 日志和 32 MiB 对象。Chromium 打开恢复的 dev20 报告并复核原证据 |
| S7 发行 | 仅本机。离线手册 15 章、72 段代码、301 个静态链接，支持键盘、暗色和打印，检查 320 和 390 像素。`dist/preview-4ba411c/index.html` 选取 38 张合成截图，禁脚本、离线 390 和 1440 像素复核通过 |

## 冻结树测试

- 在上述 tar 上执行 `python -B -X utf8 -u -m pytest -q --maxfail=8 -o tmp_path_retention_policy=failed --tb=short -p no:cacheprovider`，
  禁用插件自动加载。Windows 3.13.7 加 `-I`，3981 通过、109 跳过，另 118 个子测试，
  1550.54 秒。非 root WSL Ubuntu 24.04 Python 3.12.3，4061 通过、13 跳过，
  另 129 个子测试，1288.88 秒。主组排除的 test_gate_e.py、test_gate_f.py、
  test_snapshot_linux.py 在独立 venv 加 `-I`，16 通过，109.08 秒。
  跳过主要是操作系统和可选 Tk。保留 [dev19 首次失败及时序证据](../P08/receipt-race.md)。
- Windows `ruff check src tests tools`、`ruff format --check src tests tools` 447 文件，
  `mypy --strict src/labmoor` 229 模块，`npm run build` 33 项资源和依赖图，
  `npm test` 合成工作台 89.24 秒。均通过。
- Chromium 141.0.7390.37。`LABMOOR_TEST_PYTHON` 指安装版，截图放入独立空目录。
  `node tools/check-browser-return.mjs --require-wheel` 验证两类工作台。
  `node tools/controller-browser.mjs` 另跑 `--restore-dev20`，`node tools/check-manual.mjs --kit DIR`。
  其余 `tools/*.mjs --require-wheel` 包括 check-racing、check-cohort、check-recovery、check-plan-watch、
  check-screening、check-controller-mixed（加 `--expiry`）、check-plan-review、
  check-grid-templates、check-report-share、measurements-browser 和 check-alignment。
- 安装版 `python -I -B -X utf8 tools/check-名称.py --require-wheel` 运行 racing、cohort、watch-mcp、
  trainer-history、controller-desktop、controller-mcp、report-mcp、review-mcp、template-mcp、
  controller-series、alignment。模板组使用 dev14、15、17 固定模块。WSL 桌面另传
  `--expect-unavailable`。Windows 对 watch、controller、report MCP 加 `--codex`，
  旧模式使用 `tools/check-codex.py --legacy`。WSL 使用 `tools/check-local-transfer.py`、
  `tools/check-routes.py`。版本工具 `tools/check-controller-upgrade.py`、
  `tools/check-coexistence.py` 按上表安装独立 wheel 和核对各自摘要。
- 证据在本机忽略的 `.venv/p08-dev21`。w22、w23、w24 等前缀另属后继开发组。
  [现场累计与隔离](../P08/journal.md)见第 29、39、40 节。此版零新增现场访问。
  未覆盖其他浏览器、真实 GPU、多卡、生产切换、托管 CI 或私有发行。
