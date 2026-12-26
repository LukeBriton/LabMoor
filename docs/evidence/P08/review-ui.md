# P08 · 草稿送审与审批撤回工作台

2026-12-26 UTC，Windows，Python 3.13.7，Node 22.18.0，npm 10.9.3，
Chromium 141.0.7390.37。对应 [ADR-0069](../../adr/0069-plan-review.md)。
开发源码 `0.1.0.dev15`，schema 8007，复测构建摘要
`62402a8b6e7c55ac2ebaa67e2a14a64588f11836de74ba6e6e9d6565d230815d`。

## 复核方法

使用已有 Node 依赖和受信浏览器。源码模式使用当前目录的 `src`。
PowerShell 中运行以下命令

```powershell
$env:LABMOOR_TEST_PYTHON = (Resolve-Path .venv/p00q-dev/Scripts/python.exe).Path
npm run build
node --check tools/check-plan-review.mjs
node tools/check-plan-review.mjs --source
git diff --check
```

本次在忽略目录中独立固定源码，脚本仍取自原工作树。实际 CLI 与浏览器分别连到
同一私有合成根，所有交错操作仅走本机控制器。每次测试新建控制根和浏览器会话，
使用暂停调度的真实队列与持久台账，不代答接口。测试末尾确认服务已停止。

`LABMOOR_CHROMIUM` 可指向已有浏览器，否则使用 playwright-core 默认浏览器。
`LABMOOR_TEST_SHOTS` 可指向新建私有空目录的绝对路径，生成 `local-review-*.png`。
本次复测保留 11 张本机样例，含合成计划与项目引用。安装侧另使用安装目录内解释器
绝对路径设置 `LABMOOR_TEST_PYTHON`，执行 `node tools/check-plan-review.mjs --require-wheel`。
此模式还会核对发行元数据、实际包位置、解释器前缀及构建。

## 已验证范围

TypeScript、25 项资产和模块图、脚本语法与本次改动的空白检查通过。
浏览器专项两轮退出 0，覆盖 1440 和 390 CSS 像素、明暗主题及键盘查找。
第二轮将关闭后果提前到核对框首屏，调整窄屏标识和按钮排列。

| 需求子集 | GUI 与独立 CLI 结果 |
|---|---|
| R15、R20 | 两个项目共 14 份初始草稿。按项目和状态筛选，第一页 12 项，第二页 1 项。输入精确 ID 返回首屏，切换到另一登记后无匹配。总览入口可定位创建较早的已送审计划 |
| R16、R23、R30 | 送审和关闭需要选择固定目的或原因并显式确认。取消送审时事件游标不变，取消拒绝时原计划不变。正式送审后重读 REQUESTED，未创建任务。拒绝后保留目的与关闭原因，详情不可再批准。复制参数生成独立的第 15 份草稿 |
| R19、R23、R30 | 审批弹窗开启后，独立 CLI 先送审。网页携带旧版本批准，收到 REVIEW_CHANGED，重新读取当前计划，不重交。再次核对后批准，单计划委托引用相同审批版本。手动撤回批准后原期限为空，授权记录仍在，未创建任务 |
| R19、R20、R30 | 网页核对撤回期间 CLI 先入队，旧撤回返回 ALREADY_CONSUMED。另一计划的网页核对入队期间 CLI 先撤回，旧入队返回 REVIEW_CLOSED。两者均显示最新状态。另一次网页入队成功。核对审批、入队、单计划委托、送审与关闭请求中所见版本、计划及摘要，未触发任务取消或撤销授权 |
| R15、R30 | 停服再启动同一控制根并重新配对，逐一核对七种状态筛选与 CLI 结果。15 份计划及 2 项排队任务完全一致，无重复动作。检查事件文案及历史报告、指标文件、诊断入口 |

## 文件与边界

涉及 `workbench/static/controller.js`、`planner.js`、`monitor.js`、`styles.css`、
`tools/workbench.d.ts` 及 `tools/check-plan-review.mjs`。工作台只在操作员健康信息
声明 `plan-review-1` 后呈现新操作。筛选按创建时间倒序，指定的登记项目在清除
状态和 ID 后保留。记录与授权引用只在受信控制端核对。

本专项的 EXPIRED、APPROVED 终场筛选为空。本次没有通过修改系统时间或台账制造过期。
任务始终停在队列中。安装包、旧版恢复、审批实际到期、MCP 可见性与完整执行回归另记。
未访问实验室主机，不据此推断真实生产审批、任务运行或跨用户隔离。
