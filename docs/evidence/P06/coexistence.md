# 并列开发与兼容性记录

2026-12-19 UTC，起点 `f7cab0d35f009530ef5d569bf6d9dbba782fbe94`。本机、跟踪分支、
私有远端 main 一致，`git status --porcelain=v1 --branch` 仅有 `## main...origin/main`。
本次授权连续推进本机候选、隔离验证和普通推送。维护者验收另列。原 0.1.0.dev1
及其启动器、控制器、MCP 配置和现场部署保留。没有读取实际研究账本或复制其内容。

## 首轮候选 0.1.0.dev2

- R04、R19、R20、R21、R23。临时数据库复现[同列异约束及外来库问题](../../adr/0040-controller-coexistence.md)。
  新测试在修复前 15 失败、16 通过。现有 SQLite 语句集中到 `execution/layout.py`，
  事务入口和预检核对表定义、唯一约束、版本和审计，按原时机创建可选表。
  `test_controller_compatibility.py` 另覆盖移走、截断、链接、外来库、损坏与中断回滚。
- R01、R15、R16、R20。包内能力发现、可选只读快照、安装根短指纹、工作台版本与
  传输上限分别由 `test_capabilities.py`、`test_local_installer.py` 和
  `tools/workbench-browser.mjs` 验证。无新运行依赖。历史 Runner 和引导摘要保持不变。
- Windows 3.13.7，隔离的开发环境复用已有测试包。首次 `python -B -m pytest -q`
  为 1453 通过、100 跳过、118 子测试通过、2 失败。原因是临时目录设在 Git 树内，
  两个非 Git 选源用例被边界检查正确拒绝。将 TEMP/TMP 指向树外后，按上述三个文件
  加 `test_research_discovery.py` 重跑为 55 通过、2 项 POSIX 条件跳过。
  Ruff 检查与格式、mypy、`npm run build` 和 `npm test` 首轮通过。
  Chromium 141 桌面和窄屏使用合成控制端，检查诊断、离线流程与原有工作流。
- WSL Ubuntu 24.04 首次专项验证因归档遗漏历史 gates.md 文件 2 失败、149 通过。
  补齐后虚拟环境的解释器路径与 P02 原资格用例固定身份不同，6 失败后停止。
  不改断言。改用 `/usr/bin/python3.12` 后两个相关文件 20 通过、2 子测试通过。
  Gate E/F 单独在可隔离导入本轮源码的环境运行，8 通过。
  同一轮结构修复源码在 Linux 文件系统上以 `/usr/bin/python3.12 -B -m pytest -q
  --ignore=tests/test_gate_e.py --ignore=tests/test_gate_f.py` 完成其余回归，
  1546 通过、1 项 Windows 路径条件跳过、129 子测试通过。此轮尚未加能力查询。

下一步为双安装、完整回归和项目协作检查。未作现场、分布式或实机长时训练鉴定。
用户操作、限制与回退见[兼容矩阵](../../26-version-coexistence.md)。
