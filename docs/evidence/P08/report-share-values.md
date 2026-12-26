# 单份封存报告的数值核对

2026-12-26 UTC。本机候选 dev13，依据 [ADR-0067](../../adr/0067-frozen-report-access.md)。
基线 `6ce856d`，其上使用开发中的 8006 实现。两端分别复制当时的源码到独立私有
临时目录，两份 `shared_report.py`、`paired.py`、`test_controller_shared_report.py`
的 SHA-256 前 12 位依次为 `7ba4a8c3de6c`、`1225d3f21def`、`56b6d17a7de6`。

## 数值和边界

- 在独立 SQLite 根审批、入队并封存 16 项合成试验。直接试验在测试进程中调用
  原训练器和逐轮持久化逻辑，续算走实际子进程。14 项成功、1 项首轮后失败、
  1 项未运行即取消。16 个样本的序号、末点、状态、分组、有效种子及缺失数与
  操作员结果一致。逐样本核对 8 个数值字段及分页，21 轮父任务的完整前缀在
  22 轮续算中跨页保留。无观测时末点为 null，曲线为空。
- 两轮组比较学习率 0.05 和 0.2，6 个种子中 4 对有效，2 对排除，另有
  4 项在所选组外。22 轮组含续算和缺侧，0 对有效，均值和样本标准差均为
  null。另一份报告的单对结果保留差值，样本标准差为 null。5 项指标均按
  候选减基线核对。准确率、F1、UAR 保留比例差，显示百分点时乘 100。
- Windows 另用 `git show 6ce856d:src/labmoor/controller/paired.py` 取原实现，
  在临时副本对同一份只读报告分别调用两版 `read`。轮数取 2 和 22，学习率
  两个方向都比较，4 组完整操作员响应经 `private.encode` 后逐字节相等，含
  evidence。受托角色直接调用原操作员接口仍被拒绝。
- 共享读取每次核对报告、封存事件、项目和摘要。用 SQLite 授权回调核对
  投影函数只读 reports 和 events，每次只加载所绑定的一份，连接写入计数
  不变。外层授权检查另需读取授权相关记录。同项目新增报告后原选择不变。
  参数中夹带报告、项目、任务、路径及非法游标均被拒绝。
- 在独立内存副本注入报告缺失、事件删除、内容损坏及重算外层摘要后仍不一致的
  曲线字段、状态和告警，签发和三项读取均拒绝。模拟旧运行环境缺失时排除相应
  配对。用额外字段和含文本的旧统计值验证只按白名单重建，并由当前环境重算
  分组统计。首次旧数据夹具仅移除同一计划内部分任务的运行环境，被一致性检查
  拒绝。修正为整份计划缺失后通过。

## 执行

从隔离副本以 `python -I -B -X utf8` 调用 pytest，禁用插件自动发现与缓存，
指定独立的临时测试根。非 root WSL 使用现有纯 Python 测试依赖。等效测试选项如下。

```text
pytest -q -p no:cacheprovider --basetemp <private-root> --tb=short tests/test_controller_shared_report.py tests/test_controller_paired.py tests/test_controller_reports.py
ruff check --no-cache src/labmoor/controller/shared_report.py src/labmoor/controller/paired.py tests/test_controller_shared_report.py
ruff format --no-cache --check src/labmoor/controller/shared_report.py src/labmoor/controller/paired.py tests/test_controller_shared_report.py
mypy --strict --follow-imports=silent --cache-dir=nul src/labmoor/controller/shared_report.py src/labmoor/controller/paired.py
```

| 环境 | 本次结果 |
|---|---|
| Windows，CPython 3.13.7 | 109 项通过，40.84 秒。Ruff 两项通过，MYPYPATH 设为 src，mypy 两个模块通过 |
| WSL，CPython 3.12.3 | 109 项通过，30.02 秒 |

其中共享投影新增 32 项。以上限定源码和本机合成数据，未覆盖安装包、签名传输、
浏览器、MCP 客户端或现场服务器。同一系统账户的文件访问仍受系统权限约束。
