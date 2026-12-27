"""运行日志：结构化事件、会话存储与可导出文本 / JSONL。"""

import copy
import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

MAX_SESSIONS = 20
MAX_EVENTS_PER_SESSION = 5000


def _time_text(ts):
    try:
        base = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(ts)))
        return "%s.%03d" % (base, int((float(ts) % 1) * 1000))
    except (TypeError, ValueError, OSError):
        return str(ts)


@dataclass
class RunEvent:
    kind: str
    run_id: str = ""
    seq: int = 0
    ts: float = field(default_factory=time.time)
    level: str = "info"
    macro_id: str = ""
    macro_name: str = ""
    mode: str = "run"
    cycle: int = 0
    path: list = field(default_factory=list)
    command_type: str = ""
    summary: str = ""
    status: str = ""
    elapsed_ms: int = 0
    attempt: int = 1
    detail: dict = field(default_factory=dict)

    def to_dict(self):
        data = asdict(self)
        data["time"] = _time_text(self.ts)
        return data

    @staticmethod
    def from_dict(data):
        known = {f for f in RunEvent.__dataclass_fields__}
        return RunEvent(**{k: v for k, v in dict(data).items() if k in known})


class RunLogStore:
    """保存最近若干次运行会话，供日志窗口查看与导出。"""

    def __init__(self, max_sessions=MAX_SESSIONS, max_events=MAX_EVENTS_PER_SESSION):
        self.max_sessions = max(1, int(max_sessions))
        self.max_events = max(10, int(max_events))
        self.sessions = []          # 最新会话在前

    def clear(self):
        self.sessions = []

    def latest(self):
        return self.sessions[0] if self.sessions else None

    def get(self, run_id):
        for session in self.sessions:
            if session["run_id"] == run_id:
                return session
        return None

    def _new_session(self, ev):
        session = {
            "run_id": ev.run_id or "run-unknown",
            "macro_id": ev.macro_id,
            "macro_name": ev.macro_name or "未命名",
            "mode": ev.mode or "run",
            "started_at": ev.ts,
            "ended_at": None,
            "status": "running",
            "exit_reason": "",
            "header": copy.deepcopy(ev.detail or {}),
            "events": [],
        }
        self.sessions.insert(0, session)
        while len(self.sessions) > self.max_sessions:
            self.sessions.pop()
        return session

    def ingest(self, event):
        """接收 RunEvent 或其字典形式；返回对应会话事件列表。"""
        ev = event if isinstance(event, RunEvent) else RunEvent.from_dict(event)
        if ev.kind == "run_start":
            session = self._new_session(ev)
        else:
            session = self.get(ev.run_id)
            if session is None:
                session = self._new_session(ev)
        session["events"].append(ev.to_dict())
        if len(session["events"]) > self.max_events:
            # 保留 run_start 和结尾事件，丢弃最早的中段事件
            while len(session["events"]) > self.max_events:
                drop_index = 1 if len(session["events"]) > 1 else 0
                session["events"].pop(drop_index)
        if ev.kind == "run_end":
            session["ended_at"] = ev.ts
            session["status"] = ev.status or "finished"
            session["exit_reason"] = str((ev.detail or {}).get("exit_reason", ""))
        return session["events"]

    def export_jsonl(self, session, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            header = {
                "type": "session",
                "run_id": session.get("run_id"),
                "macro_id": session.get("macro_id"),
                "macro_name": session.get("macro_name"),
                "mode": session.get("mode"),
                "started_at": _time_text(session.get("started_at")),
                "ended_at": _time_text(session["ended_at"]) if session.get("ended_at") else None,
                "status": session.get("status"),
                "exit_reason": session.get("exit_reason", ""),
                "header": session.get("header", {}),
            }
            f.write(json.dumps(header, ensure_ascii=False) + "\n")
            for ev in session.get("events", []):
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        return path

    def export_text(self, session, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(self.format_session_text(session))
        return path

    @staticmethod
    def format_event(ev):
        level = str(ev.get("level", "info")).upper()
        pieces = ["[%s]" % ev.get("time", _time_text(ev.get("ts", 0))),
                  "%-7s" % level]
        mode = ev.get("mode") or "run"
        mode_label = {"dry_run": "干跑", "run": "运行"}.get(mode, mode)
        cycle = ev.get("cycle") or 0
        if ev.get("kind") == "run_start":
            return " ".join(pieces + ["开始%s：%s" % (mode_label, ev.get("macro_name", ""))])
        if ev.get("kind") == "run_end":
            status = ev.get("status") or "finished"
            reason = (ev.get("detail") or {}).get("exit_reason", "")
            tail = "（%s）" % reason if reason else ""
            return " ".join(pieces + ["结束：%s%s" % (status, tail)])
        prefix = []
        if cycle:
            prefix.append("第%d轮" % cycle)
        if ev.get("kind") == "command_start":
            prefix.append("第%s步" % ev.get("detail", {}).get("step", "?"))
        if prefix:
            pieces.append("·".join(prefix))
        summary = ev.get("summary", "")
        pieces.append(summary)
        if ev.get("attempt", 1) > 1:
            pieces.append("(尝试 %d)" % ev.get("attempt"))
        if ev.get("elapsed_ms"):
            pieces.append("(%dms)" % ev.get("elapsed_ms"))
        if ev.get("level") in ("warning", "error") and ev.get("detail"):
            detail = ev["detail"].get("error") or ev["detail"].get("message")
            if detail:
                pieces.append("— %s" % detail)
        return " ".join(p for p in pieces if p)

    @classmethod
    def format_session_text(cls, session):
        lines = []
        header = session.get("header") or {}
        lines.append("连点器运行日志")
        lines.append("脚本：%s" % session.get("macro_name", ""))
        lines.append("运行编号：%s" % session.get("run_id", ""))
        mode = session.get("mode", "run")
        lines.append("运行模式：%s" % {"run": "正式运行", "dry_run": "干跑（只读）"}.get(mode, mode))
        lines.append("开始时间：%s" % _time_text(session.get("started_at", 0)))
        if session.get("ended_at"):
            lines.append("结束时间：%s" % _time_text(session.get("ended_at")))
        lines.append("结束状态：%s%s" % (
            session.get("status", ""),
            "（%s）" % session.get("exit_reason") if session.get("exit_reason") else ""))
        if header.get("app_version"):
            lines.append("应用版本：%s" % header.get("app_version"))
        if header.get("binding"):
            lines.append("窗口绑定：%s" % header.get("binding"))
        if header.get("options"):
            opts = header["options"]
            lines.append("失败策略：%s；重试次数：%s；重试间隔：%ss" % (
                opts.get("failure_policy", "stop"), opts.get("retry_count", 0),
                opts.get("retry_delay", 0)))
        lines.append("-" * 72)
        for ev in session.get("events", []):
            lines.append(cls.format_event(ev))
        return "\n".join(lines) + "\n"