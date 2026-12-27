# dev17 本机离线候选 · 2026-12-27 UTC

**candidate-released（本机）**。冻结 `008321380be9faa5f02878855bf2a02e5fd82403`。
controller/1，local-cpu，SQLite 8008。版本与 [dev16](dev16.md) 同结构。
`git diff --name-status 118a1cc..0083213` 给出全部 48 个变更文件，16 个提交含合并。
维护者尚未验收。源仓库公开，未推送或创建标签、公开资产及托管运行。

## 交接与变更

- 使用 `dist/Try-dev17-0083213` 中的 `App\Open-LabMoor.cmd`，或在新目录解包并运行
  `Install-LabMoor.cmd`。用 `App\Manage-LabMoor.cmd` 检查、停止和管理控制器。
  `App\Scripts\python.exe -I -B App\workbench.py --status` 可查服务。
  关闭浏览器不会停机。交付检查后该空根为 STOPPED，所有验证任务另用隔离根。
- 需要决定下一批实验时，在历史报告选同轮次、至少两个共同种子的学习率，查看
  [共同种子与并列排名](../../36-report-screening.md)。保留缺项原因。选新种子，
  核对后另存复验草稿。筛选和下载不执行训练，不继承批准。
- 已有本地 Trainer 历史时按[转换指南](../../37-trainer-history.md)预检、
  核对原始摘要再导出，另行确认导入。支持显式重启边界和精确零学习率省略策略。
  读回行号与来源，未向 MCP 开放输入、报告筛选或转换。原件、转换目录和筛选 JSON
  单独保管。控制器备份只含实际接收的指标文件和账内记录。
- 兼容切换仅限已停机的 dev16 合成根。先暂停、等待在途结束、核对停机并保留独立备份。
  直接绑定同根会保留原批准、待处理记录和授权的原到期时间。异地恢复会阻塞旧队列、
  关闭原授权并要求重审。两种行为分别验过。dev7 至 dev15 只走停机和新目录恢复。
  回退见[共存矩阵](../../26-version-coexistence.md#回退到旧版本)。
  现有 SSH 研究仍使用其原应用和控制根，不把本候选指向生产数据。
- 修正 Windows 初始化时短暂句柄冲突和离线包平铺后的链接。只在确定是原暂存目录、
  同一文件、目标尚不存在和指定错误时重试最终改名，最多四次，共计划 150 ms。
  本地构建以提交时间固定归档元数据，逐项复核成员。历史见[开发记录](../P08/journal.md)。

## 构建与身份

```powershell
$Revision = "008321380be9faa5f02878855bf2a02e5fd82403"
& $DevPython -I -B -X utf8 tools/build-candidate.py --commit $Revision --dest $NewDirectory
```

在该提交上用 Windows Python 3.13.7、build 1.6.1、setuptools 84.2.1、
wheel 0.48.0 两次独立构建。`dist/candidate-0083213` 共 22 件，
同一工具链下逐字节一致。外层 SHA256SUMS、ZIP 中 19 个条目摘要、安装版与
wheel 的对应关系已核对。构建检查 wheel 清单 270 项、sdist 508 项。
不推断其他平台或工具链的字节一致。

| 交付 | SHA-256 |
|---|---|
| LabMoor-0.1.0.dev17-offline.zip | `2f9a51861ccdd01c95ebaef3f6be39198c0cd02df9a5061c5f4552aa0e746809` |
| labmoor-0.1.0.dev17-py3-none-any.whl | `f9a871362585dc9dbfcfa6f248639a023d9cab47a48233240555a24e5e08272e` |
| labmoor-0.1.0.dev17.tar.gz | `8873e0509d6b9d60b3871a5b2a5c4dbbe86a251b01ab5e13b0ccd5e345720846` |
| 代码与静态资源 | `55a93da7e003c292f97792bf1f9315b8714372de8e100ca71696e5ef223146bd` |
| 内置分类器 | `b7ea17b89b17090114cfacc5c10ca2bb88653351087ee1ab983381fb22b8d929` |
| git archive 的完整测试 tar | `9c99fe4ec5f93f2032b0d06358468c57f848271fd7b86fa8ccd48db9033fa704` |

逐项比较 dev16、dev17 的 wheel。research 98 件、execution 10 件、snapshot 7 件、
scheduling 11 件均相同。旧 Runner 未更换。重建归档为下列摘要，协议不变。

| 版本 | SHA-256 |
|---|---|
| research-3.1 | `98aa2571ad5a9acc7db073c0e70048e92b193968f031f05d5cedbd4d8f346547` |
| research-3.2 | `528bf4659fd535300448768fc42a57aae10ec27924888f54fe6ba5cc351ded7e` |
| research-3.3 | `1e5b2924cc9cbe518a9c86bc1b2295fbd481d762bae535aa6499593da8a146cf` |
| research-3.4 | `405fe7cd8fe79c846361fc0926c6fd5393b44a0c73846ed5dfdebf0defa986fc` |

## S1 至 S7

均使用合成夹具。表中通过只限所列行为，覆盖来自多次独立安装和客户进程。
本机试用不是维护者验收。

| 场景 | 结论 | 本次证据 |
|---|---|---|
| S1 启动 | 本机通过 | Windows 运行安装批处理，WSL 在含中文、空格、& 的路径独立安装。两端检查、启动、ONLINE、停止、STOPPED；混合客户端连接原服务 |
| S2 实验 | 内置分类器通过 | 浏览器登记、审批、队列、逐轮数据、检查点、历史报告；筛选使用 15 项、2 报告、4 指标。Trainer 离线转换 6 行、两条曲线及改写拒绝。未运行任意科研项目 |
| S3 后台 | 本机通过 | controller-browser、混合客户端、全套生命周期与围栏测试。关闭并重开客户端、独立进程及原任务恢复。未在现场断电 |
| S4 协作 | 本机通过 | 4 进程、4 次配对，竞争提交、计划绑定、撤销与真实到期。隔离 Codex 进程实际调用 execute 10、submit 8、report 4；旧接口 2 静态、22 共享、5 受托，无模型调用 |
| S5 同步 | 回环通过 | WSL 非 root OpenSSH 两端点同一提交，错误验钥和离线分支。33,619,969 B 对象在 32 MiB 处中断，续传 65,537 B，改源不发布，退出 255 后阻断。文件相关 52 通过 |
| S6 恢复 | 本地通过 | Windows 和 WSL 各自从实际 dev7 至 dev16 wheel 测至 dev17，逐代两次恢复、旧版拒绝与回退。8008 同根双向切换。另行 dev16 和 dev17 两方向研究台账共存检查，两端通过 |
| S7 发行 | 本机通过 | 干净离线安装、RECORD、内外摘要、两次复建和 Chromium 实测。安装窗口 Windows Tk 通过。WSL 无 Tk，正确拒绝。无私有发布目标，未上传 |

### 复跑入口

以本提交的工具及其说明为准。开发解释器用于构建、跨版本与静态检查，安装版解释器
用于 `--require-wheel`。浏览器使用隔离根。`LABMOOR_TEST_PYTHON` 指向安装版，
`LABMOOR_TEST_SHOTS` 使用另外新建的目录。

- Windows Chromium 141.0.7390.37 执行 `node tools/controller-browser.mjs` 及
  `check-screening`、`check-controller-mixed`（含 `--expiry`）、`check-plan-review`、
  `check-grid-templates`、`check-report-share`、`measurements-browser`、`check-alignment`
  七个 `tools/*.mjs --require-wheel`，退出均为 0。留有 89 张本机实测截图，
  `dist/preview-0083213/index.html` 选取 14 张，离线禁脚本核对 390 与 1440 px。
- 已安装两端以 `python -I -B tools/check-名称.py --require-wheel` 运行
  trainer-history、controller-series、alignment、controller-mcp、report-mcp、
  review-mcp、template-mcp、controller-desktop。模板检查还使用固定的 dev14 和
  dev15 模块归档。桌面检查 WSL 传 `--expect-unavailable`。Windows 对 controller-mcp
  和 report-mcp 传 `--codex`，另以开发解释器执行 `check-codex.py --legacy` 并传
  本地可执行文件和安装版 Python。全部退出 0。
- `tools/check-controller-upgrade.py --devN-wheel ... --candidate-wheel ... --candidate-sha256 ...`
  逐版本独立运行。`tools/check-coexistence.py` 另传 dev16 和 dev17 的两个 wheel 与
  独立摘要。WSL `tools/check-local-transfer.py` 与 `tools/check-routes.py` 只在回环运行。

## 回归、失败与限制

- 在同一个 git archive 上运行 `python -B -X utf8 -m pytest -q --maxfail=8 --tb=short -p no:cacheprovider`，
  关闭插件自动加载。Windows 加 `-I`，3103 通过，108 跳过，另 118 个子测试通过，
  1781.82 秒，退出 0。跳过包括非 root Linux、信号和文件系统专属测试。
- Ubuntu 24.04 WSL 非 root，Python 3.12.3。主组排除 test_gate_e.py、test_gate_f.py、
  test_snapshot_linux.py，隔离组用专属 venv 及 `-I` 仅测这三份。第一轮不同的
  Python 启动路径和隔离组缺源码搜索路径导致主组 212 通过 8 失败，隔离组 8 失败，
  均退出 1。改为明确的 `/usr/bin/python3.12` 并给隔离解释器登记冻结源码后，
  隔离组 16 通过，152.62 秒，退出 0。主组仍有 1 项失败，3182 通过、12 跳过，
  另 129 子测试通过，1258.48 秒，退出 1。
- 该次 `test_multicore_worker_contract[research-3.3]` 读取 status 时
  `RUNNER_INPUT_CHANGED`。未修改冻结代码，单文件复验 13 通过，71.10 秒。
  重新解包后完整主组 3183 通过、12 跳过，另 129 子测试通过，1228.06 秒，退出 0。
  跳过 5 项 Tk 和 7 项 Windows 专属行为。后续受控夹具在原子更换回执时能复现
  相同错误，无法从原始日志确定当次原因。未忽略错误或重投。
- Windows `ruff check src tests tools`、`ruff format --check src tests tools`（413 文件）、
  `mypy --strict src/labmoor`（221 文件）、`npm run build`（27 个资源）和 `npm test`
  旧工作台浏览器测试均退出 0。跨版、定向、两平台和子测试的计数互有重叠。
- 现场只读 9 次，任务、写入、下载、生产修改为 0。身份延续及原预留边界另见
  [现场记录](../P08/journal.md)。未获得现场 CPU、GPU、
  实际科研数据、跨用户或站点配额结论。禁止把本机合成根当成新的远端派发入口。
