# P08 · 续训、历史报告、诊断与旧版恢复的浏览器验证

2026-12-26 UTC，Windows，Python 3.13.7，Node 22.18.0，npm 10.9.3，
Chromium 141.0.7390.37。对应 [ADR-0055](../../adr/0055-local-controller.md)
与 [ADR-0059](../../adr/0059-offline-maintenance.md)。本机合成分类，真实
CPU、SQLite、回环 HTTP、CLI 与浏览器。每次运行使用新建的临时私有根。
浏览器阻止外部请求。未访问实验室服务器、其他人的任务或生产控制根。

两条 dev8 工作流最终使用同一份冻结源码，版本 `0.1.0.dev8`，schema 8002，
构建摘要为 `55d0b986c53eb59a2503c8b700fe0297c3270f0e8877280fb20d3322ffeac8b8`。
常规工作流与旧版恢复分别退出 0，均核实控制器停止。TypeScript、22 个本机资产、
浏览器脚本语法和 `git diff --check` 通过。此处的 dev8 为开发源码，安装版测试
应另记实际构建摘要。

## 复核

在已备好开发解释器、前端依赖与 Chromium 的仓库根运行。默认以已安装的解释器
启动服务，`--source` 显式选择本地源码。实测把开发中的 `src/labmoor` 复制到
临时只读用途的目录，在该目录用原仓库脚本的绝对路径运行，避免开发期间改变
服务构建身份。可选 `LABMOOR_TEST_SHOTS` 指向只存放合成截图的私有目录。

```powershell
$env:LABMOOR_TEST_PYTHON = (Resolve-Path .venv/p00q-dev/Scripts/python.exe).Path
npm run build
node --check tools/controller-browser.mjs
node tools/controller-browser.mjs --source
git diff --check
```

旧版恢复另需已经核对的 dev7 wheel。使用
[dev7 发行记录](../P09/dev7.md) 中独立记录的 wheel SHA-256，调用随包安装器，
将应用和空控制根安装到新的私有目录。下例的 `$Private` 是现有空目录。
测试脚本只使用该解释器，新建自己的旧根和恢复根。

```powershell
$Kit = "dist/candidate-55f5638"
$Sha = "f5d839dac04642d8e3d8eedc145e8ba685d51ec59c277578327b683ae4851d9c"
& $env:LABMOOR_TEST_PYTHON -I -B -X utf8 "$Kit/install-local.py" --local-cpu --initialize `
  --wheel "$Kit/labmoor-0.1.0.dev7-py3-none-any.whl" --sha256 $Sha `
  --app "$Private/App" --home "$Private/Unused"
$env:LABMOOR_TEST_DEV7_PYTHON = (Resolve-Path "$Private/App/Scripts/python.exe").Path
node tools/controller-browser.mjs --source --restore-dev7
```

## 结果

| 需求 | 实测 |
|---|---|
| R14、R15、R17、R30 | 16 个组合，55 轮，原服务确实受理入队后，浏览器测试主动丢弃该次 HTTP 回执。页面停用写入，重新读取仍仅有原来的一批。取消一项，关页后训练继续。共四次配对，旧页失效，重启后可重新读取 |
| R04、R14、R29 | 取消且没有检查点的任务不能续训。成功任务从 55 轮续至总计 200 轮，拒绝 55 和 201 的输入。新草稿单独审批再入队，暂停期间新任务记录数为零。运行后四页共 200 条，前 55 条与原任务逐字段一致。Run、Attempt 均改变。原任务记录及检查点未变。达到上限后续训禁用 |
| R15、R20、R29 | 未结束任务拒绝保存。保存 12 项任务，11 项计入、1 项缺失，4 组参数，605 条逐轮记录。逐项核对曲线与原值，重复保存返回原报告。重复导出不改变两文件摘要。独立读取 JSON 和 CSV，核对 SHA-256、CSV 行数、原任务逐轮记录和统计结果 |
| R15、R21、R28 | 另存续训报告，核对沿用的 55 轮及后续 145 轮，报告曲线可回到原任务。再由 CLI 保存 11 份单项报告，停服再启动。浏览器按 12 和 1 两页读取 13 份报告，从末页重开首份报告仍有 12 项 |
| R02、R15、R19 | 390 CSS 像素下先预览诊断再下载。预览与下载 JSON 一致，独立重算内部摘要。排队 15 项，已撤销授权的各角色活动计数均为零。核对未出现测试项目名、控制器 ID、服务实例 ID 或本机控制根。诊断仍含运行时间、版本、平台和计数，应私下保存 |
| R19、R21、R30 | 实际安装的 dev7 创建已完成任务、排队任务、草稿、有效批准和执行授权。停服后使用 dev8 备份，独立核对包摘要并验证，试恢复未创建目标。正式恢复产生新根并暂停调度。旧批准重置、授权撤销、排队任务阻塞。旧计划详情没有批准按钮，旧任务显示无法续训及重建方法，原 55 轮可读，保存报告提示旧版证据限制。复制参数后另存普通草稿，获得新运行环境摘要并独立批准，未额外入队 |

旧版单独回归使用 `git archive` 导出的 `55f5638` 源码和当前脚本
`--source --dev7`，原有 16 任务、三次配对、桌面和窄屏流程通过。该选项只适用于
8001，默认测试要求 8002 的新增功能。开发时先纠正了两个测试假设，普通比较页
按单项移除选择，诊断中的活动授权数按角色分组。没有修改服务返回值来满足测试。

## 范围

本轮修改原工作台的 controller、planner、monitor 模块、样式、类型和
`tools/controller-browser.mjs`。只验证本机候选的指定流程，不代表 SSH 任务恢复、
真实 GPU 训练、任意自定义模型检查点、异机迁移或长期无人值守运行已经通过。
