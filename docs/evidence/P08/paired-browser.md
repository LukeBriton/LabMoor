# P08 · 历史报告的按种子配对工作流

2026-12-26 UTC，Windows，Python 3.13.7，Chromium 141.0.7390.37，
Node 22.18.0，npm 10.9.3。对应 [ADR-0063](../../adr/0063-paired-report.md)
与[本机报告手册](../../31-controller-reports.md)，限操作者读取单份已保存报告。

## 实测环境和复核

测试在独立临时目录冻结开发中的 `src/labmoor`，避开并行修改。使用原仓库脚本
绝对路径，分别新建私有根、启动本机控制器和 Chromium，核对真实 CPU 训练、
SQLite、回环 HTTP、CLI 和浏览器下载。浏览器阻止外部网络请求。
开发源码 `0.1.0.dev10`，schema 8004，本次构建的摘要为
`cc39ee5420564c46905ba4f1ce20a7b7a9a87d116592f60eb2f04938c5a528d3`。

下列复核命令在备有前端依赖和 Chromium 的仓库中执行。`$Dev7`、`$Dev8` 和
`$Dev9` 分别是独立核验的旧安装目录。每种恢复路径均在临时目录创建源根和新根，
不打开原安装中的已有控制根。dev8 和 dev9 实测使用相同的 Python 构建和分类器。

```powershell
$env:LABMOOR_TEST_PYTHON = (Resolve-Path .venv/p00q-dev/Scripts/python.exe).Path
npm run build
node --check tools/controller-browser.mjs
node tools/controller-browser.mjs --source
$env:LABMOOR_TEST_DEV7_PYTHON = (Resolve-Path "$Dev7/Scripts/python.exe").Path
$env:LABMOOR_TEST_DEV8_PYTHON = (Resolve-Path "$Dev8/Scripts/python.exe").Path
$env:LABMOOR_TEST_DEV9_PYTHON = (Resolve-Path "$Dev9/Scripts/python.exe").Path
node tools/controller-browser.mjs --source --restore-dev7
node tools/controller-browser.mjs --source --restore-dev8
node tools/controller-browser.mjs --source --restore-dev9
git diff --check
```

以上四条浏览器命令均退出 0，核对各控制器已停止。常规流程保留
[原调度与恢复检查](scheduling-browser.md)中的 4 次配对、同根重启、
128 次调度调整和独立报告导出。TypeScript、23 个本机资产及模块图、
脚本语法和空白检查通过。

旧候选回归使用 `git archive` 导出的源码和当前脚本，分别在导出目录运行
`--source --dev7`（`55f5638`）、`--source --dev8`（`cbab8b8`）和
`--source --dev9`（`6e17dc9`）。三次均退出 0。旧版未显示配对入口。

## 浏览器与 CLI 联合检查

| 范围 | 断言 |
|---|---|
| R14、R15、R29 | 同一报告 12 个任务，每项目标 55 轮。选定学习率 0.025 和 0.075，种子并集为 3 个。两对计入，1 个候选已取消，其他学习率的 6 项单列。能打开候选的 55 轮归档曲线，返回后保留原选择 |
| R15、R20、R29 | 浏览器请求仅含报告 ID、轮数和两档整数学习率。下载的 `local-paired-1` 与 CLI 返回的 `paired` 对象逐字段相同。核对五项末轮原值及差值，测试独立计算两对差值的平均和样本标准差。损失按 nat 显示，其余三项按百分点显示。交换两组后均值反号、标准差不变、配对证据改变 |
| R15、R29 | 单档报告提示缺少同轮数下的第二档。选择相同学习率时禁用计算，清除旧结果和下载按钮。390 CSS 像素下核对配对表格无横向溢出，查看基线、候选、配对差和原报告摘要 |
| R04、R21、R29 | 另存混合轮数报告。只有一对时五个样本标准差均显示为不可估计。选取种子互不重叠的两组时，明确列出两侧缺位，0 对计入。改选 200 轮时，同种子的一项直接训练、一项续训，后者标为续训排除。上述三个只读查询及其复核前后事件游标不变 |
| R15、R21、R30 | 切换配对方向和读取报告曲线前后，原报告查询对象一致，重复导出后 JSON 和 CSV 摘要不变。浏览器下载会重排 JSON 格式，核对的是解析后字段及服务提供的摘要 |
| R04、R19、R21、R29 | dev7 恢复后另存两项成功任务，因运行环境无法核验而排除两侧，未补填运行时。dev8、dev9 各有一份原始报告，均保留 110 条记录，读取原报告可配对同一成功种子。dev9 原暂缓任务恢复后阻断，调整记录保留，队列无占用。三次恢复后旧审批均已重置、旧授权均已撤销 |

本次合成样例中，55 轮的基线为 0.025，候选为 0.075。种子 11、13 配对，
种子 17 的候选已取消。页面显示验证损失平均差 −0.03193 nat，样本标准差
0.00039 nat。准确率平均差 +0.97656 个百分点，样本标准差 0.09207 个百分点。
这些数值仅展示读数方向与单位，界面有舍入，精确原值可在配对 JSON 中核对。

## 范围和限制

新增 `paired.js`，接入 `controller.js`、`monitor.js`、`styles.css`、
`tools/workbench.d.ts` 和 `tools/controller-browser.mjs`。没有在页面估计缺失指标、
挑选优胜组或生成新的统计推断。混合已知运行环境、报告损坏及缺少指定参数组的
拒绝路径由服务测试覆盖，这里没有伪造返回值来演示。验证只覆盖本机合成研究，
未连接实验室主机、生产控制根或外部模型，不能外推至真实数据效果或 GPU 性能。
