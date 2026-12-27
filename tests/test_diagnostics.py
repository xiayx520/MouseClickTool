"""运行事件模型、日志会话存储、筛选所需字段与文本/JSONL 导出测试。"""

import json
import time

from app.diagnostics import RunEvent, RunLogStore


def _event(kind, **kwargs):
    base = dict(run_id="run1", seq=1, ts=1700000000.123, macro_id="m1",
                macro_name="脚本A", mode="run", cycle=1, path=[0],
                command_type="click", summary="在 (1, 2) 左键单击")
    base.update(kwargs)
    return RunEvent(kind=kind, **base)


def test_run_event_roundtrip_and_time_text():
    ev = _event("command_start", detail={"step": 1})
    data = ev.to_dict()
    expected_date = time.strftime("%Y-%m-%d", time.localtime(1700000000.123))
    assert data["time"].startswith(expected_date)
    assert data["kind"] == "command_start" and data["detail"] == {"step": 1}
    restored = RunEvent.from_dict({**data, "unknown": "ignored"})
    assert restored.run_id == "run1" and restored.path == [0]
    assert restored.summary == ev.summary


def test_log_store_sessions_ingest_and_cap():
    store = RunLogStore(max_sessions=2, max_events=10)
    assert store.latest() is None and store.get("none") is None
    start = _event("run_start", seq=0, detail={"app_version": "1.1.0",
                                               "binding": "记事本"})
    store.ingest(start)
    session = store.latest()
    assert session["status"] == "running"
    assert session["macro_name"] == "脚本A"
    assert session["header"]["app_version"] == "1.1.0"
    for i in range(20):
        store.ingest(_event("command_start", seq=i + 1, summary="命令%d" % i,
                            detail={"step": i + 1}))
    assert len(session["events"]) == 10
    assert session["events"][0]["kind"] == "run_start"
    assert session["events"][-1]["summary"] == "命令19"
    store.ingest(_event("run_end", seq=21, status="failed",
                        detail={"exit_reason": "命令失败"}))
    assert session["status"] == "failed"
    assert session["exit_reason"] == "命令失败"
    assert session["ended_at"] == 1700000000.123

    # 未先收到 run_start 的事件也会自建会话；超出上限淘汰最旧会话
    store.ingest(_event("command_start", run_id="run2", macro_name="脚本B"))
    store.ingest(_event("command_start", run_id="run3", macro_name="脚本C"))
    assert [s["run_id"] for s in store.sessions] == ["run3", "run2"]
    assert store.get("run1") is None
    assert store.get("run2")["macro_name"] == "脚本B"
    store.clear()
    assert store.sessions == []


def test_log_store_event_dict_input_and_defaults():
    store = RunLogStore()
    store.ingest({"kind": "run_start", "run_id": "", "seq": 0, "ts": 100,
                  "summary": "开始"})
    session = store.latest()
    assert session["run_id"] == "run-unknown"
    assert session["macro_name"] == "未命名"
    assert session["mode"] == "run"
    assert session["ended_at"] is None


def test_format_event_variants():
    fmt = RunLogStore.format_event
    start_line = fmt({"kind": "run_start", "time": "T", "level": "info",
                      "mode": "dry_run", "macro_name": "脚本A"})
    assert "开始干跑：脚本A" in start_line
    end_line = fmt({"kind": "run_end", "time": "T", "level": "error",
                    "status": "failed", "detail": {"exit_reason": "失败原因"}})
    assert "结束：failed（失败原因）" in end_line
    start_cmd = fmt({"kind": "command_start", "time": "T", "level": "info",
                     "cycle": 2, "summary": "点击", "detail": {"step": 3}})
    assert "第2轮·第3步" in start_cmd and "点击" in start_cmd
    retry = fmt({"kind": "retry", "time": "T", "level": "warning",
                 "summary": "重试", "attempt": 2, "elapsed_ms": 15,
                 "detail": {"error": "模板不存在"}})
    assert "尝试 2" in retry and "(15ms)" in retry and "模板不存在" in retry
    plain = fmt({"kind": "command_end", "time": "T", "level": "info",
                 "summary": "完成"})
    assert plain.endswith("完成")


def test_export_text_and_jsonl(tmp_path):
    store = RunLogStore()
    store.ingest(_event("run_start", seq=0, detail={
        "app_version": "1.1.0", "binding": "记事本",
        "options": {"failure_policy": "retry", "retry_count": 2,
                    "retry_delay": 0.5},
    }))
    store.ingest(_event("command_start", seq=1, summary="输入文本（脱敏，共 5 个字符）",
                        detail={"step": 1}))
    store.ingest(_event("run_end", seq=2, status="finished", detail={"exit_reason": ""}))
    session = store.latest()

    text_path = tmp_path / "logs" / "run.txt"
    store.export_text(session, text_path)
    text = text_path.read_text(encoding="utf-8")
    assert "连点器运行日志" in text
    assert "脚本：脚本A" in text
    assert "应用版本：1.1.0" in text
    assert "窗口绑定：记事本" in text
    assert "失败策略：retry；重试次数：2；重试间隔：0.5s" in text
    assert "输入文本（脱敏" in text
    assert "结束：finished" in text

    jsonl_path = tmp_path / "logs" / "run.jsonl"
    store.export_jsonl(session, jsonl_path)
    lines = jsonl_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 4  # 头 + run_start + command_start + run_end
    header = json.loads(lines[0])
    assert header["type"] == "session" and header["run_id"] == "run1"
    assert header["macro_name"] == "脚本A" and header["header"]["binding"] == "记事本"
    assert json.loads(lines[1])["kind"] == "run_start"
    assert json.loads(lines[2])["summary"].startswith("输入文本")
    assert json.loads(lines[3])["status"] == "finished"


def test_export_jsonl_without_end(tmp_path):
    store = RunLogStore()
    store.ingest(_event("run_start", seq=0))
    session = store.latest()
    path = tmp_path / "ongoing.jsonl"
    store.export_jsonl(session, path)
    header = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    assert header["ended_at"] is None and header["status"] == "running"