# dev8 本机离线候选 · 2026-12-26 UTC

**candidate-released（仅本机），controller/1，schema 8002。**
发行源码为 `cbab8b870eea8430f5c9b465ce682c87c4900ee1`，只在本地分支。
`dist/candidate-cbab8b8` 内含离线包、独立 wheel、源码包、校验和与说明，
`dist/preview-cbab8b8` 保留安装版的三张合成样例截图。
独立安装在 `dist/Try-dev8-cbab8b8`，双击 `App/Open-LabMoor.cmd`。
正式控制器和原研究根未访问。12:17 UTC 复核远端仍为 public，
未推送、打标、上传、开启或主动触发托管 CI。无实验室现场访问。

## 来源与核验

`python -I -B -X utf8 tools/build-candidate.py --commit cbab8b870eea8430f5c9b465ce682c87c4900ee1 --dest dist/candidate-cbab8b8`
从 Git 独立导出，复用本地 Python 3.13.7、build 1.6.1、setuptools 84.2.1 与 wheel
0.48.0。wheel 240 条目，sdist 421 条目，发行文件与 RECORD 校验通过，
无需第三方运行依赖。下列摘要均为 SHA-256。

| 对象 | 摘要 |
|---|---|
| LabMoor-0.1.0.dev8-offline.zip | `974a43bc22e6949675091436467785e05c19f2da8886113014313441e914a731` |
| labmoor-0.1.0.dev8-py3-none-any.whl | `b4d57648ed6f7cb33a7e55cfa1c3bb66d86a9b9969018d2f37415345d993bddd` |
| labmoor-0.1.0.dev8.tar.gz | `77ba6e6fd4ed8cad7c385389fdbf21f3b5dfca9fa831604fecb1f30aedc0e0ca` |
| 安装后代码与静态资产 | `55d0b986c53eb59a2503c8b700fe0297c3270f0e8877280fb20d3322ffeac8b8` |
| 固定分类器 | `b7ea17b89b17090114cfacc5c10ca2bb88653351087ee1ab983381fb22b8d929` |

Windows 使用仓库外的短临时目录。WSL 为普通用户 Python 3.12.3，独立 Linux
文件系统解包。两端关闭第三方插件自动加载，使用 pytest 9.2.0，
`-B -X utf8 -m pytest -q --maxfail=8 --tb=short -p no:cacheprovider`。均退出 0。

| Git 导出环境 | 通过 | 跳过 | 另计子测试通过 | 用时 |
|---|---:|---:|---:|---:|
| Windows 3.13.7，-I | 2168 | 108 | 118 | 1082.74 s |
| WSL 主组，排除后三文件 | 2257 | 3 | 129 | 814.15 s |
| WSL 独立 -I，gate_e、gate_f、snapshot_linux | 16 | 0 | 0 | 99.48 s |

跳过项包括平台专属路径与运行条件。Windows 同一导出树的
`ruff check .`、`ruff format --check .`（624 文件）、`mypy src`（196 模块）、
`npm run build`（22 资产）、`npm test`（原研究工作台 Chromium）均退出 0。

## 安装版实际验收

下列安装验证使用独立应用与各自的新合成控制根，均退出 0。测试通过
`LABMOOR_TEST_PYTHON` 或各脚本的解释器参数绑定实际已安装包，校验构建身份。

| 场景 | 范围和结果 |
|---|---|
| S1、S7 通过 | 实际核对 ZIP 的 11 条目，Windows 从解包副本运行 Install-LabMoor.cmd，另测中文、空格和 & 路径。Windows、WSL 安装解释器运行 workbench.py 的 --check、--no-open、--status、--stop。交付试用根停机，任务数 0 |
| S2、S3 通过本机合成范围 | Windows Chromium 141 的 `node tools/controller-browser.mjs`，桌面和 390 px，4 次配对。16 项各 55 轮，取消 1、成功 15。选择 12 项，11 项进入统计，精确核对 605 行、JSON/CSV 摘要、13 份报告分页、重启和续至 200 轮。见[浏览器步骤](../P08/controller-browser.md) |
| S4 通过 | Windows `node tools/check-controller-mixed.mjs --require-wheel --expiry` 在同一服务下结合 GUI、CLI 和 3 个 stdio 客户端。竞争、撤销、真实 60 秒过期、断开重连和重启通过。3 项成功，272 条进度和 291 条范围内事件 |
| S4 客户端兼容通过 | 两系统 `tools/check-controller-mcp.py --require-wheel`，各 4 个进程、4 项、32 事件。Windows 增加 --codex 核对 9 个工具，另用 `tools/check-codex.py --legacy --python <安装解释器>` 核对原有 2/22/5。Codex 0.177.4 使用显式兼容初始化，未调用模型 |
| S5 分项 | [非 root WSL 回环传输](../P08/local-transfer.md)有独立实测。此次未将传输与安装版服务混用，未验证真实网络 |
| S6 通过已列范围 | 两系统运行 `tools/check-controller-upgrade.py --dev7-wheel <dev7> --candidate-wheel <dev8> --candidate-sha256 <dev8摘要>`，另在 Windows 运行浏览器 --restore-dev7。实际 8001 与 8002 互拒直接启动，旧库不变。新根 PAUSED，保留 2 次消费、3 轮指标及检查点，阻断 1 个旧队项，重置 1 项审批，撤销 1 项授权，另批新任务完成 |

另以 Windows `tools/check-coexistence.py` 提供[上次所列 dev6](dev7.md)和本版两个
实际 wheel 及摘要。research-3.4 合成账本双向验证包含发送围栏、512 KiB 日志、
32 MiB 检查点、MCP 权限与不兼容写者拒绝。dev7 旧记录的逐轮权重依据有限，
迁移不补造历史。仅允许新根恢复。无真实科研项目、GPU、远程生产资格。
