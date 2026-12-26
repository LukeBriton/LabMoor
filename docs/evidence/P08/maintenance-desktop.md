# P08 · 本机维护窗口

2026-12-26 UTC，按 [ADR-0066](../../adr/0066-local-maintenance-center.md)
和[离线恢复说明](../../30-controller-backup.md)核对桌面交互。开发源码
`0.1.0.dev12`、`controller/1`、schema 8005。本次独立临时副本的构建摘要为
`5988a161a0dcb7502cf3dedf2d9de707a155bc654917ffa6f7450d7226fd6172`。

## 可重复检查

在 Windows 固定开发中的 `src/labmoor`、测试、检查脚本和 `pyproject.toml`
到同一临时目录，避免并行编辑影响运行期间的身份。Windows 使用 Python 3.13.7
及 Tk 8.6.15，WSL 使用 Ubuntu 24.04 的 Python 3.12.3，后者未安装 tkinter。
在具备项目开发依赖的目录中，可用下列命令复查当前源码。

```powershell
$Py = (Resolve-Path .venv/p00q-dev/Scripts/python.exe).Path
$Files = @("src/labmoor/controller/desktop.py", "tests/test_controller_desktop.py", "tools/check-controller-desktop.py")
& $Py -I -B -m ruff check @Files
& $Py -I -B -m ruff format --check @Files
& $Py -I -B -m mypy src/labmoor/controller/desktop.py
& $Py -I -B -m pytest -q tests/test_controller_desktop.py
& $Py -I -B -X utf8 tools/check-controller-desktop.py --source
git diff --check
```

在无 Tk 的 WSL 中，对同一份源码运行以下命令。

```sh
python3 -I -B tools/check-controller-desktop.py --source --expect-unavailable
```

Ruff、格式、严格类型和空白检查通过。Windows 控件测试 7 项通过，独立桌面检查
退出 0。WSL 检查退出 0，明确收到 `MAINTENANCE_UI_UNAVAILABLE` 和状态码 3，
随后独立 CLI 在同一临时根读到停机状态。导入 CLI 与维护模块本身不加载 Tk。

## 需求与实测

| 范围 | 真实控件、控制器与持久记录 |
|---|---|
| R01、R15、R19 | 每次创建显式隐藏的 Tk 根窗口，调用实际按钮和输入框，处理主线程事件。首次读取只展示绑定状态，未启动服务。取消启动确认后原库保持不变。确认时显示控制器标识和排队、在途数量。按钮按控制器允许动作启用 |
| R15、R30 | 对实际控制器上锁暂缓读取，核对重复点击不会排队，忙碌时拒绝销毁窗口。单工作线程可回收，异常信息只返回稳定错误码。主线程以外拒绝创建窗口 |
| R17、R20、R30 | 实测启动、暂停、恢复、排空、停机、状态刷新及重新启动。独立 CLI 在排空确认框期间改成暂停，提交后收到 `REVIEW_REQUIRED`，页面自动读回已暂停状态。旧实例被替换后，旧停机票据不能影响新实例。退出维护窗口后原服务仍在线，经 CLI 单独停止 |
| R02、R15 | 实际发起配对，拦截默认浏览器打开并返回失败，检查工作台提供的限时相对文件已生成，窗口显示 3 分钟提示。检查维护文字中不含完整控制器 ID、票据、配对码或测试项目名称 |
| R19、R21、R30 | 活动根核对返回 `CONTROLLER_BUSY`。更换来源或输出文件会撤销原核对资格。核对后由另一个 CLI 启停服务，导出拒绝 `REVIEW_REQUIRED`。取消确认不会创建文件。重新核对后实际写出新包，逐字节计算的 SHA-256 与结果一致，拒绝覆盖 |
| R20、R21、R30 | 没有自动填入预期摘要。错误摘要被拒绝，正确摘要可独立校验。预演未创建目标。换文件、摘要或恢复位置后必须重新预演。预演后修改包内容，恢复拒绝 `BACKUP_DIGEST`。另一次预演后占用目标，恢复拒绝 `ROOT_EXISTS`，已有文件不变。两种失败均不能重用此次预演 |
| R21、R30 | 以全新位置恢复，核对影响为阻断排队任务 1 项、退回未消费审批 1 项、撤销有效授权 1 项。新根身份不同，实际停机且调度暂停，阻断任务 1 项。原绑定未变，重新启动原根仍有原来的 1 项排队任务。编辑新目标会清除上一轮成功提示 |

## 范围与限制

本项新增 `src/labmoor/controller/desktop.py`、`tests/test_controller_desktop.py`、
`tools/check-controller-desktop.py` 和本记录。脚本使用独立生成的合成绑定报告，
调用真实的 Center、SQLite、回环服务和 CLI。导出与恢复仅使用临时目录。
文件选择器、确认框和浏览器打开由驱动定向替代。窗口全程隐藏，未检查公开桌面
上的实际排版、系统文件对话框、辅助阅读器、默认浏览器或显示缩放。

安装后可用受信解释器运行
`python -I -B tools/check-controller-desktop.py --require-wheel`。
该选项核对 wheel 元数据、版本和实际导入位置，仍使用合成绑定。实际安装器、
绑定文件与启动器应另行核验。本记录不涵盖部署切换、现用数据、实验室主机、
GPU、生产权限或系统自启动。
