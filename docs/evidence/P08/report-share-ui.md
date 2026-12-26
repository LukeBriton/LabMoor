# P08 · 单份历史报告的限时只读授权

2026-12-26 UTC，Windows，Python 3.13.7，Node 22.18.0，npm 10.9.3，
Chromium 141.0.7390.37。对应 [ADR-0067](../../adr/0067-frozen-report-access.md)
的操作员工作台范围。使用独立固定的开发源码 `0.1.0.dev13`、schema 8006，
最终复测构建摘要为
`b1d707f667c4f41a61b379b8d8139752ca49a11eadfe4c33a141cdfd3583af63`。

## 实测环境

在忽略的独立目录内固定 `src/labmoor`，保留工作树脚本路径。每次运行使用新的私有
控制根、一次性配对页、临时浏览器配置和合成任务，结束时核对服务已停止。
真实 CLI、CPU 训练、SQLite、回环 HTTP 和 Chromium 完成全部操作。脚本阻止网页
发起非本机请求，不代答 API。无实际项目内容，不打开日常工作台或实验室机器。

复核需备好 Node、项目依赖及可运行的 Chromium。源码模式以当前目录的
`src` 为应用来源。PowerShell 下可运行以下命令。

```powershell
$env:LABMOOR_TEST_PYTHON = (Resolve-Path .venv/p00q-dev/Scripts/python.exe).Path
npm run build
node --check tools/controller-browser.mjs
node --check tools/check-controller-mixed.mjs
node --check tools/measurements-browser.mjs
node --check tools/check-report-share.mjs
node tools/check-report-share.mjs --source
git diff --check
```

本次 TypeScript、24 项工作台资产与模块图、四个脚本语法及空白检查通过。
单份报告专项浏览器脚本两次运行均退出 0。第二次包含窄屏标识折行、时区切换
保留共享时长、分页焦点与诊断计数检查。原运行和复测均用独立控制根。

如需保留截图，运行前将 `LABMOOR_TEST_SHOTS` 指向新建私有空目录的绝对路径。
本次复测生成 8 张 `local-share-*.png`，包含隔离样例的本机授权引用，只留在本机。
可用 `LABMOOR_CHROMIUM` 指向预先安装的受信浏览器，否则使用 playwright-core
默认浏览器。候选安装核验需另设 `LABMOOR_TEST_PYTHON` 为安装目录内解释器绝对路径，
再执行 `node tools/check-report-share.mjs --require-wheel`。该模式核对 wheel
元数据、候选版本、解释器前缀、实际包位置及服务构建摘要。

## 需求与证据

| 需求子集 | 浏览器和本机台账检查 |
|---|---|
| R15、R29 | 同一合成项目的两个种子与两档学习率组成四个 CPU 任务，每项 12 轮，全部成功。保存两份不同报告，分别有 48 和 24 条逐轮记录。核对原有配对入口和报告摘要 |
| R02、R15、R16 | 项目表单角色仍只有 read、prepare 和 execute。单份报告入口只出现在历史详情。确认时列出原报告 ID、完整 SHA-256、纳入与缺失数量、可读范围、期限及不可收回的披露风险 |
| R15、R20、R30 | 0、1441 和小数分钟不通过表单检查。以 1 分钟核对后返回，授权请求数、记录和事件游标均未变化。确认前须勾选范围。切换时区不清空已填时长 |
| R16、R20、R30 | 在 1440 与 390 CSS 像素下分别授权 15 与 1440 分钟。核对每个请求只含请求键、项目、角色、秒数、报告和原摘要。CLI 读回的期限及 snapshot 与相应报告一致，没有单计划许可 |
| R15、R30 | 两份报告授权之间插入 20 份项目只读授权。总计 22 份，第一页 20 份、第二页 2 份。前后翻页核对所有引用和顺序，网页仅按 limit 20 及上一页游标请求。授权项可回到对应原报告 |
| R02、R21、R30 | 第二页撤销前核对引用和完整摘要。返回后无写请求，游标不变。确认撤销后第一份绑定仍可核对，另一份报告授权不变，诊断中有效报告授权从 2 降到 1，项目只读仍为 20。诊断不含被撤销授权引用 |
| R19、R30 | 网页确认期间独立 CLI 先行撤销剩余报告授权。网页提交收到 GRANT_DENIED，保留旧画面、停用写入。显式刷新后显示已撤销，没有自动重试。报告授权有效计数为 0，原报告内容和另一份报告摘要未变 |

## 变更与限制

更新 `workbench/static/controller.js`、`monitor.js`、`planner.js` 和 `styles.css`，
补齐 `tools/workbench.d.ts` 与三个原有浏览器脚本，新增 `tools/check-report-share.mjs`。
8006 使用游标分页，8001–8005 沿用无参数列表。旧版运行开关保留，
8005 的 dev11 与 dev12 独立指定，主浏览器脚本支持
`--restore-dev11` 和 `--restore-dev12` 并在恢复后核对历史摘要、取消授权。

本记录限于开发源码和操作员浏览器专项。旧候选恢复、完整混合客户端和指标导入
回归、安装包检查另记。未将浏览器授权结果作为受托 MCP 可读字段、到期拒绝、
系统账号隔离或真实科研效果的证据。未接触生产环境与外部模型。
