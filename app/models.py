"""宏数据模型与本地存储。"""

import time
import uuid
from dataclasses import asdict, dataclass, field

from . import storage


@dataclass
class Macro:
    """一条鼠标宏或自动化脚本。

    kind == "record" 时使用 events（录制产物）；
    kind == "script" 时使用 commands（积木命令树），见 commands.py。
    """

    id: str
    name: str
    created: str
    duration: int
    events: list = field(default_factory=list)
    commands: list = field(default_factory=list)
    kind: str = "record"
    group: str = ""
    description: str = ""
    params: list = field(default_factory=list)
    window_title: str = ""
    window_x: int = 0
    window_y: int = 0
    # 从项目包导入后为 False，首次运行以当前窗口位置重新锚定坐标基准
    window_anchor_valid: bool = True

    def to_dict(self):
        return asdict(self)

    @staticmethod
    def from_dict(data):
        kind = data.get("kind", "record")
        commands = list(data.get("commands", []) or [])
        if commands:
            kind = "script"
        return Macro(
            id=str(data.get("id") or uuid.uuid4().hex[:12]),
            name=str(data.get("name", "未命名")),
            created=str(data.get("created", "")),
            duration=int(data.get("duration", 0) or 0),
            events=list(data.get("events", []) or []),
            commands=commands,
            kind=kind if kind in ("record", "script") else "record",
            group=str(data.get("group", "") or ""),
            description=str(data.get("description", "") or ""),
            params=list(data.get("params", []) or []),
            window_title=str(data.get("window_title", "") or ""),
            window_x=int(data.get("window_x", 0) or 0),
            window_y=int(data.get("window_y", 0) or 0),
            window_anchor_valid=bool(data.get("window_anchor_valid", True)),
        )

    @property
    def is_script(self):
        return self.kind == "script"

    @property
    def event_count(self):
        if self.is_script:
            from .commands import count_commands
            return count_commands(self.commands)
        return len(self.events)

    @property
    def click_count(self):
        if self.is_script:
            return sum(1 for _p, c, _d in _walk_commands(self.commands)
                       if c.get("type") in ("click", "image"))
        return sum(1 for e in self.events
                   if e.get("type") == "click" and e.get("pressed"))

    def kind_label(self):
        return "脚本" if self.is_script else "录制"

    def duration_text(self):
        sec = self.duration / 1000.0
        if sec < 60:
            return "%.1f 秒" % sec
        return "%d 分 %.0f 秒" % (int(sec // 60), sec % 60)

    def created_text(self):
        try:
            return time.strftime("%Y-%m-%d %H:%M",
                                 time.strptime(self.created, "%Y-%m-%d %H:%M:%S"))
        except Exception:
            return self.created or "-"


def _walk_commands(commands):
    from .commands import flat_walk
    return flat_walk(commands)


class MacroStore:
    """宏的增删改查与持久化。"""

    def __init__(self, auto_load=True):
        self.macros = []
        self.migration_warnings = []
        if auto_load:
            self.load()

    # ------------------------------------------------------------ 持久化
    def load(self):
        doc, warnings = storage.load_macros_file()
        self.macros = [Macro.from_dict(m) for m in doc.get("macros", [])]
        self.migration_warnings = list(warnings or [])

    def save(self, force_backup=False, reason="save"):
        storage.save_macros_document(
            {"macros": [m.to_dict() for m in self.macros]},
            force_backup=force_backup, reason=reason)

    # ------------------------------------------------------------ 操作
    def add(self, name, events, duration, window_title="", window_x=0, window_y=0):
        macro = Macro(
            id=uuid.uuid4().hex[:12],
            name=name,
            created=time.strftime("%Y-%m-%d %H:%M:%S"),
            duration=duration,
            events=events,
            window_title=window_title,
            window_x=int(window_x),
            window_y=int(window_y),
            window_anchor_valid=True,
        )
        self.macros.insert(0, macro)
        self.save()
        return macro

    def add_script(self, name, commands=None, window_title="", window_x=0,
                   window_y=0, window_anchor_valid=True, group="",
                   description="", params=None):
        """新建一条脚本宏（积木命令）。"""
        macro = Macro(
            id=uuid.uuid4().hex[:12],
            name=name,
            created=time.strftime("%Y-%m-%d %H:%M:%S"),
            duration=0,
            events=[],
            commands=commands or [],
            kind="script",
            group=str(group or ""),
            description=str(description or ""),
            params=list(params or []),
            window_title=window_title,
            window_x=int(window_x),
            window_y=int(window_y),
            window_anchor_valid=bool(window_anchor_valid),
        )
        self.macros.insert(0, macro)
        self.save()
        return macro

    def add_imported(self, macros, force_backup=True, remap_ids=True):
        """批量加入已校验的导入宏。

        remap_ids=True 时为每条重新分配本地 id（兼容旧调用）；
        项目包 v3 已在导入计划中完成整包 ID 重映射，传 False 保留计划中的 id。
        """
        existing_names = {m.name for m in self.macros}
        existing_ids = {m.id for m in self.macros}
        added = []
        for macro in macros:
            data = macro.to_dict() if hasattr(macro, "to_dict") else dict(macro)
            if remap_ids or not data.get("id") or data.get("id") in existing_ids:
                data["id"] = uuid.uuid4().hex[:12]
            existing_ids.add(data["id"])
            data["name"] = _unique_name(existing_names, data.get("name") or "导入脚本")
            existing_names.add(data["name"])
            added.append(Macro.from_dict(data))
        if not added:
            return []
        self.macros[0:0] = added
        try:
            self.save(force_backup=force_backup, reason="import")
        except Exception:
            self.macros = [m for m in self.macros if m not in added]
            raise
        return added

    def update_script(self, macro_id, commands):
        macro = self.get(macro_id)
        if macro:
            macro.commands = commands
            macro.kind = "script"
            self.save()
        return macro

    def get(self, macro_id):
        for m in self.macros:
            if m.id == macro_id:
                return m
        return None

    def remove(self, macro_id):
        self.macros = [m for m in self.macros if m.id != macro_id]
        self.save()

    def rename(self, macro_id, name):
        macro = self.get(macro_id)
        if macro:
            macro.name = name
            self.save()
        return macro

    def update_meta(self, macro_id, name=None, group=None, description=None,
                    params=None):
        """更新名称、分组、描述与参数声明并保存。"""
        macro = self.get(macro_id)
        if not macro:
            return None
        if name is not None:
            macro.name = name
        if group is not None:
            macro.group = group
        if description is not None:
            macro.description = description
        if params is not None:
            macro.params = list(params)
        self.save()
        return macro

    def scripts(self):
        return [m for m in self.macros if m.is_script]

    def groups(self):
        return sorted({m.group for m in self.macros if m.group})

    def rename_group(self, old, new):
        changed = 0
        for macro in self.macros:
            if macro.group == old:
                macro.group = new
                changed += 1
        if changed:
            self.save()
        return changed

    def clear_group(self, name):
        return self.rename_group(name, "")

    def import_file(self, path):
        """兼容旧调用：按导入计划导入旧 JSON / 新项目包，返回导入的 Macro 列表。"""
        from . import package
        try:
            plan = package.inspect_import(path)
            if plan.fatal:
                return []
            result = package.apply_import(self, plan)
            return result["imported"]
        except Exception:
            return []

    def export_file(self, macro, path):
        """兼容旧调用：导出单个项目包（推荐统一走 package.export_package）。"""
        from . import package
        return package.export_package([macro], path, all_macros=self.macros)


def _unique_name(existing, name):
    name = str(name or "导入脚本").strip() or "导入脚本"
    if name not in existing:
        return name
    index = 2
    while "%s (%d)" % (name, index) in existing:
        index += 1
    return "%s (%d)" % (name, index)