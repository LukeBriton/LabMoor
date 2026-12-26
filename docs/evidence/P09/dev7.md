# dev7 本机离线候选 · 2026-12-26 UTC

**candidate-released（仅本机），controller/1，schema 8001。**
`55f563853fccfaca492eb21978c00ac07c5b9df8` 为唯一发行源码。发布目录
`dist/candidate-55f5638` 包含压缩包、独立 wheel、sdist、启动安装器、三份操作说明、
构建清单与校验和。浏览器样例在同级 `preview-55f5638`，仅有合成结果。
二次复核仍为 public，未向 GitHub 推送、打标签、上传或主动触发托管 CI。
原 main 未切换，现场访问、生产切换与真实远端任务为零。

## 核对安装

从该提交用已有 Python 3.13.7、build 1.6.1、setuptools 84.2.1、wheel 0.48.0
执行 `python -I -B tools/build-candidate.py --commit 55f563853fccfaca492eb21978c00ac07c5b9df8 --dest dist/candidate-55f5638`。
构建脚本从 Git 导出、检查发行文件及 RECORD，未下载依赖。以下均为 SHA-256。

| 对象 | 摘要 |
|---|---|
| LabMoor-0.1.0.dev7-offline.zip | `684b291a4cee92181cb77c35b5c409b2a8401558bcae9d7dcdd32bb23d074fe1` |
| labmoor-0.1.0.dev7-py3-none-any.whl | `f5d839dac04642d8e3d8eedc145e8ba685d51ec59c277578327b683ae4851d9c` |
| labmoor-0.1.0.dev7.tar.gz | `96642673c9ac0058ae5eb69e746cd7b8970347da45da91d0414f7775d97a0b71` |
| 安装后的代码与静态资产 | `38fd3090c79d76ca424643d5c6cf9548f084c93928069832de9e4aef2b358c60` |
| 合成训练源码 | `b7ea17b89b17090114cfacc5c10ca2bb88653351087ee1ab983381fb22b8d929` |

按压缩包所附 27–29 号文档启动。Windows 使用新私有目录与系统已有 Python，
实际解压并运行 `Install-LabMoor.cmd`，含中文、空格和 & 的目录通过。
安装版解释器分别执行 `-I -B -X utf8 workbench.py` 的 `--check`、`--no-open`、
`--status`、`--stop`，逐一退出 0。免打开模式输出的是配对文件位置，验证程序首次
将其误作 JSON，已重新核对状态、重开并确认停机。非 root WSL Python 3.12.3 与
Windows 分别完成干净 wheel 安装、构建身份核对和上述服务生命周期。

## 安装版闭环

- S1–S3 与 S7。Windows 用安装后的解释器和私有配对文件运行
  `node tools/controller-browser.mjs`，Chromium 141.0.7390.37，桌面与 390 CSS px。
  三次配对，非法网格拒绝，真实入队后丢弃客户端确认，再试没有重复任务。
  共 16 项、目标各 55 轮，一项取消，15 项成功，最终 886 条事件。关闭客户端、
  重开、曲线翻页、12 项比较、JSON 和 CSV、离线提示、旧标签拒绝、暂停及停机均通过。
- S4 分项。两系统分别用 `tools/check-controller-mcp.py --require-wheel`
  测试四个实际进程、两个项目、4 项任务、32 个事件。Windows 另传 `--codex`
  验证隔离 Codex app-server。用 `tools/check-codex.py --legacy --python <安装解释器>`
  核对旧工具集 2/22/5。本机 Codex 0.177.4 需要显式 legacy 初始化模式。
  未接模型，未配置全局客户端。本次 GUI 与多 MCP 进程在不同临时根分项验证。
- S6 部分。由 `75906a4` 构建 dev6 wheel，摘要
  `67377eac5cc3895b6aad2e6382a6632de0e28d4d6865ae2ce5c2837b1c76d823`。
  Windows `tools/check-coexistence.py` 分别提供两个 wheel 和各自 SHA-256，
  双向历史 research-3.4 核对通过，含一次发送围栏、512 KiB 日志、32 MiB 检查点、
  MCP 范围和未来写者拒绝。合成账本及回执不构成真实 Runner 或 GPU 资格。
  S5 的独立[回环传输验证](../P08/local-transfer.md)在打包后增加，不计入此 SHA。

## 完整回归与问题处理

Git 导出目录运行 `ruff check .`、`ruff format --check .`（598 个文件）、
`mypy src`（191 个源文件）、`npm run build`（22 个资产）和 `npm test`
（原工作台 Chromium）均退出 0。使用 pytest 9.2.0，关闭第三方插件自动发现，
`-q -p no:cacheprovider --tb=short`。首轮并非全绿，分别记录如下。

| 环境 | 首轮实测 | 定位与复跑 |
|---|---|---|
| Windows 3.13.7，独立解释器 -I -B -X utf8 | 2039 通过，107 跳过，另 118 子测试通过，2 失败，1197.40 s，退出 1 | TMP 被设在仓库内。非 Git 发现按规则拒绝 .git 祖先，两个 discovery 测试预期不同。恢复仓库外默认临时目录，在同 SHA 重跑 discovery、selection、requalification 三文件，31 通过 2 跳过，退出 0 |
| WSL 非 root 3.12.3，主组 | 2128 通过，3 跳过，另 129 子测试通过，1 失败，964.84 s，退出 1 | requalification 夹具在请求审计前写结果时间，跨秒即被次序校验拒绝。同 SHA 该文件重跑 11 通过，退出 0。固定时钟可稳定复现，后续只修正夹具顺序并加回归，Windows 及 WSL 分别 12 通过，退出 0 |
| WSL 非 root 3.12.3，单独解释器 -I | 16 通过，91.84 s，退出 0 | 仅 gate_e、gate_f、snapshot_linux。主组显式排除这三文件，旧 Runner 摘要未变 |

首轮与复跑不可相加。尚无此 SHA 的全量一次性零失败记录。候选仅用于本机合成试用，
不自动续算或迁移，不在旧根运行，不能接管生产任务。后续版本须按各自的清单复验。
