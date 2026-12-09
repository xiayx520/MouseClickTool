"""宏数据模型与本地存储。"""

import time
import uuid
from dataclasses import asdict, dataclass, field

from . import config


@dataclass
class Macro:
    """一条鼠标宏或自动化脚本。

    kind == "record" 时使用 events（录制产物）:
        {"type": "move",  "t": ms, "x": int, "y": int}
        {"type": "click", "t": ms, "x": int, "y": int,
         "button": "left|right|middle", "pressed": bool}
        {"type": "scroll","t": ms, "x": int, "y": int, "dx": int, "dy": int}
        {"type": "key",   "t": ms, "pressed": bool, "key_type": ..., ...}
    t 为相对录制起点的毫秒偏移。

    kind == "script" 时使用 commands（积木命令树），见 commands.py。
    """

    id: str
    name: str
    created: str
    duration: int
    events: list = field(default_factory=list)
    commands: list = field(default_factory=list)
    kind: str = "record"
    window_title: str = ""
    window_x: int = 0
    window_y: int = 0

    def to_dict(self):
        return asdict(self)

    @staticmethod
    def from_dict(data):
        kind = data.get("kind", "record")
        commands = list(data.get("commands", []))
        if commands:
            kind = "script"
        return Macro(
            id=data.get("id", uuid.uuid4().hex),
            name=data.get("name", "未命名"),
            created=data.get("created", ""),
            duration=int(data.get("duration", 0)),
            events=list(data.get("events", [])),
            commands=commands,
            kind=kind,
            window_title=str(data.get("window_title", "")),
            window_x=int(data.get("window_x", 0)),
            window_y=int(data.get("window_y", 0)),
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
        return sum(1 for e in self.events if e.get("type") == "click" and e.get("pressed"))

    def kind_label(self):
        return "脚本" if self.is_script else "录制"

    def duration_text(self):
        sec = self.duration / 1000.0
        if sec < 60:
            return "%.1f 秒" % sec
        return "%d 分 %.0f 秒" % (int(sec // 60), sec % 60)

    def created_text(self):
        try:
            return time.strftime("%Y-%m-%d %H:%M", time.strptime(self.created, "%Y-%m-%d %H:%M:%S"))
        except Exception:
            return self.created or "-"


def _walk_commands(commands):
    from .commands import flat_walk
    return flat_walk(commands)


class MacroStore:
    """宏的增删改查与持久化。"""

    def __init__(self):
        self.macros = []
        self.load()

    # ------------------------------------------------------------ 持久化
    def load(self):
        data = config.load_json(config.MACROS_FILE, {"macros": []})
        self.macros = [Macro.from_dict(m) for m in data.get("macros", [])]

    def save(self):
        config.save_json(config.MACROS_FILE, {"macros": [m.to_dict() for m in self.macros]})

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
        )
        self.macros.insert(0, macro)
        self.save()
        return macro

    def add_script(self, name, commands=None, window_title="", window_x=0, window_y=0):
        """新建一条脚本宏（积木命令）。"""
        macro = Macro(
            id=uuid.uuid4().hex[:12],
            name=name,
            created=time.strftime("%Y-%m-%d %H:%M:%S"),
            duration=0,
            events=[],
            commands=commands or [],
            kind="script",
            window_title=window_title,
            window_x=int(window_x),
            window_y=int(window_y),
        )
        self.macros.insert(0, macro)
        self.save()
        return macro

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

    def import_file(self, path):
        """从 JSON 文件导入宏，返回导入的 Macro 列表。"""
        data = config.load_json(path, None)
        if not data:
            return []
        raw = data.get("macros") if isinstance(data, dict) else data
        if not isinstance(raw, list):
            return []
        imported = []
        for item in raw:
            macro = Macro.from_dict(item)
            macro.id = uuid.uuid4().hex[:12]
            self.macros.insert(0, macro)
            imported.append(macro)
        if imported:
            self.save()
        return imported

    def export_file(self, macro, path):
        config.save_json(path, {"macros": [macro.to_dict()]})
