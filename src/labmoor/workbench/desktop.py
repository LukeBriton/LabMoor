"""Opt-in local controls for the research workbench. No desktop dependency at import."""

from __future__ import annotations

import re
import sys
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from threading import current_thread, main_thread
from typing import TYPE_CHECKING

from ..private import Problem, Record

if TYPE_CHECKING:
    import tkinter as tk
    from tkinter import ttk

    from .maintenance import Center

_LABELS = {
    "refresh": "刷新状态",
    "start": "启动后台",
    "revisit": "返回工作台",
    "address": "显示网址",
    "pair": "重新配对",
    "stop": "停止后台",
}
_CONFIRM = {
    "start": "将在本机后台运行研究工作台并请求打开一次性配对页。"
    "关闭本窗口后服务仍会运行。仅在受信的个人电脑上使用。",
    "pair": "旧标签、已记住的浏览器和工作台内待确认的操作将立即失效。"
    "请先保存编辑、核对在途操作，再打开新的配对页。",
    "stop": "所有旧页面、已记住的浏览器和待确认的操作将失效。"
    "请先保存编辑。停止工作台不会取消远端作业，也不会释放预留。",
}
_STATUS = {"ONLINE": "后台在线", "STOPPED": "已停机", "STALE": "上次记录待核对"}
_ERRORS = {
    "WORKBENCH_BUSY": "仍有请求在处理。等操作完成，核对结果并关闭不用的页面。",
    "CONTROLLER_BUSY": "请检查原前台终端和当前安装。需切换模式时先在原终端正常退出。",
    "CONTROLLER_CHANGED": "请核对原安装、绑定和研究根短指纹。不要修改运行记录。",
    "MANAGEMENT_CHANGED": "后台记录或构建已变。请用原安装核对，勿删锁或手动结束进程。",
    "REVIEW_REQUIRED": "核对后状态发生变化。请查看最新实例和浏览器状态，再决定下一步。",
    "BROWSER_NOT_REMEMBERED": "请在原标签选择「记住此浏览器」。原标签失效时可重新配对。",
    "BROWSER_OPEN_FAILED": "请用「显示网址」取得回访地址，再用原浏览器配置打开。",
    "PAIRING_EXPIRED": "配对页已失效。请先核对当前浏览器，必要时选择「重新配对」。",
    "STOP_UNCONFIRMED": "停止结果未确认。请核对原实例和在途操作，勿重复停止。",
    "START_UNCONFIRMED": "启动结果未确认。请核对原实例，勿重复启动。",
    "START_FAILED": "启动未完成。请先核对原安装及前台终端，再刷新状态。",
    "SERVICE_UNAVAILABLE": "无法确认后台状态。请用原安装核对，不要重复操作。",
    "INVALID_RESPONSE": "回执与所核对的状态不符。请刷新并核对原安装，勿直接重试。",
    "LOCAL_IO": "本机操作结果未确认。请检查原安装并刷新状态，勿直接重试。",
}
_LOCATION = re.compile(r"research/sessions/open-[a-f0-9]{16}\.html")
_URL = re.compile(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})/")
_BASE = {"service", "controller_tag", "build"}
_RUNNING = {"instance", "started", "remembered"}


def _check(condition: object) -> None:
    if not condition:
        raise Problem("INVALID_RESPONSE", 4)


def _hex(value: str, size: int) -> bool:
    return (
        type(value) is str and len(value) == size and re.fullmatch("[0-9a-f]+", value) is not None
    )


def _overview(data: Record) -> Record:
    """Check public display fields before passing any text or choices to Tk."""
    service = data.get("service")
    online = service == "ONLINE"
    keys = _BASE | {"actions", "ticket", "version"}
    _check(service in _STATUS and data.keys() == (keys | _RUNNING if online else keys))
    _check(
        _hex(data["build"], 64) and _hex(data["ticket"], 64) and _hex(data["controller_tag"], 16)
    )
    _check(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:\.dev[0-9]+)?", data["version"]))
    allowed = {"start"}
    if online:
        _check(_hex(data["instance"], 32) and type(data["remembered"]) is bool)
        _check(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?\+00:00", data["started"]))
        datetime.fromisoformat(data["started"])
        allowed = {"stop", "pair"}
        if data["remembered"]:
            allowed.update(("revisit", "address"))
    actions = data["actions"]
    _check(type(actions) is list and set(actions) <= allowed and len(set(actions)) == len(actions))
    return dict(data, actions=tuple(actions))


@dataclass(frozen=True)
class _Update:
    review: Record
    message: str
    error: str = ""
    location: str = ""


def _receipt(name: str, before: Record, result: Record, after: Record) -> _Update:
    """Display only a result correlated to both the reviewed and the re-read instance."""
    for key in ("build", "controller_tag"):
        _check(before[key] == result.get(key) == after[key])
    if name == "stop":
        _check(result.keys() == _BASE | {"instance"} and result["instance"] == before["instance"])
        _check(result["service"] == after["service"] == "STOPPED")
        return _Update(after, "已确认停止原后台。远端作业和预留保持不变。")

    _check(after["service"] == "ONLINE")
    for key in _BASE | _RUNNING:
        _check(result.get(key) == after[key])
    _check(type(result["remembered"]) is bool)
    if name != "start":
        _check(before["instance"] == after["instance"] and before["started"] == after["started"])
    keys = _BASE | _RUNNING
    if name == "start":
        keys.add("already")
        _check(type(result["already"]) is bool)
        if result["already"]:
            _check(result.keys() == keys)
            return _Update(after, "原后台已在线，未生成新配对页。请核对当前实例。")

    _check(type(result.get("opened")) is bool)
    if name in ("pair", "start"):
        _check(not result["remembered"] and result.keys() == keys | {"launcher", "opened"})
        _check(_LOCATION.fullmatch(result["launcher"]))
        if result["opened"]:
            return _Update(after, "已请求打开配对页。请在 3 分钟内完成配对，勿分享页面。")
        return _Update(
            after,
            "浏览器未自动打开。请在 3 分钟内从原私有研究根打开下方配对页，勿分享。",
            location=result["launcher"],
        )

    _check(result.keys() == keys | {"return_url", "opened"} and result["remembered"])
    match = _URL.fullmatch(result["return_url"])
    _check(match and 1024 <= int(match[1]) <= 65535)
    _check(name == "revisit" or name == "address" and not result["opened"])
    lead = ""
    if name == "revisit":
        lead = "已请求打开原网址。" if result["opened"] else "浏览器未自动打开。"
    return _Update(
        after,
        lead + "请用已记住的浏览器配置访问。按 Ctrl+L 选中网址，再按 Ctrl+C 复制。",
        location=result["return_url"],
    )


def _error(exc: Exception) -> str:
    if isinstance(exc, Problem) and exc.code in _ERRORS:
        return exc.code
    return "LOCAL_IO"


def _execute(center: Center, name: str, review: Record, cancelled: bool) -> _Update:
    """Run one request at most. Always obtain a new review, including on refusal."""
    failure = ""
    result: Record = {}
    if not cancelled and name != "refresh":
        try:
            result = center.control(name, review["ticket"])
        except Exception as exc:
            failure = _error(exc)
    try:
        current = _overview(center.overview())
    except Exception as exc:
        code = _error(exc)
        prefix = f"{failure}  ·  " if failure else ""
        return _Update({}, prefix + "状态未核实。" + _ERRORS[code], code)
    if failure:
        return _Update(current, _ERRORS[failure], failure)
    if cancelled:
        return _Update(current, "已取消操作，已重新读取状态。")
    if name == "refresh":
        return _Update(current, "状态仅在打开、手动刷新和操作后更新。")
    try:
        return _receipt(name, review, result, current)
    except Exception:
        return _Update(current, _ERRORS["INVALID_RESPONSE"], "INVALID_RESPONSE")


_NAVY, _INK, _MUTED = "#142e3a", "#193442", "#4e6777"
_PAPER, _LIGHT, _TEAL, _WARN = "#ffffff", "#f1f5f7", "#046e60", "#953d1f"


def _appearance(root: tk.Tk) -> None:
    from tkinter import font, ttk

    family = "Microsoft YaHei UI" if sys.platform == "win32" else "sans-serif"
    mono = "Consolas" if sys.platform == "win32" else "monospace"
    font.nametofont("TkDefaultFont", root=root).configure(family=family, size=10)
    font.nametofont("TkFixedFont", root=root).configure(family=mono, size=10)
    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")
    style.configure(".", font="TkDefaultFont", foreground=_INK, background=_LIGHT)
    style.configure("Paper.TFrame", background=_PAPER)
    style.configure("Nav.TFrame", background=_NAVY)
    style.configure("TLabel", background=_PAPER)
    style.configure("Title.TLabel", background=_NAVY, foreground=_PAPER, font=(family, 15, "bold"))
    style.configure(
        "Badge.TLabel", background=_NAVY, foreground="#98e5d4", font=(family, 11, "bold")
    )
    style.configure("Heading.TLabel", font=(family, 11, "bold"))
    style.configure("Hint.TLabel", foreground=_MUTED)
    style.configure("Good.TLabel", foreground=_TEAL)
    style.configure("Alert.TLabel", foreground=_WARN)
    style.configure("Footer.TLabel", background=_LIGHT, foreground=_MUTED)
    style.configure("TEntry", padding=(6, 5), bordercolor="#d2dfe4")
    style.map("TEntry", fieldbackground=[("readonly", "#f8fafb")])
    style.configure("TButton", padding=(12, 8), width=0, borderwidth=1, bordercolor="#d2dfe4")
    style.configure("Main.TButton", background=_TEAL, foreground=_PAPER)
    style.configure("Danger.TButton", foreground=_WARN)
    for kind in ("TButton", "Main.TButton", "Danger.TButton"):
        style.map(
            kind,
            background=[
                ("disabled", _LIGHT),
                ("active", "#04574e" if kind == "Main.TButton" else "#dce9ed"),
            ],
            foreground=[("disabled", "#768894")],
            bordercolor=[("focus", "#1675ac"), ("disabled", "#e4ecef")],
        )
    style.configure("Horizontal.TProgressbar", background=_TEAL, troughcolor=_LIGHT, thickness=3)


class Window:
    """One checked, single-use review at a time. Tk is confined to its owning thread."""

    def __init__(self, root: tk.Tk, center: Center) -> None:
        from tkinter import font, ttk

        self.root = root
        self._center = center
        self._review: Record = {}
        self._pending: Future[_Update] | None = None
        self._confirming = self._closing = self._closed = False
        self._focus = "refresh"
        self.state, self.error, self.location = "UNKNOWN", "", ""
        self.buttons: dict[str, ttk.Button] = {}
        self.text: dict[str, tk.StringVar] = {}

        root.title("LabMoor · 研究工作台管理")
        root.configure(background=_LIGHT)
        _appearance(root)
        header = ttk.Frame(root, style="Nav.TFrame", padding=(22, 14))
        header.pack(fill="x")
        ttk.Label(header, text="LabMoor   ·   研究工作台", style="Title.TLabel").pack(side="left")
        self._label(header, "badge", "正在核对", "Badge.TLabel").pack(side="right")
        self._bar = ttk.Progressbar(root, mode="indeterminate", length=1)
        self._bar.pack(fill="x")

        facts = ttk.Frame(root, style="Paper.TFrame", padding=(16, 12))
        facts.pack(fill="x", padx=16, pady=(11, 0))
        facts.columnconfigure(1, weight=1)
        self._label(facts, "identity", "正在核对原安装与绑定…", "Heading.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w"
        )
        self._button(facts, "refresh").grid(row=0, column=2, sticky="e")
        self._field(facts, 1, "build", "构建 SHA-256")
        self._field(facts, 2, "instance", "服务实例")
        self._label(facts, "time", "", "Hint.TLabel").grid(
            row=3, column=0, columnspan=2, sticky="w", pady=(6, 0)
        )
        self._label(facts, "browser", "", "Good.TLabel").grid(
            row=3, column=2, sticky="e", pady=(6, 0)
        )

        panel = ttk.Frame(root, style="Paper.TFrame", padding=(16, 14))
        panel.pack(fill="both", expand=True, padx=16, pady=(10, 0))
        panel.columnconfigure(1, weight=1)
        actions = ttk.Frame(panel, style="Paper.TFrame")
        actions.grid(row=0, column=0, columnspan=2, sticky="ew")
        actions.columnconfigure(3, weight=1)
        for i, name in enumerate(("start", "revisit", "address", "pair", "stop")):
            self._button(actions, name).grid(
                row=0, column=i + (i >= 3), padx=(0, 7 if i < 4 else 0)
            )

        self._hint = self._label(panel, "hint", "", "Hint.TLabel")
        self._hint.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(11, 8))
        ttk.Separator(panel).grid(row=2, column=0, columnspan=2, sticky="ew")
        self._feedback = self._label(panel, "feedback", "", "Good.TLabel")
        self._feedback.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(10, 3))
        self._destination = self._field(panel, 4, "location", "打开位置")
        footer = ttk.Frame(root, padding=(18, 10))
        footer.pack(fill="x")
        ttk.Label(footer, style="Footer.TLabel", text="关闭本窗口不会停止后台服务。").pack(
            side="left"
        )
        self._limits = ttk.Button(footer, text="资源上限…", command=self._settings)
        self._limits.pack(side="right", padx=(10, 0))
        ttk.Label(footer, style="Footer.TLabel", text="F5 刷新    ·    Ctrl+W 关闭").pack(
            side="right"
        )

        mono = font.nametofont("TkFixedFont", root=root)
        height = font.nametofont("TkDefaultFont", root=root).metrics("linespace")
        root.update_idletasks()
        width = min(
            max(610, mono.measure("0" * 64) + 196, root.winfo_reqwidth()),
            root.winfo_screenwidth() - 32,
        )
        target = min(root.winfo_reqheight() + 3 * height, root.winfo_screenheight() - 85)
        root.geometry(f"{width}x{target}")
        root.minsize(min(width, max(560, actions.winfo_reqwidth() + 66)), target)
        self._wrap(width - 70)
        panel.bind("<Configure>", lambda event: self._wrap(event.width - 36))
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<F5>", lambda event: self._command("refresh"))
        root.bind("<Control-w>", lambda event: self.close())
        root.bind("<Control-l>", lambda event: self._select_destination())
        root.report_callback_exception = lambda kind, exc, tb: self._unexpected()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="research-maintenance")
        self._command("refresh")

    @property
    def busy(self) -> bool:
        return self._pending is not None or self._confirming

    def _wrap(self, width: int) -> None:
        for label in (self._hint, self._feedback):
            label.configure(wraplength=max(260, width))

    def _label(self, parent: tk.Misc, key: str, value: str, style: str) -> ttk.Label:
        import tkinter as tk
        from tkinter import ttk

        self.text[key] = tk.StringVar(self.root, value)
        return ttk.Label(parent, textvariable=self.text[key], style=style, justify="left")

    def _field(self, parent: ttk.Frame, row: int, key: str, label: str) -> ttk.Entry:
        import tkinter as tk
        from tkinter import ttk

        ttk.Label(parent, text=label, style="Hint.TLabel").grid(
            row=row, column=0, sticky="w", padx=(0, 12)
        )
        self.text[key] = tk.StringVar(self.root)
        entry = ttk.Entry(
            parent,
            textvariable=self.text[key],
            state="readonly",
            width=12,
            exportselection=False,
            font="TkFixedFont",
        )
        entry.grid(row=row, column=1, columnspan=1 if key == "location" else 2, sticky="ew", pady=3)
        entry.bind("<Control-a>", lambda event: self._select(entry))
        return entry

    @staticmethod
    def _select(entry: ttk.Entry) -> str:
        entry.focus_set()
        entry.selection_range(0, "end")
        return "break"

    def _select_destination(self) -> None:
        if self.location:
            self._select(self._destination)

    def _button(self, parent: ttk.Frame, name: str) -> ttk.Button:
        from tkinter import ttk

        style = "Main.TButton" if name in ("start", "revisit") else "TButton"
        if name in ("pair", "stop"):
            style = "Danger.TButton"
        button = ttk.Button(
            parent, text=_LABELS[name], style=style, command=partial(self._command, name)
        )

        def invoke(event: tk.Event[tk.Misc]) -> str:
            button.invoke()
            return "break"

        button.bind("<Return>", invoke)
        self.buttons[name] = button
        return button

    def _set(self, **values: str) -> None:
        for key, value in values.items():
            self.text[key].set(value)

    def _settings(self) -> None:
        from ..limits_window import open_editor

        if self.busy or not self._review:
            return
        self._confirming = True
        try:
            open_editor(self._center.limits_home(), parent=self.root)
        finally:
            self._confirming = False
            self._command("refresh")

    def _enable(self) -> None:
        self._limits.state(["!disabled"] if self._review and not self.busy else ["disabled"])
        for name, button in self.buttons.items():
            allowed = name == "refresh" or name in self._review.get("actions", ())
            button.state(["!disabled"] if allowed and not self.busy else ["disabled"])

    def _confirm(self, name: str, review: Record) -> bool:
        from tkinter import messagebox

        target = f"研究根  {review['controller_tag']}    ·    版本  {review['version']}"
        if review["service"] == "ONLINE":
            target += "\n服务实例  " + review["instance"]
        elif review["service"] == "STALE":
            target += "\n上次记录仍在。请先核对中断前的操作，再决定是否启动。"
        return messagebox.askokcancel(
            parent=self.root,
            title="LabMoor · 研究工作台",
            message=_LABELS[name] + "？",
            detail=target + "\n\n" + _CONFIRM[name],
            default=messagebox.CANCEL,
            icon=messagebox.WARNING,
        )

    def _command(self, name: str) -> None:
        if self._closed or self._closing or self.busy:
            return
        review = self._review
        if name != "refresh" and name not in review.get("actions", ()):
            return
        self._review = {}
        self._focus = name
        self._confirming = True
        self._enable()
        self.error = self.location = ""
        self._set(location="")
        try:
            cancelled = name in _CONFIRM and not self._confirm(name, review)
        finally:
            self._confirming = False
        if self._closing:
            self.close()
            return
        self.state = "UNKNOWN"
        self._feedback.configure(style="Hint.TLabel")
        self._set(
            badge="正在核对",
            browser="",
            hint="操作结束后会重新读取状态。",
            feedback="正在刷新状态…" if cancelled else f"正在{_LABELS[name]}…",
        )
        self._pending = self._pool.submit(_execute, self._center, name, review, cancelled)
        self._bar.start(18)
        self.root.after(40, self._poll)

    def _poll(self) -> None:
        work = self._pending
        if work is None:
            return
        if not work.done():
            self.root.after(40, self._poll)
            return
        self._pending = None
        self._bar.stop()
        if self._closing:
            self.close()
            return
        try:
            self._display(work.result())
        except Exception:
            self._unexpected()
        self._enable()
        if self.location and self._focus == "address":
            self._select_destination()
        elif self.buttons[self._focus].instate(["!disabled"]):
            self.buttons[self._focus].focus_set()
        else:
            self.buttons["refresh"].focus_set()

    def _unexpected(self) -> None:
        if not self._closed:
            self._display(_Update({}, _ERRORS["LOCAL_IO"], "LOCAL_IO"))
            self._enable()

    def _display(self, reply: _Update) -> None:
        data = self._review = reply.review
        self.state = data.get("service", "UNKNOWN")
        self.error, self.location = reply.error, reply.location
        prefix = self.error + "  ·  " if self.error else ""
        self._feedback.configure(style="Alert.TLabel" if self.error else "Good.TLabel")
        self._set(feedback=prefix + reply.message, location=self.location)
        self._destination.xview_moveto(0)
        self._destination.configure(takefocus=bool(self.location))
        if not data:
            self._set(
                badge="状态未核实",
                identity="无法核对原安装或后台状态",
                build="",
                instance="",
                time="",
                browser="",
                hint="请使用原研究应用的启动入口核对状态，勿删除锁文件或手动结束进程。",
            )
            return
        online = self.state == "ONLINE"
        remembered = data.get("remembered", False)
        if online:
            started = data["started"][:19].replace("T", " ")
            stamp = f"启动于  {started} UTC"
            hint = (
                "用已记住的浏览器配置返回。换浏览器前请先保存原标签中的编辑。"
                if remembered
                else "在原标签中选择「记住此浏览器」即可回访。原标签失效时可重新配对。"
            )
        else:
            stamp = "核对时间  " + datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
            hint = (
                "上次记录仍在。请先核对中断前的操作。启动时将重新检查原根与后台锁。"
                if self.state == "STALE"
                else "启动后会打开一次性配对页。后台只在本机运行，不会随系统自动启动。"
            )
        self._set(
            badge=_STATUS[self.state],
            identity=f"版本  {data['version']}     ·     研究根  {data['controller_tag']}",
            build=data["build"],
            instance=data.get("instance", ""),
            time=stamp,
            browser=("已记住浏览器" if remembered else "未记住浏览器") if online else "",
            hint=hint,
        )

    def close(self) -> None:
        if self._closed:
            return
        self._closing = True
        if self.busy:
            self._set(feedback="正在等待本次操作完成，随后将自动关闭维护窗口。")
            return
        self._closed = True
        self._review = {}
        self._pool.shutdown(wait=True)
        self.root.report_callback_exception = lambda kind, exc, tb: None
        self.root.destroy()


def create(center: Center) -> Window:
    """Construct a withdrawn window. Only run() may make it visible."""
    if current_thread() is not main_thread():
        raise Problem("MAINTENANCE_UI_UNAVAILABLE", 3)
    try:
        import tkinter as tk
    except (ImportError, RuntimeError, OSError):
        raise Problem("MAINTENANCE_UI_UNAVAILABLE", 3) from None

    # Never execute the user's per-application Python or Tcl startup profile.
    class Root(tk.Tk):
        def readprofile(self, baseName: str, className: str) -> None:
            pass

    root = None
    try:
        root = Root(className="LabMoor")
        root.withdraw()
        return Window(root, center)
    except (tk.TclError, ImportError, RuntimeError, OSError):
        if root is not None:
            root.destroy()
        raise Problem("MAINTENANCE_UI_UNAVAILABLE", 3) from None


def run(center: Center) -> None:
    window = create(center)
    window.root.deiconify()
    window.root.mainloop()
