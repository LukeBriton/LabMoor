"""Local, operator-only editor for one selected controller. Never start a service."""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

from . import operator_limits as limits
from .private import Problem, Record, require

if TYPE_CHECKING:
    import tkinter as tk


def open_editor(home: Path, *, parent: tk.Tk | None = None) -> Record:
    try:
        import tkinter as tk
    except (ImportError, RuntimeError, OSError):
        raise Problem("MAINTENANCE_UI_UNAVAILABLE", 3) from None
    try:
        return _editor(home, parent)
    except tk.TclError:
        raise Problem("MAINTENANCE_UI_UNAVAILABLE", 3) from None


def _editor(home: Path, parent: tk.Tk | None) -> Record:
    import tkinter as tk
    from tkinter import messagebox, ttk

    class Root(tk.Tk):
        def readprofile(self, baseName: str, className: str) -> None:
            pass

    root: tk.Tk | tk.Toplevel = Root(className="LabMoor") if parent is None else tk.Toplevel(parent)
    root.withdraw()
    root.title("LabMoor  ·  资源上限")
    root.resizable(True, True)
    try:
        state = limits.review(home, {})
    except (Problem, OSError) as exc:
        reason = exc.code if isinstance(exc, Problem) else "FILE_UNAVAILABLE"
        messagebox.showerror(
            "无法读取资源上限", "请核对本机控制根及其配置文件。\n" + reason, parent=root
        )
        root.destroy()
        raise
    cpu = state["target"] == "local-cpu"
    options = limits.CPU if cpu else limits.RESEARCH
    title = "本机 CPU 控制器" if cpu else "研究工作台"
    saved = False
    panel = ttk.Frame(root, padding=(20, 16))
    panel.pack(fill="both", expand=True)
    panel.columnconfigure(0, weight=1)
    panel.rowconfigure(2, weight=1)
    ttk.Label(panel, text=title + "   /   资源上限", font=("Microsoft YaHei UI", 14, "bold")).grid(
        sticky="w"
    )
    subtitle = tk.StringVar(root)
    ttk.Label(panel, textvariable=subtitle).grid(sticky="w", pady=(3, 12))
    tabs = ttk.Notebook(panel)
    tabs.grid(sticky="nsew")
    fields: dict[str, tk.StringVar] = {}
    hint = {
        limits.JOB: "65536 MiB = 64 GiB。超过 8 GiB、三卡以上或放宽利用率须由 3.5 支持。\n"
        "利用率设为 100 允许高负载共享。仍逐卡检查显存和预留，共用可能拖慢其他任务。",
        limits.DIR: "模型与数据集按节点合计。下调不会删除目录。旧 Runner 每次最多引用 8 项。",
        limits.MCP: "只用于经独立批准的单机 CPU 试验。每项还要满足作业上限和授权剩余时间。",
        limits.LOCAL: f"建库时并发为 {state['initial_workers']}。保存前请先正常停止 CPU 控制器。",
        limits.SEARCH: "新搜索按各轮累计训练次数和轮数计算。已经批准的搜索保留原预算。",
        limits.GRANT: "调高上限不会延期或重新签发授权。已使用的草稿额度不会清零。",
    }
    for group in dict.fromkeys(o.group for o in options.values()):
        tab = ttk.Frame(tabs, padding=(14, 10))
        tabs.add(tab, text="  " + group + "  ")
        tab.columnconfigure(0, weight=1)
        for col, text in enumerate(("上限", "设定值", "范围", "默认值")):
            ttk.Label(tab, text=text).grid(row=0, column=col, sticky="w", padx=6, pady=5)
        row = 0
        for key, opt in options.items():
            if opt.group != group:
                continue
            row += 1
            fields[key] = tk.StringVar(root)
            ttk.Label(tab, text=opt.title).grid(row=row, column=0, sticky="w", padx=6, pady=4)
            ttk.Entry(tab, textvariable=fields[key], width=18, name=key).grid(
                row=row, column=1, padx=6
            )
            ttk.Label(tab, text=f"{opt.minimum:,} – {opt.maximum:,}").grid(
                row=row, column=2, sticky="w", padx=6
            )
            ttk.Label(tab, text=f"{opt.default:,}").grid(row=row, column=3, sticky="e", padx=6)
        ttk.Label(tab, text=hint[group], wraplength=610, justify="left", foreground="#26587b").grid(
            row=row + 1, column=0, columnspan=4, sticky="w", padx=6, pady=(14, 4)
        )
    status = tk.StringVar(root)
    ttk.Label(panel, textvariable=status, wraplength=650).grid(sticky="w", pady=(12, 8))
    buttons = ttk.Frame(panel)
    buttons.grid(sticky="ew")

    def populate(values: Record, note: str) -> None:
        for k, field in fields.items():
            field.set(str(values[k]))
        subtitle.set(
            f"本机控制根  {state['controller_tag']}     修订 {state['generation']}   本机设置"
        )
        status.set(note)

    def save() -> None:
        nonlocal state, saved
        try:
            changes = {}
            for key, field in fields.items():
                text = field.get().strip()
                opt = options[key]
                if (
                    not re.fullmatch(r"(0|[1-9][0-9]{0,15})", text)
                    or not opt.minimum <= int(text) <= opt.maximum
                ):
                    messagebox.showerror(
                        "请检查数值",
                        f"{opt.title}\n请输入 {opt.minimum} 至 {opt.maximum} 的整数。",
                        parent=root,
                    )
                    return
                changes[key] = int(text)
            stage = limits.review(home, changes, expected=state["base"])
            if not stage["changes"]:
                status.set("数值与当前配置相同。")
                return
            lines = [
                f"{options[k].title}    {v['before']:,} → {v['after']:,}"
                for k, v in stage["changes"].items()
            ]
            if not messagebox.askyesno(
                "确认保存到" + title,
                "\n".join(lines) + "\n\n仅更新此控制根，不会提交任务或升级远端。",
                default="no",
                parent=root,
            ):
                return
            state = limits.review(home, changes, expected=state["base"], confirm=stage["confirm"])
            require(state["saved"], "LIMITS_CHANGED")
            saved = True
            populate(state["values"], "已保存。刷新工作台并重新预览作业，现有记录不变。")
        except (OSError, Problem) as exc:
            reason = exc.code if isinstance(exc, Problem) else "FILE_UNAVAILABLE"
            messagebox.showerror(
                "无法确认保存",
                (
                    "请等起草授权到期，或由操作者先撤销它。"
                    if reason == "ACTIVE_DRAFT_GRANT"
                    else "请关闭后重开以核对最新设置，确认本机没有写入冲突。\n" + reason
                ),
                parent=root,
            )

    ttk.Button(
        buttons,
        text="填入默认值",
        command=lambda: populate(limits.defaults(cpu), "尚未保存，请先核对数值。"),
    ).pack(side="left")
    ttk.Button(
        buttons, text="撤销编辑", command=lambda: populate(state["values"], "已撤销本次编辑。")
    ).pack(side="left", padx=6)
    ttk.Button(buttons, text="预览并保存…", command=save, name="review").pack(side="right")
    ttk.Button(buttons, text="关闭", command=root.destroy).pack(side="right", padx=6)
    populate(state["values"], "设置限制后续申请，不会更改服务器、已有记录或运行中的作业。")
    root.deiconify()
    if parent is None:
        root.mainloop()
    else:
        root.transient(parent)
        root.grab_set()
        parent.wait_window(root)
    return dict(target=state["target"], saved=saved, generation=state["generation"])
