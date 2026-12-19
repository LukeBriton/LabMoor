# 备用路线的本机验收证据

2026-12-19 UTC。仅为 [ADR-0030](../../adr/0030-recovery-routes.md) 本机候选。
没有新接入真实研究地址、跳板、隧道或 VPN。未验证站点独立性。使用说明见
[原部署恢复](../../25-recovery-routes.md)。

## 实际系统 SSH 与临时服务端

非 root WSL Ubuntu 24.04，Python 3.12，系统 OpenSSH 客户端，私有开发目录的
Paramiko 5.1.0。开发工具单独使用，可在受信测试环境中运行
`python -B tools/check-routes.py`。需要本仓库测试依赖，不是应用运行依赖。

- 测试在临时目录准备并提交一次 Linux CPU 合成实验。准备、安装与提交用本地管道，
  CPU 容量为夹具，WSL 文件系统类型仅在夹具中放行。应用和部署归档均未放宽准入。
- 在回环地址上用临时本机客户端身份、不同端口与各自的服务端密钥验证两条路线。
  服务端只接收预先计算的固定引导器及对应部署的两种 RPC，不执行请求方传入的命令。
  拒绝额外通道和转发。没有用研究账号、密钥和数据。
- 原路线完成原握手及状态。停掉该端点后，另两条测试路线分别错配公钥和关闭监听，
  都在尝试一次后停止，未自动选择可用路线，原提交身份不变。再显式批准正确的
  备用路线，核实同一 Runner 和原 Attempt 的成功终态。全程一项 Run、一次提交。
- 核对四份备用路线传输证据的双流字节数和摘要，结束时无占用和未撤销许可。
  本机验证通过。仅回环服务的 SSH 传输为真实，不能据此声称生产网络故障转移通过。

## 受控回归

`tests/test_research_routes.py` 覆盖重复地址、信任文件隔离、账号差异、代理拒绝、
注册与退休、绑定变化、握手后换密钥、过期、错机、伪造调用、超时、回执丢失、
同一资源预留、证据损坏及原提交不明时的恢复。损坏时原记录和默认路径仍可查。
连同以下文件运行 `python -m pytest -q`，Windows 123 通过、3 项 Linux 或符号链接
限定测试跳过，WSL 126 通过。

```text
tests/test_research_control.py tests/test_research_access.py tests/test_research_cli.py
tests/test_workbench_http.py tests/test_research_connections.py tests/test_research_configuration.py
tests/test_research_onboarding.py tests/test_research_registration.py tests/test_research_selection.py
tests/test_research_source_review.py
```

Windows `npm run build` 和 `npm test` 通过。Chromium 141.0.7390.37 在桌面与 375 像素
宽度下进入原实验、选择备用路线、核对授权范围、确认、读回同一实验的验证标记。
窄屏固定确认区可见性单独断言。浏览器使用合成传输。
