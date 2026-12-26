# dev11 本机离线候选 · 2026-12-26 UTC

**candidate-released（仅本机）。** controller/1，local-cpu，schema 8005。
冻结提交 `fe8d8037a0165d780ba10bb3823f834e7de77942`，`candidate/p08-local`。
13:49 UTC 再次同步，origin/main 仍为 `75906a4`，GitHub 可见性为 public。
只保留本机包及分支，没有推送、标签、上传或托管流水线。没有实验室访问或生产修改。

## 使用与保留范围

1. 在这台 Windows 上双击 `dist/Try-dev11-fe8d803/App/Open-LabMoor.cmd`。
   已核验的空根在交付时为 STOPPED。其他机器请使用
   `dist/candidate-fe8d803/LabMoor-0.1.0.dev11-offline.zip` 内的启动指南，
   另备 Python ≥ 3.11、venv 和支持 --python 的 pip。
2. 「指标文件」选择同目录 `metrics.synthetic.csv`，仅 808 B。核对片段 0、
   val、F1，5 项有效，1 项缺失。选择测量点核对行号、字节与原文。见[指南](../../32-local-measurements.md)。
   原件和接收过的前缀保留在本机并进入明文备份。取消释放未收额度，保留项数。
   8 MiB 总量、每份 1 MiB、128 项。没有回收功能。文件不会归属到任务或向 MCP 共享。
3. 双击启动后，关页不会停机。在试用目录用
   `.\App\Scripts\python.exe -I -B .\App\workbench.py --status` 查看，
   将末尾改为 `--stop` 执行受控停机。正式研究继续用原应用与原控制根。
   截图在 `dist/preview-fe8d803`，共八张安装版合成画面，含桌面、390 px、暂停和原行。

## 身份和回归

运行 `python -I -B -X utf8 tools/build-candidate.py --commit fe8d8037a0165d780ba10bb3823f834e7de77942 --dest dist/candidate-fe8d803`。
从单独 Git 导出构建。Windows Python 3.13.7，build 1.6.1、setuptools 84.2.1、wheel 0.48.0。
wheel 251 项、sdist 448 项，核对源码、RECORD、启动文档、样例和归档清单。
无额外运行依赖。以下 SHA-256 仅属于冻结包。

| 对象 | 摘要 |
|---|---|
| LabMoor-0.1.0.dev11-offline.zip | `a3f4bfb527773bf7724a93bbff74cdd2346ea2be499dc3accd8565ad2f9ad6e6` |
| labmoor-0.1.0.dev11-py3-none-any.whl | `950c99dc76302f79d0849072b82094a8b7022d516b445598ae5d8e1282ce20d4` |
| labmoor-0.1.0.dev11.tar.gz | `e86cb68c096d17523ea01708cc40d82f6af9f8a375eaed7b0b10989a75640c9d` |
| 代码及静态资源 | `212f07c15d18d5c3121e70ff08c87c279d9b2af316819833280f8fddca6d7a20` |
| 内置分类器 | `b7ea17b89b17090114cfacc5c10ca2bb88653351087ee1ab983381fb22b8d929` |

冻结测试使用 pytest 9.2.0，禁止自动加载外部插件。
`-B -X utf8 -m pytest -q --maxfail=8 --tb=short -p no:cacheprovider`。
WSL 主组排除下列隔离文件，跳过项受操作系统条件限制。均退出 0。

| 测试组 | 通过 | 跳过 | 另计子测试通过 | 时间 |
|---|---:|---:|---:|---:|
| Windows 3.13.7，-I | 2567 | 108 | 118 | 1336.37 s |
| 非 root WSL Ubuntu 24.04 Python 3.12.3 主组 | 2656 | 3 | 129 | 1022.80 s |
| WSL，-I，gate_e、gate_f、snapshot_linux | 16 | 0 | 0 | 118.10 s |

Windows `ruff check .`、`ruff format --check .`（666 个文件）、`mypy src`
（205 模块）、`npm run build`（24 个资产）、`npm test`（旧研究工作台）通过。
使用已有 Node 22.18.0 和 Chromium 141.0.7390.37。无外网模型请求。

## 实装验证

各组选择实际解释器、版本与构建，单独临时根。均通过所列范围。

| 场景 | 证据 |
|---|---|
| S1、S7 | Windows 解包验证 13 项及内部摘要，Install-LabMoor.cmd 创建试用安装，--check、--no-open、--status、--stop。Windows 和 WSL 另用 --local-cpu --initialize 验证 Unicode、空格和 & 路径，WSL 查诊断和停机 |
| S2、S3 | `node tools/controller-browser.mjs` 实测四次配对、16 项 55 轮网格、12 项对比、独立续算至 200 轮、逐轮指标、持久报告、重开、CLI 冲突、排空与保留暂缓项、第 128 次调整。桌面与 390 px 均通过 |
| S4 | `node tools/check-controller-mixed.mjs --require-wheel --expiry` 实测 4 个 stdio 进程、4 次配对、4 项任务、344 条进度、原范围内 291 事件，竞争、撤销、重启、限单计划、真实 60 s 过期。两端 `tools/check-controller-mcp.py --require-wheel` 各 4 进程、4 项、32 事件。Windows 追加 --codex，两个角色 9 与 8 工具并多跑 1 项，`tools/check-codex.py --legacy` 另确认 2、22、5 工具 |
| S5 本机部分 | 两端 `tools/check-controller-series.py --require-wheel`，1 MiB 分 22 段，重启、拒绝换源、候核、原件导出。Windows `node tools/measurements-browser.mjs --require-wheel`，6 份文件、2 次配对，原行、键盘、缺失、冲突、错误、取消后保留、途中离开、丢回执不重发。另跑 `node tools/check-storage-numbers.mjs --require-wheel` 合成精确索引、双份和 1 B 界限。独立回环见[之前的 SSH 验证](../P08/local-transfer.md) |
| S6 | Windows 与 WSL 各用 `tools/check-controller-upgrade.py`，传 dev7、8、9、10 wheel 和 dev11 的 --candidate-wheel、--candidate-sha256。四条路径双向拒绝直启，旧根未改，保留消费，审批重置，撤销原授权。二次恢复含五种指标状态、原始前缀和完整导出。支持续算的版本核对 3→5→7。浏览器另跑 --restore-dev7 到 --restore-dev10 全部通过 |
| 旧研究共存 | Windows `tools/check-coexistence.py` 实装 dev6 双向核对，同一 Attempt、单发送围栏、512 KiB 日志与 32 MiB 对象，MCP 预算、撤销、未来格式拒绝。未授权交替派发 |

[8 MiB 测量](../P08/series-scale.md)为同一产品源码的独立检查，脚本晚于本包提交。
776,762 行时两端启动均在 6.1 s 内，单次样本不代表生产时延。开发期失败、改动与分工
见[本轮日志](../P08/journal.md)。本包没有之后的旧调查余额修复或桌面维护入口。
本次未验证真实研究数据、实际站点存储、跨机训练、GPU 或生产升级。
