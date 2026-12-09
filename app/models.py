"""宏数据模型与本地存储。"""

import time
import uuid
from dataclasses import asdict, dataclass, field

from . import config


@dataclass
class Macro:
    """一条鼠标宏。

    events 中每个元素为:
        {"type": "move",  "t": ms, "x": int, "y": int}
        {"type": "click", "t": ms, "x": int, "y": int,
         "button": "left|right|middle", "pressed": bool}
        {"type": "scroll","t": ms, "x": int, "y": int, "dx": int, "dy": int}
    t 为相对录制起点的毫秒偏移。
    """

    id: str
    name: str
    created: str
    duration: int
    events: list = field(default_factory=list)

    def to_dict(self):
        return asdict(self)

    @staticmethod
    def from_dict(data):
        return Macro(
            id=data.get("id", uuid.uuid4().hex),
            name=data.get("name", "未命名"),
            created=data.get("created", ""),
            duration=int(data.get("duration", 0)),
            events=list(data.get("events", [])),
        )

    @property
    def event_count(self):
        return len(self.events)

    @property
    def click_count(self):
        return sum(1 for e in self.events if e.get("type") == "click" and e.get("pressed"))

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
    def add(self, name, events, duration):
        macro = Macro(
            id=uuid.uuid4().hex[:12],
            name=name,
            created=time.strftime("%Y-%m-%d %H:%M:%S"),
            duration=duration,
            events=events,
        )
        self.macros.insert(0, macro)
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
