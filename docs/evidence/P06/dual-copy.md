# 原始副本与分析文本的独立核验

2026-12-26 UTC，候选 dev10，基线 `6e17dc9`。对应 [ADR-0026](../../adr/0026-selected-object-transfer.md)、
[ADR-0034](../../adr/0034-checkpoint-source-digest.md) 和
[ADR-0035](../../adr/0035-sync-selection.md)。用户步骤见[研究工作台](../../23-research-workbench.md#已核验原始副本为什么还没有指标)。

## 复现与修正

仅按区间取回 12 B 的 `metrics.json`，内容为 `{"loss":0.5}`。修正前，
`verified=true`、`saved_copy=false`、`pending=0`，同步列表同时关闭
`can_read` 和 `can_collect`。详情也无法勾选文件。图表没有指标，本机自检
仍有 3 项日志或文本可补齐。通过现有服务单独批准文本读取后，指标能正常显示。

修正后，同一文件仍按 12 B 计一次。原始副本保留「核对副本」，已封存的小产物
可从「已核验」页另批「补齐文本」。两份读取进度、内容校验和本机自检相互独立。
未增加传输类型或写权限，未改变 Runner 和限时共享的审批范围。

| 范围 | 本机验证 |
|---|---|
| R09、R10 | 分段进度 8/12 B 后补齐文本不会重复计量，原始进度保留。另一个样本已按区间取回全量，文本读取 512 KiB 后暂停，重新批准后只读取余下 17 B。 |
| R10、R20 | 合成源增大、缩小或等长改写均给出 `OUTPUT_CHANGED`，不发布分析结果。本机原始副本改写报 `LOCAL_OBJECT_CHANGED`。另批取回原文后指标正确，异常副本及自检提示保留。 |
| R10、R15 | 生成端检查点声明仅在分析文本独立核验后生效，检查点本身不能走文本读取。真实 HTTP 和 Chromium 在 390 像素宽度取回原始副本、关闭补齐审批，确认没有指标。1440 像素宽度从已核验页批准，显示导出入口，原始副本仍可核对。 |
| R16、R23 | 原节点身份未核实或票据无效时不发起读取。限时共享的 `request_sync` 仍拒绝该对象。12 B 样本批准后首次拉取才出现一次合成握手和一次合成文件读取。 |

## 复验

使用预装项目测试依赖的隔离环境，在仓库根执行。

```powershell
python -I -B -m pytest -q -p no:cacheprovider tests/test_research_dual_copy.py tests/test_research_sync_tasks.py tests/test_research_checkpoint_claim.py
python -I -B -m pytest -q -p no:cacheprovider tests/test_research_dual_copy.py tests/test_research_sync_tasks.py tests/test_research_download.py tests/test_research_reading.py tests/test_research_checkpoint_claim.py tests/test_research_segments.py tests/test_research_verification.py tests/test_research_comparison.py tests/test_workbench_http.py tests/test_agent_live.py tests/test_agent_storage_numbers.py
node tools/check-storage-numbers.mjs
node tools/workbench-browser.mjs
node tools/check-ui.mjs
node node_modules/typescript/bin/tsc --project tsconfig.json --noEmit
```

Windows AMD64、Python 3.13.7、Node 22.18.0、Chromium 141.0.7390.37。
[专项测试](../../../tests/test_research_dual_copy.py) 9 项通过。第一条命令覆盖的
三组用例在 WSL Ubuntu 24.04 非 root、Python 3.12 上通过 24 项。第二条在
Windows 上通过 154 项，包含前述专项用例。
[浏览器检查](../../../tools/check-storage-numbers.mjs)、工作台浏览器回归、
23 个资源及模块图、TypeScript、Ruff 检查与格式检查、变更源码严格 mypy 通过。
仅使用临时控制根、合成传输和回环 HTTP。以上覆盖源码，未连接 SSH 或实验室服务，
未调用模型，未验证真实研究数据或 GPU。
