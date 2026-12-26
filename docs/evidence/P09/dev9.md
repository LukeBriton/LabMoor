# dev9 本机离线候选 · 2026-12-26 UTC

**candidate-released（仅本机），controller/1，schema 8003。**
唯一发行源码为 `6e17dc92776e2a1fb16b1b40e789121931b0fd7c`。
`dist/candidate-6e17dc9` 存放离线包、wheel、源码归档、校验和、安装器与说明。
`dist/Try-dev9-6e17dc9/App/Open-LabMoor.cmd` 启动独立空根。
`dist/preview-6e17dc9` 为安装版的调度、暂缓和排空截图。
12:49 UTC 复核 origin/main 为 `75906a4`，远端仍为 public。仅做本机发行，
没有推送、打标签、上传、启用发布或触发托管 CI。实验室访问与生产写入均为零。

## 来源与复验

`python -I -B -X utf8 tools/build-candidate.py --commit 6e17dc92776e2a1fb16b1b40e789121931b0fd7c --dest dist/candidate-6e17dc9`
从独立 Git 导出构包。Windows Python 3.13.7、build 1.6.1、setuptools 84.2.1、
wheel 0.48.0。wheel 242 条目、sdist 428 条目。文件、RECORD 和源码一致，
运行时没有第三方包依赖。下表为 SHA-256。

| 对象 | 摘要 |
|---|---|
| LabMoor-0.1.0.dev9-offline.zip | `4875f1dbca4a2e8ef2397520e7655b234482a71f3ca0b2e64ae628108e03c0f1` |
| labmoor-0.1.0.dev9-py3-none-any.whl | `e1129cdeae9fc5e79522d0d968eff377d86e2ce673be2bdf725e8ab9fa39d9c5` |
| labmoor-0.1.0.dev9.tar.gz | `40f4987b21398ca5e1a22bc4ff17f3de2f27bde2056585041881d43b4da6de99` |
| 安装后代码与静态资产 | `1b5f889732ddf2b26e2520250ac19f3ffde715f09b496691729c8508bf9adb9a` |
| 随包合成分类器 | `b7ea17b89b17090114cfacc5c10ca2bb88653351087ee1ab983381fb22b8d929` |

以下均从同一 Git 快照导出，关闭 pytest 外部插件自动加载。pytest 9.2.0，
`-B -X utf8 -m pytest -q --maxfail=8 --tb=short -p no:cacheprovider`，
Windows 使用仓库外临时目录。主组与单独的 -I 组互斥。跳过受平台条件限制。

| 环境 | 通过 | 跳过 | 另计子测试通过 | 用时 |
|---|---:|---:|---:|---:|
| Windows 3.13.7，-I | 2307 | 108 | 118 | 1234.75 s |
| 非 root WSL 3.12.3 主组，排除下列三文件 | 2396 | 3 | 129 | 911.78 s |
| 非 root WSL 3.12.3，-I，gate_e、gate_f、snapshot_linux | 16 | 0 | 0 | 105.00 s |

以上退出 0。Windows 对该导出树执行 `ruff check .`、`ruff format --check .`
（637 文件）、`mypy src`（198 个模块）、`npm run build`（22 项）、
`npm test`（旧研究工作台 Chromium）均退出 0。dev9 的调度与进程设计另见
[浏览器专项](../P08/scheduling-browser.md)和[故障注入](../P08/local-executor.md)。

## 安装版场景

测试绑定实际安装版的解释器、版本与代码摘要，各组使用单独临时控制根。
所有 GUI 分项在 Windows Chromium 141.0.7390.37。主工作台使用桌面和 390 CSS px。
表中未单列的问题均已退出 0。

| 场景 | 边界与结果 |
|---|---|
| S1、S7 通过 | 离线 ZIP 的 11 条目、内部校验和和构建一致。Windows 运行包内 Install-LabMoor.cmd，另测空格、中文和 & 安装路径。Windows、非 root WSL 新根均用 --check 校验，启动后可查状态和停机。WSL 另查诊断。试用根交付前 STOPPED、0 项任务 |
| S2、S3 通过合成流程 | `node tools/controller-browser.mjs`，4 次配对、16 项各 55 轮，12 项比较，200 轮独立续算、历史报告。另含暂缓项、依赖、排空、重开、CLI 与 GUI 修改冲突及第 128 次解除。关闭页面不终止计算，响应丢失后重放不重复入队 |
| S4 通过 | `node tools/check-controller-mixed.mjs --require-wheel --expiry`，GUI、CLI、3 个 stdio 客户端，真实过期 60 s，独立撤销、竞争和重启。4 次配对，3 项成功，272 条进度和 291 条范围内事件。Windows、WSL `tools/check-controller-mcp.py --require-wheel` 各 4 个进程、4 项、32 条事件。Windows 加 --codex 核对 9 个工具，未调用模型 |
| S5 分项 | `node tools/check-storage-numbers.mjs --require-wheel` 用单独的实际 wheel 测试环境，仅测试夹具可用本机 pytest。精确索引、定位、剩余 1 B 均通过，传输为合成事件。真实回环 SSH 见[独立验证](../P08/local-transfer.md)，本版没有联网派发 |
| S6 通过已列范围 | 两系统 `tools/check-controller-upgrade.py --dev7-wheel <dev7> --dev8-wheel <dev8> --candidate-wheel <dev9> --candidate-sha256 <摘要>`。两旧版与新版本均拒绝互相直接启动。原根未改，恢复根初始 PAUSED，原消费保留，1 项阻断、1 份审批重置、1 份授权撤销。二次恢复保留 JSON/CSV、3 条调度历史，3→5→7 轮前缀逐点一致。浏览器另跑 --restore-dev7 和 --restore-dev8 |

## 复验中暴露的两项问题

- 在纯运行时中直接运行旧 `check-codex.py` 测试驱动时报缺 pytest。改由隔离开发
  解释器执行 `tools/check-codex.py --legacy --python <安装解释器> --codex <本机客户端>`，
  仍指向相同 wheel 服务。Codex 0.177.4 的旧 2/22/5 工具、撤销和拒绝复验通过。
- 初次 dev6→dev9 的旧 `tools/check-coexistence.py` 在第 211 行拒绝 MCP 预算定义
  的差异。逐项核对 29 个工具，新检查器 `3f4196c` 严格确认完整的 ADR-0060
  变化与原有兼容区间。[独立检查器和实装结果](../P06/coexistence-numbers.md)
  覆盖 dev6、dev8、dev9 三对各两种启动次序，含 3.4 围栏、512 KiB 日志、
  32 MiB 检查点、授权和撤销。复验未改动冻结包，归档中的旧检查器仍会在该处拒绝。

历史包与本机试用均不具备生产切换、真实 GPU 或实验室链路资格。试用使用内置数据，
每项由独立的本机解释器计算。进程隔离没有提供内核级资源配额或同 UID 隔离。
旧根维护需独立停机与复核。原安装、原研究根及任何真实任务均未接管。
