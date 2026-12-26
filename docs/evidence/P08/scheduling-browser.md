# P08 · 单项调度与跨版本恢复的浏览器验证

2026-12-26 UTC，Windows，Python 3.13.7，Node 22.18.0，npm 10.9.3，
Chromium 141.0.7390.37。对应 [ADR-0062](../../adr/0062-controller-scheduling.md)、
[ADR-0061](../../adr/0061-local-executor.md) 和
[ADR-0059](../../adr/0059-offline-maintenance.md) 的本机合成研究范围。

测试将开发中的 `src/labmoor` 复制到独立临时目录，冻结代码和静态资源以免并行开发
改变运行中的构建。使用仓库内脚本的绝对路径及新建的私有控制根，启动真实控制器、浏览器、
分类器进程和 CLI，数据写入 SQLite。浏览器只允许本机配对页面、回环 HTTP 和内存下载。
版本 `0.1.0.dev9`，台账 8003，开发构建摘要
`33e43754136a43fc8c8a7784a8812df29894879124546faf0d057184d69a0881`。

常规流程、从 dev7 恢复和从 dev8 恢复均退出 0，均核实控制器停止。常规流程
完成 4 次配对、16 项参数网格、取消 1 项、12 项对比、续训至 200 轮和 13 份报告分页。
TypeScript、22 个本机资产及其模块图、测试脚本语法和空白检查均通过。

## 复核

下例在具备开发解释器、前端依赖和 Chromium 的仓库根执行。
`$Dev7` 和 `$Dev8` 为已独立核验的旧安装目录，来源分别见
[dev7](../P09/dev7.md) 和 [dev8](../P09/dev8.md)。脚本为每次恢复新建旧版测试根，
不使用安装时创建的控制根。dev8 的正向续训检查要求新旧 Python 构建与内置分类器一致。

```powershell
$env:LABMOOR_TEST_PYTHON = (Resolve-Path .venv/p00q-dev/Scripts/python.exe).Path
npm run build
node --check tools/controller-browser.mjs
node tools/controller-browser.mjs --source
$env:LABMOOR_TEST_DEV7_PYTHON = (Resolve-Path "$Dev7/Scripts/python.exe").Path
node tools/controller-browser.mjs --source --restore-dev7
$env:LABMOOR_TEST_DEV8_PYTHON = (Resolve-Path "$Dev8/Scripts/python.exe").Path
node tools/controller-browser.mjs --source --restore-dev8
git diff --check
```

当前脚本默认检查 8003。省略 `--source` 时使用已安装的应用解释器。
使用 `git archive` 独立导出的 `55f5638`、`cbab8b8` 另做旧版回归，
分别运行同一仓库脚本的 `--source --dev7`、`--source --dev8`。
两个旧版的 16 任务、55 轮、桌面与 390 像素流程均退出 0，分别配对 3、4 次。
dev8 还核对了归档与续训。原流程详见[浏览器验证](controller-browser.md)。

## 实测结果

| 范围 | 观察与断言 |
|---|---|
| R14、R15、R29 | 暂停后入队 16 项并取消一项。项目与排队状态组合筛选得到 12 和 3 项。跨页各选一项，切至仅暂缓，再解除暂缓，页外已选数由 1 变为 2。清空筛选后原勾选仍在。验证 320、390、768、930、1024 和 1440 CSS 像素宽度下暂缓列表无页面横向溢出 |
| R14、R17、R20、R30 | 审阅返回不写入。单项优先级从 5 调至 9 并暂缓，计数为 14 项就绪、1 项暂缓，总占用 15。下一次确认框打开期间，另一 CLI 把该项改为 8 并继续暂缓。浏览器只发一次旧版本请求，显示 `SCHEDULE_CONFLICT`，重新读取后与 CLI 一致。详情页释放并改为 7，全局仍暂停，审批优先级仍为 5 |
| R14、R21、R30 | 第二项目单独暂缓前置项，另有一项等待它、一项可独立执行。停服并在同根重启后，控制器身份相同、实例不同，前置项含调度信息逐字段一致。恢复后排空，独立项成功，服务回到暂停，仍有暂缓及等待各一项 |
| R04、R14、R29、R30 | 单项经浏览器暂缓后，再在同一测试解释器内调用 126 次 CLI 入口，逐次写入新的调度版本。第 127 版保留暂缓时按钮禁用。第 128 次调整解除暂缓后，调度只读，全局仍暂停。显式恢复后，两项均成功，队列占用归零。前置项 Run、Attempt 和计划 ID 不变，调度优先级为 0，复制参数和续训草稿默认值均为原审批值 4 |
| R19、R21、R30 | dev7 和 dev8 已安装应用分别生成真实 55 轮历史、排队项、草稿、已批准计划与执行授权。停机备份、核对摘要、试恢复及正式恢复到各自新根。新根处于暂停，队列占用为零，原排队项阻塞，原批准重置、授权撤销。复制参数并独立批准，没有额外入队，旧根仍停机 |
| R04、R15、R29 | dev7 的旧计划缺少运行环境证据，不能批准或续训，报告提示旧记录限制。dev8 的旧计划可重新审阅，必须重新勾选确认，续训入口可用。原 dev8 报告查询结果与迁移前逐字段一致，浏览器从历史列表打开同一份报告 |

开发中纠正了测试对首页项目筛选的假设。进入总览会重置项目范围，返回任务中心后
先显式选择第二个项目，再核对该项目的 3 项成功记录。全局队列计数始终包含全部项目。

## 边界

改动涉及 `controller.js`、`monitor.js`、`planner.js`、`styles.css`、
`tools/controller-browser.mjs` 与本文，配套契约见 `tools/workbench.d.ts`。
覆盖操作员工作台的本机演练，浏览器只核对每 8 次领取的顺序说明，实际排序另由服务测试覆盖。
未访问生产控制根、实验室网络、SSH 或真实 GPU。发行安装包与其他平台的资格单独记录。
