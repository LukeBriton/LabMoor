# dev18 本机离线候选 · 2026-12-27 UTC

**candidate-released（本机）**。冻结 `69ad44d152103074238d240690f11c040f324c7f`，
controller/1，local-cpu，SQLite 8009。相对 [dev17](dev17.md) 发证点
`7117c4a` 共 25 个提交含合并，72 个文件，清单用
`git diff --name-status 7117c4a..69ad44d`。维护者尚未验收。
仓库可见性为公开，本轮只交付本机包，未推送、发布或触发托管 CI。

## 启动、观察和升级

- 在 `dist/Try-dev18-69ad44d` 打开 `App\Open-LabMoor.cmd`。
  或将离线 ZIP 解到全新私有目录，先核对 SHA-256，再运行 `Install-LabMoor.cmd`。
  从 `START-HERE.html` 可打开含 12 章的离线手册，支持键盘、查找和打印。
  `App\Manage-LabMoor.cmd` 可查看状态、停机及演练恢复。关闭浏览器不会停机。
  本次安装验证经历 ONLINE 和 STOPPED，最后空练习根已停机，所有任务用独立合成根。
- 在同一计划至少选两个种子。对已入队的普通网格查看[进度和目标](../../38-plan-watch.md)，
  核对每项运行、已完成和未完成的原因。只有全部成功、运行证据完整且共同种子满足要求时
  才判定目标是否达到。阈值按千分之一输入。达到阈值不会自动停机或重投任务。
- 需要受限协作时，仅向一个本机客户端签发一份绑定计划、指标和阈值的短期 `watch`。
  该角色仅有健康检查、状态和曲线三项工具。撤销或过期后访问关闭，其他授权独立。
  配置和操作见 [MCP 指南](../../28-controller-mcp.md)。
- **从 8001 至 8008 必须安排停机窗口**。用原应用暂停并等候在途结束，
  确认 STOPPED，保留原应用与原根。用新应用[停机备份、核验、预演](../../30-controller-backup.md)，
  只向不存在的新目录恢复。恢复后保持暂停，旧队列阻塞，撤销旧授权并重审未消费批准。
  回退请重新启用原应用与原根，两份历史不可并行派发。
- 研究模式仍使用已有 v1 台账与原 Runner。新观察角色不能接管 SSH 作业。
  未切换正式应用，未更新任何现场部署。站点情况见[本轮台账第 29 节](../P08/journal.md)。

## 身份与复建

```powershell
$Revision = "69ad44d152103074238d240690f11c040f324c7f"
& $DevPython -I -B -X utf8 tools/build-candidate.py --commit $Revision --dest $NewDirectory
```

Windows Python 3.13.7、build 1.6.1、setuptools 84.2.1、wheel 0.48.0。
两次同工具链独立复建的 24 个文件逐字节一致。核对外层 SHA256SUMS、离线包 21 项
摘要、实际安装身份与 RECORD。wheel 清单 273 项、sdist 524 项。产物在
`dist/candidate-69ad44d`，未经其他工具链的可复建性验证。

| 交付 | SHA-256 |
|---|---|
| LabMoor-0.1.0.dev18-offline.zip | `f4bfb24aba67b1cdc96cbfbd0be00a8050f9aed170eca3826e917e1f582705bf` |
| labmoor-0.1.0.dev18-py3-none-any.whl | `3e2241f88e37e72b4c2365bb39b0ff3fcd0bda07179928a43b89efec534e40ef` |
| labmoor-0.1.0.dev18.tar.gz | `02db82b625df33b42016697122973e8f0ba54775a3423027cf55acbcd9c32e03` |
| 代码及静态资源 build | `eb7f2aaab639a26e4141e9643d35cfa56e3d5ffb51259e07177eeb6bfd77e115` |
| 内置分类程序 | `b7ea17b89b17090114cfacc5c10ca2bb88653351087ee1ab983381fb22b8d929` |
| git archive 的完整测试 tar | `e35840de6bfe0db04177aa64158ecf46bb5c50cc7ee99af30c3f7440c03199a9` |

与 dev17 比较，wheel 中 research 98 件、execution 10 件、snapshot 7 件、
scheduling 11 件逐一相同。research-3.1 至 3.4 原归档重建 SHA-256 逐项匹配
[dev17 身份表](dev17.md#构建与身份)。不修改远端 Runner，不改变旧协议。

## 本机构建验证

下列结论只适用于所述环境和合成数据。跨服务、进程和安装使用独立临时根。

| 场景 | 结果与范围 |
|---|---|
| S1 启动 | 通过。Windows 批处理离线安装与 WSL 独立安装均核对版本、服务、停止。混合客户端发现同一服务 |
| S2 实验 | 内置分类器通过。操作员创建、批准、运行、逐轮查看和取回报告。观察流程 10 项任务，筛选流程 15 项、4 指标、2 报告，转换后核对 6 行两条曲线 |
| S3 后台 | 本机通过。关闭客户端、失联后阻止旧写、重开服务重新配对、跟踪原计划，核对持久队列、回执与观测。未做现场断电 |
| S4 协作 | 通过。4 个客户端、4 次配对、4 项任务，限定一次批准，实等 60 秒到期。独立观察测试 2 个客户端、4 项任务、32 个点，核对 MET 与 MISSED、单独撤销 |
| S5 同步 | WSL 非 root 回环通过。双地址 OpenSSH 原 Attempt 一次提交，验钥错误与断线拒绝。对象 33,619,969 B 在 32 MiB 处中断，续传 65,537 B。源变化拒绝发布，退出 255 后要求核对身份，文件组 52 通过 |
| S6 恢复 | 通过。Windows 和 WSL 各从 dev7 至 dev17 共 11 个实际版本迁至 dev18，两次隔离恢复与原应用回退。dev17 与 dev18 两个方向另核对 v1 研究台账、未决提交、分段续取及授权 |
| S7 发行 | 本地离线包通过。手册及启动器实测，Windows Tk 控件、备份预演和恢复通过，WSL 无 Tk 按预期拒绝。无私有发布目标 |

## 复验命令和限制

- 对冻结 tar 在 Windows 与非 root WSL Ubuntu 24.04 运行
  `python -B -X utf8 -u -m pytest -q --maxfail=8 -o tmp_path_retention_policy=failed --tb=short -p no:cacheprovider`，
  关闭插件自动加载。Windows 加 `-I`，3337 通过，108 跳过，另 118 个子测试通过，
  1973.12 秒。WSL Python 3.12.3 主组 3417 通过，12 跳过，另 129 个子测试通过，
  1667.89 秒。主组排除的 test_gate_e.py、test_gate_f.py、test_snapshot_linux.py
  在专属 venv 加 `-I` 另跑 16 通过，137.26 秒。跳过主要是平台权限、文件和信号差异。
- Windows `ruff check src tests tools`、`ruff format --check src tests tools` 覆盖
  424 个文件，`mypy --strict src/labmoor` 覆盖 223 个模块。`npm run build` 检查 28 个
  静态资产和模块依赖，`npm test` 覆盖独立研究工作台。均退出 0。
- Chromium 141.0.7390.37。`LABMOOR_TEST_PYTHON` 指安装版，`LABMOOR_TEST_SHOTS`
  在独立目录。运行 `node tools/controller-browser.mjs`，另传 `--restore-dev17`
  用旧安装复验 8008 历史。`node tools/check-manual.mjs --kit <目录>` 核对 58 段代码、
  238 个静态链接、320 / 390 像素、暗色和打印。`tools/*.mjs --require-wheel` 运行
  check-plan-watch、check-screening、check-controller-mixed（另传 `--expiry`）、
  check-plan-review、check-grid-templates、check-report-share、measurements-browser、
  check-alignment。均退出 0。本机 `dist/preview-69ad44d/index.html` 选取 22 张实测图。
- 两端安装版 `python -I -B -X utf8 tools/check-名称.py --require-wheel` 运行 watch-mcp、
  trainer-history、controller-desktop、controller-mcp、report-mcp、review-mcp、template-mcp、
  controller-series、alignment。模板组使用固定 dev14、15、17 旧模块，检查 8006 至 8009。
  WSL 桌面项使用 `--expect-unavailable`。Windows 给 watch、controller、report MCP 传
  `--codex`，隔离 Codex 验证观察 3、execute 10、submit 8、报告 4 项工具。
  另以 `tools/check-codex.py --legacy` 验证 2 静态、22 共享、5 受托工具。
  无在线模型调用。WSL 回环使用 `tools/check-local-transfer.py` 和 `tools/check-routes.py`。
- 升级使用 `tools/check-controller-upgrade.py --devN-wheel ... --candidate-wheel ... --candidate-sha256 ...`。
  两代研究应用另用 `tools/check-coexistence.py` 传两个 wheel 及独立摘要。
  前期 Windows 临时目录与模板撤销测试异常及后续复验见[开发记录第 32 节](../P08/journal.md)。
  无托管、真实 GPU、DDP、任意框架训练或现场验收结论。
