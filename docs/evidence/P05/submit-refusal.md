# P05 · 显卡准入拒绝的原尝试核验

2026-12-23 UTC。起点 `aa38531`，`git status --short -b` 为 `## main...origin/main`，无其他改动。
授权限 [ADR-0048](../../adr/0048-submit-refusal.md) 的本机修复、测试、原根切换及该条历史预留的恢复。
原有实验按单独授权继续。无额外远端安装、账本清空、历史改写、发布或推送。

## 范围和复现

预检与实际提交之间的负载可以变化。合成双卡用例先让真实预检成功，再给 submit
返回绑定原请求的准入拒绝。原实现两项均停在 AMBIGUOUS。现有实现先保留发送后的
未决记录，在原写锁内校验否定回包。历史项另行预览和确认。

| 需求 | 用例与观察 |
|---|---|
| R04、R07、R14 | `test_research_refusals.py` 覆盖单次发送、重复进入、原计划不能重放、失联及受理后的同名错误保持预留 |
| R13、R19 | 同一归档下两种早期拒绝均释放双卡，未编造事件。其他错误继续保留。终态不可再远程操作 |
| R20、R23 | 合成 CLI 先预览，再构造两次原尝试状态查询失败。旧摘要失效，新摘要核对成功。全程禁止产生 SSH |
| R21、R24、R28 | 原审计前缀不变，增加两条审计。来源、传输、回复、绑定、归档、预检及历史缺失或不一致时停止。核销后删除传输凭据的合成用例会报告核验失败 |
| R13、R21 | 计算预留已释放，声明总量和源码、元数据费用保留。无可测的远端留存目录。原始证据随原控制根保留 |

## Windows 验证

- `python -m pytest -q tests/test_research_refusals.py` 通过 24 项。两项正例在修改之前复现。
- `python -m pytest -q` 通过 1,762 项、118 个子测试，跳过 106 项，用时 652.38 秒。跳过项未计入通过。未执行 Linux CI。
- `python -m ruff check .`、`python -m ruff format --check .`、`python -m mypy src`、`git diff --check` 通过。格式核对 541 份文件，类型检查覆盖 172 份源码。
- 从受控源码副本运行 `python -I -B -X utf8 -m build --wheel --no-isolation`，复用本机开发依赖。0.1.0.dev6 私有候选 wheel SHA-256 为
  `2bdcd9b1494ea4730c1fd63cfd3564a2133451ae84e1751c6a5d3d3c4b7a06f1`。
  排除打包元数据后 208 个成员，较原包增加 1 份、修改 12 份研究模块。其余成员逐字节一致，未改 Runner。
- 在隔离 Python 进程中将新安装的 site-packages 置于首位，断言模块来源。用 pytest 清空测试 pythonpath 设置，仅针对合成夹具运行。拒绝、HTTP、端口、重新配对、备份共 69 项通过，1 项跳过。双卡、限额、恢复、核验、用量与存储预算共 96 项通过，2 项跳过。此两组复测不计入全套累计数量。

## 原控制端现场核对

1. 旧应用运行 `research check-controller` 和 `research verify`。175 项历史核验通过，6 个部署，schema 1，无迁移。确认旧工作台和其他写操作停止，保留原应用。通过 `research backup` 预览、确认及 `backup-check` 核对 290 份文件，包含 144 份源码和 3 份 Runner 归档。备份不含大对象。
2. 使用 `tools/install-local.py --wheel … --sha256 … --app … --home … --expect-controller …` 安装到新应用目录，保持原控制根。新启动器 `workbench.py --check` 成功。切换前后指纹、所有历史条目、预留与部署均一致，核验与仪表板只改变查询时间。没有交替使用新旧应用派发。
3. 已按授权在本机执行一次 `research reconcile-refusal --run … --json`，人工核对 run、attempt、原计划、证据、双卡、错误码和仅释放计算预留。确认后原记录从 AMBIGUOUS 转为 REJECTED，保留两次历史状态查询失败，未发远端请求。
4. 单项与全局 `research verify` 均通过。仪表板和核验结果逐条对比，其他 174 项未变，三项在训作业仍保留。后续单独刷新原节点，新的双卡预览因真实负载和显存不足继续等待，未复用旧批准。

## 风险和待办

仅验证固定的 research-3.4 归档和受信单写者。常规备份不能代替完整传输日志。
新 Runner 或其他拒绝必须重新审阅。现场核验基于自然发生的一次原始拒绝，没有主动制造共享资源争用。
无轮换部署、无实机故障注入。未做 Linux 安装互测、完整浏览器回归、合并或发布。
保留提案，等待维护者审阅，未标记 accepted。

## 变更文件与当前 git 状态

```text
## main...origin/main
 M docs/23-research-workbench.md
 M docs/adr/README.md
 M src/labmoor/research/actions.py
 M src/labmoor/research/commands.py
 M src/labmoor/research/control.py
 M src/labmoor/research/fences.py
 M src/labmoor/research/limits.py
 M src/labmoor/research/readmission.py
 M src/labmoor/research/records.py
 M src/labmoor/research/route_recovery.py
 M src/labmoor/research/route_registry.py
 M src/labmoor/research/usage.py
 M src/labmoor/research/verification.py
 M src/labmoor/research/views.py
?? docs/adr/0048-submit-refusal.md
?? docs/evidence/P05/submit-refusal.md
?? src/labmoor/research/refusals.py
?? tests/test_research_refusals.py
```
