"""项目包导出预览与导入预览确认对话框。"""

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .. import package, theme
from ..version import PACKAGE_FORMAT_VERSION
from .common import center_over

STATUS_LABELS = {
    "new": "新增",
    "reuse": "复用已有",
    "conflict_rename": "同名冲突→重命名",
    "skipped": "冲突→跳过",
    "missing": "缺失",
}


def export_project(app, macros, owner="当前宏", all_macros=None):
    """导出前展示条数、依赖子脚本、模板和缺失警告，再写出 .ldq 项目包。"""
    if not macros:
        messagebox.showinfo("导出项目包", "没有可导出的宏或脚本。", parent=app.root)
        return False
    try:
        prepared = package.prepare_export(macros, all_macros=all_macros)
    except Exception as exc:
        messagebox.showerror("导出预览", str(exc), parent=app.root)
        return False
    doc = prepared["document"]
    script_count = sum(1 for m in doc["macros"] if m.get("kind") == "script")
    record_count = len(doc["macros"]) - script_count
    selected_ids = {m.get("id") for m in macros}
    child_count = sum(1 for m in doc["macros"] if m.get("id") not in selected_ids)
    lines = [
        "将导出 %d 个项目（脚本 %d，录制宏 %d）；自动带入被调用子脚本 %d 个。"
        % (len(doc["macros"]), script_count, record_count, child_count),
        "包含模板：%d 张" % len(prepared["templates"]),
    ]
    if prepared.get("missing_scripts"):
        lines.append("")
        lines.append("警告：缺少 %d 个被调用的子脚本（已记入清单，导入时会提示）："
                     % len(prepared["missing_scripts"]))
        for item in prepared["missing_scripts"][:8]:
            lines.append("  - %s（引用自 %s）" % (
                item.get("id", ""), item.get("referenced_by", "")))
    if prepared["templates"]:
        lines.append("  " + "、".join(t["name"] for t in prepared["templates"][:6])
                     + (" 等" if len(prepared["templates"]) > 6 else ""))
    if prepared["missing"]:
        lines.append("")
        lines.append("警告：缺少 %d 张模板，仍可导出，但导入后运行前需重新选择：" %
                     len(prepared["missing"]))
        for ref in prepared["missing"][:8]:
            lines.append("  - " + ref)
    if prepared["warnings"]:
        other = [w for w in prepared["warnings"] if "缺失" not in w]
        for warning in other[:5]:
            lines.append("提示：" + warning)
    lines.append("")
    lines.append("项目包会内嵌模板图片和格式版本，可在另一台电脑直接导入。")
    if not messagebox.askyesno("导出预览 - %s" % owner, "\n".join(lines),
                               parent=app.root):
        return False

    initial = "%s.ldq" % (macros[0].name if len(macros) == 1 else "连点器项目")
    path = filedialog.asksaveasfilename(
        title="保存项目包", parent=app.root, defaultextension=".ldq",
        initialfile=initial, filetypes=[("连点器项目包", "*.ldq"), ("所有文件", "*.*")])
    if not path:
        return False
    try:
        result = package.export_package(macros, path, all_macros=all_macros)
    except Exception as exc:
        messagebox.showerror("导出失败", str(exc), parent=app.root)
        return False
    tail = ""
    if result["missing"]:
        tail = "\n\n注意：有 %d 张模板缺失，未写入项目包。" % len(result["missing"])
    if result.get("missing_scripts"):
        tail += "\n注意：有 %d 个子脚本缺失。" % len(result["missing_scripts"])
    messagebox.showinfo(
        "导出成功",
        "已导出到：\n%s\n\n宏/脚本：%d，模板：%d%s"
        % (path, len(doc["macros"]), len(result["templates"]), tail),
        parent=app.root)
    return True


class ImportPreviewDialog:
    """先校验并预览，确认后才把模板与宏写入本机。"""

    def __init__(self, app, path):
        self.app = app
        self.path = path
        self.plan = None

        self.top = tk.Toplevel(app.root)
        self.top.title("导入预览")
        self.top.configure(bg=theme.COLORS["bg"])
        self.top.transient(app.root)
        self.top.geometry("%dx%d" % (theme.px(680), theme.px(540)))
        self.top.minsize(theme.px(580), theme.px(420))

        header = tk.Frame(self.top, bg=theme.COLORS["bg"])
        header.pack(fill="x", padx=theme.px(18), pady=(theme.px(14), theme.px(4)))
        self.summary = tk.Label(header, text="正在校验项目包…", bg=theme.COLORS["bg"],
                                fg=theme.COLORS["text"], font=theme.font(11, True),
                                anchor="w", justify="left")
        self.summary.pack(side="left", fill="x", expand=True)

        opt = tk.Frame(self.top, bg=theme.COLORS["bg"])
        opt.pack(fill="x", padx=theme.px(18), pady=(0, theme.px(6)))
        tk.Label(opt, text="同名不同内容的模板：", bg=theme.COLORS["bg"],
                 fg=theme.COLORS["text_muted"], font=theme.font(9)).pack(side="left")
        self.policy_box = ttk.Combobox(
            opt, state="readonly", width=16, font=theme.font(9),
            values=["重命名导入", "跳过冲突条目"])
        self.policy_box.current(0)
        self.policy_box.pack(side="left", padx=(theme.px(4), 0))
        self.policy_box.bind("<<ComboboxSelected>>", lambda e: self._refresh())

        body = tk.Frame(self.top, bg=theme.COLORS["bg"])
        body.pack(fill="both", expand=True, padx=theme.px(18), pady=(0, theme.px(8)))
        self.text = tk.Text(body, wrap="word", bg=theme.COLORS["surface"],
                            fg=theme.COLORS["text"], relief="flat", bd=0,
                            font=theme.font(9), padx=theme.px(10), pady=theme.px(8))
        scroll = tk.Scrollbar(body, command=self.text.yview)
        self.text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)

        btns = tk.Frame(self.top, bg=theme.COLORS["bg"])
        btns.pack(fill="x", padx=theme.px(18), pady=(0, theme.px(14)))
        self._button(btns, "取消", self.top.destroy, primary=False).pack(side="right")
        self.ok_btn = self._button(btns, "确认导入", self._confirm, primary=True)
        self.ok_btn.pack(side="right", padx=(0, theme.px(8)))

        self._refresh()
        if not self.plan.fatal:
            center_over(self.top, app.root)
            self.top.grab_set()
            self.top.focus_force()
        else:
            self.top.after(10, self.top.destroy)
            messagebox.showerror("无法导入", "\n".join(self.plan.errors),
                                 parent=app.root)

    def _button(self, parent, text, command, primary=True):
        bg = theme.COLORS["primary"] if primary else "#8FA79C"
        return tk.Button(parent, text=text, command=command, bg=bg, fg="#FFFFFF",
                         activebackground=bg, activeforeground="#FFFFFF",
                         relief="flat", bd=0, font=theme.font(10, True),
                         padx=theme.px(14), pady=theme.px(5), cursor="hand2")

    def _policy(self):
        return "skip" if self.policy_box.current() == 1 else "rename"

    def _refresh(self):
        self.plan = package.inspect_import(self.path, conflict_policy=self._policy())
        if self.plan.fatal:
            self.summary.config(text="项目包校验失败")
            self._set_text("\n".join(self.plan.errors))
            self.ok_btn.configure(state="disabled", bg="#C7D2CC")
            return
        counts = self.plan.template_counts()
        script_count = sum(1 for m in self.plan.macros if m.get("kind") == "script")
        self.summary.config(
            text="可导入 %d 条（脚本 %d / 录制 %d），跳过或无效 %d 条"
                 % (len(self.plan.macros), script_count,
                    len(self.plan.macros) - script_count,
                    sum(1 for i in self.plan.items if not i["valid"])))
        lines = []
        source = "旧版 JSON（不含模板）" if self.plan.legacy else (
            "项目包 v%d · 导出自连点器 %s" % (
                self.plan.format_version, self.plan.app_version or "未知版本"))
        lines.append("来源：%s" % source)
        lines.append("模板：新增 %d，复用 %d，冲突重命名 %d，冲突跳过 %d，缺失 %d"
                     % (counts["new"], counts["reuse"], counts["conflict_rename"],
                        counts["skipped"], counts["missing"]))
        if self.plan.scripts:
            lines.append("脚本与依赖：%d 个条目，%d 条调用依赖"
                         % (len(self.plan.scripts), len(self.plan.dependencies)))
        if self.plan.dependencies:
            for dep in self.plan.dependencies[:12]:
                lines.append("  %s → %s" % (
                    dep.get("from_name", dep.get("from", "")),
                    dep.get("to_name", dep.get("to", ""))))
        if self.plan.missing_scripts:
            lines.append("缺失子脚本 %d 个：" % len(self.plan.missing_scripts))
            for item in self.plan.missing_scripts[:12]:
                lines.append("  - %s（引用自 %s）" % (
                    item.get("id", ""), item.get("referenced_by", "")))
        if self.plan.warnings:
            lines.append("")
            lines.append("提示：")
            lines.extend("  - " + w for w in self.plan.warnings[:12])
        lines.append("")
        lines.append("【宏与脚本】")
        if not self.plan.items:
            lines.append("  （无）")
        for item in self.plan.items:
            kind = "脚本" if item["kind"] == "script" else "录制"
            mark = "✓" if item["valid"] else "✗"
            lines.append("  %s %s（%s，%d 条命令）" % (
                mark, item["name"], kind, item["command_count"]))
            for err in item["errors"]:
                lines.append("     错误：" + err)
            for warn in item["warnings"][:6]:
                lines.append("     提示：" + warn)
            if len(item["warnings"]) > 6:
                lines.append("     提示：另有 %d 条…" % (len(item["warnings"]) - 6))
        lines.append("")
        lines.append("【模板】")
        if not self.plan.templates:
            lines.append("  （无）")
        for tpl in self.plan.templates:
            label = STATUS_LABELS.get(tpl["status"], tpl["status"])
            target = ""
            if tpl.get("target_ref") and tpl["target_ref"] != tpl["ref"]:
                target = " → " + tpl["target_ref"]
            lines.append("  [%s] %s%s" % (label, tpl["ref"], target))
            if tpl["status"] == "missing":
                lines.append("     导入后需在脚本中重新选择这张模板")
        self._set_text("\n".join(lines))
        enabled = bool(self.plan.macros)
        self.ok_btn.configure(state="normal" if enabled else "disabled",
                              bg=theme.COLORS["primary"] if enabled else "#C7D2CC")

    def _set_text(self, content):
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", content)
        self.text.configure(state="disabled")

    def _confirm(self):
        policy = self._policy()
        plan = package.inspect_import(self.path, conflict_policy=policy)
        if plan.fatal or not plan.macros:
            messagebox.showwarning("导入", "没有可导入的宏或脚本。", parent=self.top)
            return
        try:
            result = package.apply_import(self.app.store, plan)
        except Exception as exc:
            messagebox.showerror("导入失败", str(exc), parent=self.top)
            return
        imported = result["imported"]
        lines = ["已导入 %d 条宏/脚本。" % len(imported)]
        if result["templates_added"]:
            lines.append("新增模板 %d 张。" % len(result["templates_added"]))
        reused = len(set(result["templates_reused"]))
        if reused:
            lines.append("复用已有模板 %d 张。" % reused)
        missing = plan.template_counts()["missing"]
        if missing:
            lines.append("仍有 %d 张模板缺失，请到脚本中重新选择。" % missing)
        messagebox.showinfo("导入成功", "\n".join(lines), parent=self.top)
        try:
            self.top.grab_release()
        except tk.TclError:
            pass
        self.top.destroy()
        callback = getattr(self.app, "after_import", None)
        if callback:
            callback(imported)