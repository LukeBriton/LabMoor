"""Explicit, installation-bound local maintenance. Tk is optional and loaded on demand."""

from __future__ import annotations

import re
import sys
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from threading import current_thread, main_thread
from typing import TYPE_CHECKING

from ..private import Problem, Record

if TYPE_CHECKING:
    import tkinter as tk
    from tkinter import ttk

    from .maintenance import Center

_SERVICE = {
    "ONLINE": "服务在线",
    "STOPPED": "已停机",
    "UNCONFIRMED": "停机未证实",
    "DIFFERENT_BUILD": "运行构建不同",
}
_MODE = {
    "RUNNING": "正常调度",
    "DRAINING": "正在排空",
    "PAUSED": "调度已暂停",
    "STOPPING": "正在停止",
}
_CONTROL = {
    "start": ("启动服务", "按原调度模式启动。若允许调度，既有任务或资料核验可能立即开始。"),
    "open": ("打开工作台", "优先使用已记住的浏览器。尚未记住时生成限时配对文件。"),
    "pair": ("重新配对", "撤销原来记住的浏览器，使旧页面失效。生成新的限时配对文件。"),
    "pause": ("暂停调度", "暂停领取新任务和新核验，已在执行的工作将继续。"),
    "resume": ("恢复调度", "允许继续处理可运行的任务及已收齐的指标资料。"),
    "drain": ("排空队列", "停止接收新任务，完成可派发工作后暂停。暂缓任务仍留在队列。"),
    "stop": ("停止服务", "等待在途工作结束后停机。保留排队记录，工作台连接将中断。"),
    "recover": ("核对并恢复服务", "仅在确定原进程退出后使用。通过独占锁协调恢复，可能继续调度。"),
}
_LABELS = {
    **{key: value[0] for key, value in _CONTROL.items()},
    "overview": "刷新状态",
    "inspect": "核对停机源",
    "export": "导出新备份",
    "verify": "校验备份",
    "rehearse": "预演恢复",
    "restore": "确认恢复到新目录",
}
_ERRORS = {
    "REVIEW_REQUIRED": "先前核对的状态或输入已经变化。请重新核对后再决定。",
    "CONTROLLER_BUSY": "来源仍在使用或未证实停机。请先用原应用核对并停机。",
    "CONTROLLER_CHANGED": "控制器身份已变化。请核对原安装及绑定。",
    "STOP_UNCONFIRMED": "未证实停机，请刷新核对原实例。不要直接重复停机。",
    "START_UNCONFIRMED": "未证实启动，请刷新核对原实例。不要直接重复启动。",
    "SERVICE_UNAVAILABLE": "无法确认服务状态，请在原应用中核对。请勿重复发送。",
    "INCOMPATIBLE": "版本不兼容。请使用匹配的应用核对来源。",
    "BACKUP_EXISTS": "备份文件已经存在，请改用新文件名并重新核对。",
    "ROOT_EXISTS": "恢复目录已存在。请指定尚不存在的新目录并重新预演。",
    "BACKUP_DIGEST": "备份摘要不匹配。请独立核对原件及可信的完整摘要。",
    "BACKUP_INVALID": "未通过备份完整性检查。请核对原件及来源。",
    "BACKUP_OVERLAP": "请选择应用和控制器外部的独立私有位置。",
    "BACKUP_LIMIT": "台账超过离线备份上限，请保留原件并核对容量。",
    "UNSAFE_ROOT": "请选择仅限本人访问的本机目录。",
    "UNSAFE_PATH": "请使用普通的本机路径，避开链接、联接点和共享目录。",
    "LOCAL_IO": "未能确认操作结果。请核对实际状态与路径，切勿直接重试。",
}
_SHA = re.compile(r"[0-9a-f]{64}")
_LAUNCHER = re.compile(r"research/sessions/open-[a-f0-9]{16}\.html")
_INK, _MUTED, _LIGHT, _NAVY = "#172f3d", "#516878", "#f3f7f9", "#142e3a"
_GREEN, _PAPER, _WARN = "#067566", "#ffffff", "#93371d"


@dataclass(frozen=True)
class _Reply:
    data: Record
    error: str
    overview: Record
    refresh_error: str


def _call(operation: Callable[[], Record]) -> tuple[Record, str]:
    try:
        return operation(), ""
    except Problem as exc:
        if re.fullmatch("[A-Z][A-Z_0-9]{1,64}", exc.code):
            return {}, exc.code
    except Exception:
        pass
    return {}, "LOCAL_IO"


def _execute(center: Center, name: str, operation: Callable[[], Record]) -> _Reply:
    """No Tk calls on this thread. Read back even a refused or ambiguous control request."""
    data, error = _call(operation)
    if name == "overview":
        return _Reply({}, "", data, error)
    if name in _CONTROL:
        current, failure = _call(center.overview)
        return _Reply(data, error, current, failure)
    return _Reply(data, error, {}, "")


def _summary(data: Record) -> str:
    counts = data["counts"]
    lines = [
        f"项目 {counts['projects']}    计划 {counts['plans']}    任务 {counts['tasks']}"
        f"    逐轮记录 {counts['points']}    报告 {counts['reports']}    事件 {counts['events']}",
        f"排队 {counts['queued']}    未消费审批 {counts['approved']}"
        f"    已消费审批 {counts['consumed']}"
        f"    未撤销授权 {counts['shared']} / {counts['grants']}",
    ]
    if "races" in counts:
        lines.append(
            f"分轮搜索 {counts['races']}    其中未结束 {counts['active_races']}"
            f"    已入队轮次 {counts['race_rounds']}"
        )
    if "series" in counts:
        lines.append(
            f"指标文件 {counts['series']}    就绪 {counts['series_ready']}"
            f"    等待核验 {counts['series_queued']}    接收暂停 {counts['series_paused']}"
        )
        lines.append(
            f"已接收 {counts['series_bytes']:,} B    未接收预留 {counts['series_reserved']:,} B"
        )
    return "\n".join(lines)


def _impact(data: Record) -> str:
    return (
        f"阻断排队任务 {data['blocked']} 项    退回审批 {data['reset_approvals']} 项"
        f"    撤销授权 {data['revoked']} 项"
        f"    停止后续晋级 {data.get('retired_races', 0)} 项"
    )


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
    style.configure("TNotebook", borderwidth=0, tabmargins=(0, 0, 0, 0))
    style.configure("TNotebook.Tab", padding=(18, 9), borderwidth=0)
    style.map(
        "TNotebook.Tab",
        padding=[("selected", (18, 9)), ("!selected", (18, 9))],
        background=[("selected", _PAPER), ("!selected", _LIGHT)],
        foreground=[("selected", _GREEN), ("!selected", _MUTED)],
    )
    style.configure("Paper.TFrame", background=_PAPER)
    style.configure("Nav.TFrame", background=_NAVY)
    style.configure("TLabel", background=_PAPER)
    style.configure("Title.TLabel", font=(family, 15, "bold"), foreground=_PAPER, background=_NAVY)
    style.configure(
        "Badge.TLabel", background=_NAVY, foreground="#98e5d4", font=(family, 11, "bold")
    )
    style.configure("Head.TLabel", font=(family, 11, "bold"))
    style.configure("Hint.TLabel", foreground=_MUTED)
    style.configure("Fact.TLabel", foreground=_GREEN, font=(family, 10, "bold"))
    style.configure("Alert.TLabel", foreground=_WARN, background=_LIGHT)
    style.configure("Footer.TLabel", foreground=_MUTED, background=_LIGHT)
    style.configure("TEntry", padding=6, fieldbackground=_PAPER, bordercolor="#ccd9df")
    style.configure("TButton", padding=(10, 7), relief="flat", borderwidth=0)
    style.configure("Main.TButton", foreground=_PAPER, background=_GREEN)
    style.configure("Danger.TButton", foreground=_WARN)
    style.map(
        "Main.TButton",
        background=[("disabled", "#e6ecef"), ("active", "#045c51")],
        foreground=[("disabled", "#657b88"), ("!disabled", _PAPER)],
    )
    style.configure("Horizontal.TProgressbar", background=_GREEN, troughcolor="#dbe4e8")


class Window:
    """One pending operation at most. Only the main thread reads or changes widgets."""

    def __init__(self, root: tk.Tk, center: Center) -> None:
        from tkinter import ttk

        self.root = root
        self.center = center
        self.buttons: dict[str, ttk.Button] = {}
        self.entries: dict[str, ttk.Entry] = {}
        self.fields: dict[str, tk.StringVar] = {}
        self.text: dict[str, tk.StringVar] = {}
        self._tickets: dict[str, str] = {}
        self._allowed: set[str] = set()
        self._review = ""
        self._edition = self._pending_edition = 0
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="maintenance")
        self._pending: Future[_Reply] | None = None
        self._modal = False
        self._name = ""
        self.error = ""
        root.title("LabMoor · 本机维护")
        root.configure(background=_LIGHT)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.report_callback_exception = lambda kind, exc, tb: self._fail("LOCAL_IO")
        _appearance(root)
        self._width = min(960, root.winfo_screenwidth() - 40)
        height = min(660, root.winfo_screenheight() - 90)
        root.geometry(f"{self._width}x{height}")
        root.minsize(min(self._width, 720), min(height, 510))
        header = ttk.Frame(root, style="Nav.TFrame", padding=(22, 14))
        header.pack(fill="x")
        ttk.Label(header, text="LabMoor   ·   本机维护", style="Title.TLabel").pack(side="left")
        self._label(header, "badge", "正在读取", "Badge.TLabel").pack(side="right")

        footer = ttk.Frame(root, padding=(22, 8))
        footer.pack(side="bottom", fill="x")
        self._limits = ttk.Button(header, text="资源上限…", command=self._settings)
        self._limits.pack(side="right", padx=10)
        self.progress = ttk.Progressbar(footer, mode="indeterminate", length=108)
        self.feedback = self._label(footer, "feedback", "", "Footer.TLabel")
        self.feedback.configure(wraplength=min(self._width - 170, 540))
        self.feedback.pack(side="left", fill="x", expand=True)

        self.tabs = ttk.Notebook(root)
        self.tabs.pack(fill="both", expand=True, padx=16, pady=(10, 0))
        self.tabs.enable_traversal()
        self._service(self._page("服务与安装"))
        self._backup(self._page("离线备份"))
        self._restore(self._page("校验与恢复"))
        for number in range(3):
            root.bind(f"<Alt-Key-{number + 1}>", partial(self._switch, number))
        root.bind("<F5>", lambda event: self._refresh())
        root.bind("<Control-w>", lambda event: self.close())
        self._refresh()

    @property
    def busy(self) -> bool:
        return self._pending is not None or self._modal

    def _switch(self, number: int, event: tk.Event[tk.Misc]) -> str:
        self.tabs.select(number)  # type: ignore[no-untyped-call]
        self.tabs.focus_set()
        return "break"

    def _page(self, title: str) -> ttk.Frame:
        import tkinter as tk
        from tkinter import ttk

        outer = ttk.Frame(self.tabs, style="Paper.TFrame")
        self.tabs.add(outer, text=title)
        canvas = tk.Canvas(outer, background=_PAPER, highlightthickness=0, borderwidth=0)
        scroll = ttk.Scrollbar(outer, command=canvas.yview, orient="vertical")
        canvas.configure(yscrollcommand=scroll.set, yscrollincrement=12)
        scroll.pack(side="right", fill="y")
        canvas.pack(fill="both", expand=True)
        pane = ttk.Frame(canvas, style="Paper.TFrame", padding=(18, 16))
        anchor = canvas.create_window(0, 0, window=pane, anchor="nw")
        pane.columnconfigure(1, weight=1)
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(anchor, width=e.width))

        def resize(event: tk.Event[tk.Misc]) -> None:
            canvas.configure(scrollregion=(0, 0, event.width, event.height))
            for label in pane.winfo_children():
                if isinstance(label, ttk.Label) and label.grid_info().get("columnspan") == 3:
                    label.configure(wraplength=max(240, event.width - 45))

        def reveal(event: tk.Event[tk.Misc]) -> None:
            field = event.widget
            if pane not in (field.master, getattr(field.master, "master", None)):
                return
            y = field.winfo_rooty() - pane.winfo_rooty()
            if y < canvas.canvasy(0) or y + field.winfo_height() > canvas.canvasy(
                canvas.winfo_height()
            ):
                canvas.yview_moveto(max(0, y - 25) / max(1, pane.winfo_height()))

        def wheel(event: tk.Event[tk.Misc]) -> None:
            if outer.winfo_ismapped() and pane.winfo_height() > canvas.winfo_height():
                canvas.yview_scroll(-3 if event.num == 4 or event.delta > 0 else 3, "units")

        for action in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.root.bind(action, wheel, add=True)
        pane.bind("<Configure>", resize)
        self.root.bind("<FocusIn>", reveal, add=True)
        return pane

    def _label(self, parent: tk.Misc, key: str, value: str, style: str = "TLabel") -> ttk.Label:
        import tkinter as tk
        from tkinter import ttk

        self.text[key] = tk.StringVar(self.root, value)
        return ttk.Label(parent, textvariable=self.text[key], style=style, justify="left")

    def _line(
        self, pane: ttk.Frame, row: int, value: str, key: str = "", style: str = "Hint.TLabel"
    ) -> None:
        label = self._label(pane, key or value, value, style)
        label.configure(wraplength=min(620, self._width - 120))
        label.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(4, 5))

    def _button(
        self,
        parent: ttk.Frame,
        name: str,
        title: str,
        command: Callable[[], None],
        style: str = "TButton",
    ) -> ttk.Button:
        from tkinter import ttk

        button = ttk.Button(parent, text=title, command=command, style=style)

        def invoke(event: tk.Event[tk.Misc]) -> str:
            button.invoke()
            return "break"

        button.bind("<Return>", invoke)
        self.buttons[name] = button
        return button

    def _actions(self, pane: ttk.Frame, row: int, names: tuple[str, ...]) -> None:
        from tkinter import ttk

        group = ttk.Frame(pane, style="Paper.TFrame")
        group.grid(row=row, column=0, columnspan=3, sticky="w", pady=6)
        for key in names:
            style = "TButton"
            if key in {"open", "start", "export", "restore"}:
                style = "Main.TButton"
            if key in {"stop", "recover", "pair"}:
                style = "Danger.TButton"
            btn = self._button(group, key, _LABELS[key], partial(self._command, key), style)
            btn.pack(side="left", padx=(0, 8))

    def _field(
        self,
        pane: ttk.Frame,
        row: int,
        key: str,
        title: str,
        chooser: str = "",
        *,
        output: bool = False,
        fixed: bool = False,
    ) -> None:
        import tkinter as tk
        from tkinter import ttk

        ttk.Label(pane, text=title).grid(row=row, column=0, sticky="w", padx=(0, 12))
        var = tk.StringVar(self.root)
        if key == "source":
            var.set(str(self.center.home))
        entry = ttk.Entry(
            pane,
            textvariable=var,
            width=24,
            font="TkFixedFont" if fixed else "TkDefaultFont",
            exportselection=False,
        )
        entry.grid(row=row, column=1, columnspan=1 if chooser else 2, sticky="ew", pady=5)
        self.entries[key] = entry
        if output:
            entry.state(["readonly"])
            self.text[key] = var
        else:
            self.fields[key] = var
            var.trace_add("write", lambda *_: self._changed(key))
        if chooser:
            button = self._button(pane, "choose_" + key, chooser, partial(self._choose, key))
            button.grid(row=row, column=2, sticky="e", padx=(8, 0))

    def _service(self, pane: ttk.Frame) -> None:
        self._line(pane, 0, "本机 CPU 控制器", style="Head.TLabel")
        self._line(pane, 1, "尚未核对绑定", "version", "Fact.TLabel")
        self._field(pane, 2, "home", "绑定目录", output=True)
        self.text["home"].set(str(self.center.home))
        self._field(pane, 3, "build", "构建 SHA-256", output=True, fixed=True)
        self._field(pane, 4, "wheel", "安装包 SHA-256", output=True, fixed=True)
        self._line(pane, 5, "", "counts", "Head.TLabel")
        self._line(pane, 6, "", "history")
        self._actions(pane, 7, ("overview", "start", "open", "pair", "recover"))
        self._actions(pane, 8, ("pause", "resume", "drain", "stop"))
        self._line(pane, 9, "", "hint")
        self._line(pane, 10, "关闭维护窗口不停止服务。F5 刷新状态，Alt + 1 / 2 / 3 切换页签。")
        self._line(pane, 11, "", "launcher", "Fact.TLabel")

    def _backup(self, pane: ttk.Frame) -> None:
        self._line(pane, 0, "从已停机的控制器创建备份", style="Head.TLabel")
        self._line(pane, 1, "先用原应用停机。可选旧版目录，只核对和导出，不会更换此安装的绑定。")
        self._field(pane, 2, "source", "来源目录", "选择来源")
        self._field(pane, 3, "output", "新备份文件", "选择位置")
        self._line(
            pane, 4, "请在应用与控制器之外选择私有目录。填写路径后核对，修改任一路径须重新核对。"
        )
        self._actions(pane, 5, ("inspect", "export"))
        self._line(pane, 6, "尚未核对来源", "origin", "Fact.TLabel")
        self._line(pane, 7, "", "inventory", "TLabel")
        self._field(pane, 8, "checksum", "备份 SHA-256", output=True, fixed=True)
        self._line(
            pane,
            9,
            "导出成功后，请在另一处可信位置保存完整摘要和来源标识。"
            "备份含私有明文、历史记录和已收指标文件，勿共享。",
        )

    def _restore(self, pane: ttk.Frame) -> None:
        self._line(pane, 0, "独立校验与异地恢复", style="Head.TLabel")
        self._line(
            pane, 1, "从可信渠道取得完整的 64 位小写摘要。请选择已有私有文件夹，再填写新目录名。"
        )
        self._field(pane, 2, "file", "已有备份", "选择文件")
        self._field(pane, 3, "sha256", "预期 SHA-256", fixed=True)
        self._field(pane, 4, "target", "新控制根", "选择上级")
        self._actions(pane, 5, ("verify", "rehearse", "restore"))
        self._line(
            pane, 6, "校验仅检查备份。预演在临时目录进行，不留下目标。", "result", "Fact.TLabel"
        )
        self._line(pane, 7, "", "effects", "Head.TLabel")
        self._line(pane, 8, "", "restored", "TLabel")
        self._line(
            pane,
            9,
            "仅创建全新、已停机且调度暂停的控制根。原应用继续绑定原目录。"
            "每次恢复前须先预演并核对受影响的任务、审批和授权。",
            "next",
        )

    def _set(self, **values: str) -> None:
        for key, value in values.items():
            self.text[key].set(value)

    def _clear(self, group: str) -> None:
        self._tickets.pop(group, None)
        if group == "export":
            self._set(origin="请核对停机来源", inventory="", checksum="")
        else:
            self._review = ""
            self._set(
                result="请选择备份并核对可信摘要。修改输入后须重新预演。",
                effects="",
                restored="",
                next="新目录必须原先不存在。原应用和原控制根保持不变。",
            )

    def _changed(self, field: str) -> None:
        self._edition += 1
        backup = field in {"source", "output"}
        self._clear("export" if backup else "restore")
        if self._pending is None:
            self.error = ""
            self.feedback.configure(style="Footer.TLabel")
            self._set(
                feedback="路径已更改，请重新核对停机来源。"
                if backup
                else "输入已更改。请核对备份和可信摘要，恢复前须重新预演。"
            )
        if not self.busy:
            self._enable()

    def _settings(self) -> None:
        from ..limits_window import open_editor

        if self.busy:
            return
        self._modal = True
        try:
            open_editor(self.center.home, parent=self.root)
        finally:
            self._modal = False
            self._refresh()

    def _enable(self) -> None:
        self._limits.state(["disabled"] if self.busy else ["!disabled"])
        for key in self.fields:
            self.entries[key].state(["disabled" if self.busy else "!disabled"])
        allowed = self._allowed | {"overview"}
        values = {key: var.get() for key, var in self.fields.items()}
        if values["source"]:
            allowed.add("inspect")
            if values["output"] and "export" in self._tickets:
                allowed.add("export")
        if values["file"] and _SHA.fullmatch(values["sha256"]):
            allowed.add("verify")
            if values["target"]:
                allowed.add("rehearse")
                if "restore" in self._tickets:
                    allowed.add("restore")
        for name, button in self.buttons.items():
            active = not self.busy and (name in allowed or name.startswith("choose_"))
            button.state(["!disabled" if active else "disabled"])

    def _choose(self, key: str) -> None:
        from tkinter import filedialog

        if self.busy:
            return
        self._modal = True
        try:
            types = [("LabMoor 备份", "*.lmb"), ("所有文件", "*")]
            if key == "output":
                path = filedialog.asksaveasfilename(
                    parent=self.root,
                    title="选择未使用的备份文件名",
                    defaultextension=".lmb",
                    filetypes=types,
                    confirmoverwrite=False,
                )
            elif key == "file":
                path = filedialog.askopenfilename(
                    parent=self.root, title="选择已有备份", filetypes=types
                )
            else:
                path = filedialog.askdirectory(
                    parent=self.root,
                    title="选择已停机的控制根" if key == "source" else "选择新控制根的上级目录",
                    mustexist=True,
                )
                if path and key == "target":
                    path = str(Path(path) / "LabMoor-restored")
            if path:
                self.fields[key].set(str(path))
                self.entries[key].xview_moveto(1)
        finally:
            self._modal = False
            self._enable()

    def _confirm(self, key: str, detail: str) -> bool:
        from tkinter import messagebox

        self._modal = True
        try:
            return messagebox.askyesno(
                title="LabMoor · 本机维护",
                message=_LABELS[key] + "？",
                detail=detail,
                icon=messagebox.WARNING,
                default=messagebox.NO,
                parent=self.root,
            )
        finally:
            self._modal = False
            self._enable()

    def _refresh(self) -> None:
        if not self.busy:
            self._command("overview")

    def _command(self, key: str) -> None:
        if self.busy or self.buttons[key].instate(["disabled"]):
            return
        fn: Callable[[], Record]
        if key == "overview":
            fn = self.center.overview
        elif key in _CONTROL:
            if key not in self._allowed:
                return
            if not self._confirm(
                key,
                f"{self.text['version'].get()}\n{self.text['badge'].get()}\n"
                f"{self.text['counts'].get()}\n"
                f"{self.center.home}\n\n{_CONTROL[key][1]}",
            ):
                return
            fn = partial(self.center.control, key, self._tickets.pop("control"))
            if "export" in self._tickets:
                self._clear("export")
        else:
            values = {name: var.get() for name, var in self.fields.items()}
            source, output = Path(values["source"]), Path(values["output"])
            file, pin, target = Path(values["file"]), values["sha256"], Path(values["target"])
            if key == "inspect":
                fn = partial(self.center.inspect, source)
            elif key == "export":
                if not self._confirm(
                    key,
                    f"{self.text['origin'].get()}\n来源  {source}\n新文件  {output}\n\n"
                    "备份将保留私有实验内容、指标原件与历史记录。请确认只保存在本人私有目录。",
                ):
                    return
                fn = partial(self.center.export, source, output, self._tickets.pop("export"))
            elif key == "verify":
                fn = partial(self.center.verify, file, pin)
            elif key == "rehearse":
                fn = partial(self.center.rehearse, file, pin, target)
            elif key == "restore":
                if not self._confirm(
                    key,
                    f"{self._review}\n备份  {file}\nSHA-256  {pin}\n新目录  {target}\n\n"
                    "仅创建新控制根，初始停机且调度暂停。原安装绑定保持不变。",
                ):
                    return
                fn = partial(self.center.restore, file, pin, target, self._tickets.pop("restore"))
            else:
                return
            self._clear("export" if key in {"inspect", "export"} else "restore")
        if key == "overview" or key in _CONTROL:
            self._tickets.pop("control", None)
            self._allowed.clear()
            self._set(badge="正在核对状态", launcher="")
        self.error = ""
        self._name = key
        self._pending_edition = self._edition
        self._set(feedback=f"正在{_LABELS[key]}…  请等待本机返回结果。")
        self.feedback.configure(style="Footer.TLabel")
        self._pending = self._pool.submit(_execute, self.center, key, fn)
        self._enable()
        self.progress.pack(side="right", padx=(8, 0), before=self.feedback)
        self.progress.start(15)
        self.root.after(45, self._poll)

    def _fail(self, code: str) -> None:
        self.error = code
        hint = _ERRORS.get(code, "操作未确认。请核对来源、状态和输入，再决定下一步。")
        self.feedback.configure(style="Alert.TLabel")
        self._set(feedback=f"{code}  ·  {hint}")

    def _poll(self) -> None:
        pending = self._pending
        if pending is None:
            return
        if not pending.done():
            self.root.after(45, self._poll)
            return
        self.progress.stop()
        self.progress.pack_forget()
        key = self._name
        try:
            reply = pending.result()
            if reply.refresh_error:
                self._set(
                    badge="状态未证实",
                    counts="",
                    history="",
                    hint="请重新核对原安装与服务。",
                    version="当前状态未证实",
                    build="",
                    wheel="",
                )
                self._fail(reply.refresh_error)
                return
            if reply.overview:
                self._status(reply.overview)
            if reply.error:
                self._fail(reply.error)
            elif key not in _CONTROL and self._pending_edition != self._edition:
                self._fail("REVIEW_REQUIRED")
            elif key == "overview":
                self._set(feedback="已读取绑定控制器。此窗口仅在手动刷新或操作后更新状态。")
            elif key in _CONTROL:
                self._control(key, reply.data)
            else:
                self._offline(key, reply.data)
        except Exception:
            self._tickets.clear()
            self._allowed.clear()
            self._fail("LOCAL_IO")
        finally:
            self._pending = None
            self._enable()

    def _status(self, data: Record) -> None:
        service, mode, c = data["service"], data["mode"], data["counts"]
        hints = {
            "STOPPED": "已停机。可前往「离线备份」。启动服务与打开工作台须分别确认。",
            "DIFFERENT_BUILD": "另一构建正在运行。请回原安装核对并停机，此处不接管。",
            "UNCONFIRMED": "请先核实原进程已退出。仅在核对后再恢复服务，勿手动结束进程。",
            "ONLINE": "暂停不打断在途工作。排空后保留暂缓任务。需要备份时，请先停止服务。",
        }
        prefix = "启动后" if service == "STOPPED" else ""
        self._set(
            badge=f"已绑定  ·  {_SERVICE[service]}  ·  {prefix}{_MODE[mode]}",
            version=f"LabMoor {data['version']}    ·    {data['api']}    ·    "
            f"结构版本 {data['schema']}    ·    控制器 {data['controller_tag']}",
            build=data["build"],
            wheel=data["wheel_sha256"],
            counts=f"并发上限 {data['capacity']}    排队 {c.get('QUEUED', 0)}    "
            f"执行中 {c.get('RUNNING', 0)}    正在取消 {c.get('CANCEL_REQUESTED', 0)}",
            history=f"成功 {c.get('SUCCEEDED', 0)}    失败 {c.get('FAILED', 0)}    "
            f"已取消 {c.get('CANCELLED', 0)}    中断 {c.get('INTERRUPTED', 0)}    "
            f"阻断 {c.get('BLOCKED', 0)}\n最近读取  {data['at']}",
            hint=hints[service],
        )
        self._tickets["control"] = data["ticket"]
        self._allowed = set(data["actions"]) & _CONTROL.keys()

    def _control(self, key: str, data: Record) -> None:
        if data.get("action") != key:
            self._fail("LOCAL_IO")
            return
        if key in ("open", "pair"):
            if data["opened"] is False and "return_url" in data:
                self._set(
                    feedback="请在记住的浏览器中打开下方网址。已换浏览器时可选择「重新配对」。",
                    launcher=data["return_url"],
                )
            elif data["opened"] is False and _LAUNCHER.fullmatch(data["launcher"]):
                self._set(
                    feedback="浏览器未自动打开。请在本机私下打开配对文件，切勿分享。",
                    launcher="请在 3 分钟内打开绑定目录中的  " + data["launcher"],
                )
            elif data["opened"] is True:
                self._set(feedback="已向浏览器发出打开请求。请在工作台核对配对结果。")
            else:
                self._fail("LOCAL_IO")
            return
        self._set(feedback=f"已收到「{_LABELS[key]}」回执。当前状态已重新读取。")

    def _offline(self, key: str, data: Record) -> None:
        counts = _summary(data)
        if key in {"inspect", "export", "verify"}:
            source = (
                f"来源 {data['controller_tag']}    结构版本 {data['schema']}"
                f"    并发上限 {data['capacity']}"
            )
            if key == "inspect":
                self._tickets["export"] = data["ticket"]
                self._set(origin=source, inventory=counts, feedback="来源已核对，尚未写入备份。")
                return
            if not data["verified"] or not _SHA.fullmatch(data["sha256"]):
                self._fail("LOCAL_IO")
                return
            if key == "export":
                self._set(
                    origin=source,
                    inventory=counts,
                    checksum=data["sha256"],
                    feedback="已创建并复核新备份。请另存完整摘要，勿将包与摘要一起公开。",
                )
            else:
                self._set(
                    result=source,
                    restored=counts,
                    effects=f"台账 {data['ledger_bytes']:,} B    备份时间 {data['at']}",
                    feedback="备份通过独立校验。请确认目标，预演后再决定是否恢复。",
                )
            return
        if data["service"] != "STOPPED" or data["mode"] != "PAUSED":
            self._fail("LOCAL_IO")
            return
        source = f"来源 {data['source_controller_tag']}    结构版本 {data['source_schema']}"
        impact = _impact(data)
        if key == "rehearse" and data["dry_run"] is True and data["restored"] is False:
            self._review = source + "\n" + impact
            self._tickets["restore"] = data["ticket"]
            self._set(
                result=source + f"    →    新版本 {data['schema']}    ·    仅预演",
                effects=impact,
                restored=counts,
                feedback="预演完成，尚未发布。请核对影响与目标，再决定是否恢复。",
                next="新根将停机且调度暂停。每次恢复只使用本次预演，失败后必须重新预演。",
            )
        elif key == "restore" and data["dry_run"] is False and data["restored"] is True:
            tag = data["controller_tag"]
            self._set(
                result=f"新控制器 {tag}    结构版本 {data['schema']}    已停机 · 调度暂停",
                effects=impact,
                restored=counts,
                feedback="已创建新控制根。原安装和绑定保持不变。",
                next=f"请用新应用目录绑定新控制根，核对标识 {tag}。"
                "先核对历史、任务与授权，再决定是否恢复调度。",
            )
        else:
            self._fail("LOCAL_IO")

    def close(self) -> None:
        if self.busy:
            self._set(feedback="操作尚未结束，请等待结果后再关闭。当前操作不会中断。")
            return
        self._tickets.clear()
        self._pool.shutdown(wait=True)
        for value in self.fields.values():
            for modes, callback in value.trace_info():
                for mode in modes:
                    value.trace_remove(mode, callback)
        self.root.report_callback_exception = lambda kind, exc, tb: None
        self.root.destroy()


def create(center: Center) -> Window:
    """Build a withdrawn window. Loading the CLI alone requires no Tk installation."""
    if current_thread() is not main_thread():
        raise Problem("MAINTENANCE_UI_UNAVAILABLE", 3)
    try:
        import tkinter as tk
    except (ImportError, RuntimeError, OSError):
        raise Problem("MAINTENANCE_UI_UNAVAILABLE", 3) from None

    # Do not run per-user Tk profiles, even when embedded outside isolated Python.
    class Root(tk.Tk):
        def readprofile(self, baseName: str, className: str) -> None:
            pass

    try:
        root = Root(className="LabMoor")
        root.withdraw()
    except (tk.TclError, RuntimeError, OSError):
        raise Problem("MAINTENANCE_UI_UNAVAILABLE", 3) from None
    try:
        return Window(root, center)
    except (tk.TclError, ImportError):
        root.destroy()
        raise Problem("MAINTENANCE_UI_UNAVAILABLE", 3) from None


def run(center: Center) -> None:
    window = create(center)
    window.root.deiconify()
    window.root.mainloop()
