"""本地存储：严格读取、原子写入、备份轮转、迁移、校验与恢复。"""

import json
import os
import time

import pytest

from app import config, models, storage
from app.version import SCHEMA_VERSION
from tests.helpers import write_png


def test_config_env_override_and_derived_paths(tmp_path, monkeypatch):
    custom = tmp_path / "custom-env"
    monkeypatch.setenv(config.DATA_DIR_ENV, str(custom))
    assert config.set_data_dir(None) == custom.resolve()
    assert config.MACROS_FILE == custom.resolve() / "macros.json"
    assert config.SETTINGS_FILE == custom.resolve() / "settings.json"
    assert config.TEMPLATES_DIR == custom.resolve() / "templates"
    assert config.BACKUPS_DIR == custom.resolve() / "backups"
    assert config.DEBUG_STATE_FILE == custom.resolve() / "debug_state.json"
    assert config.LOGS_DIR == custom.resolve() / "logs"
    other = tmp_path / "other"
    config.set_data_dir(other)
    assert config.DATA_DIR == other.resolve()


def test_load_json_strict_errors(tmp_path):
    path = tmp_path / "a.json"
    assert storage.load_json_strict(path, default={"x": 1}) == {"x": 1}
    default = {"x": 1}
    loaded = storage.load_json_strict(path, default=default)
    loaded["x"] = 2
    assert default["x"] == 1
    with pytest.raises(storage.DataFileError):
        storage.load_json_strict(path)

    path.write_text("{bad json", encoding="utf-8")
    with pytest.raises(storage.DataFileError) as info:
        storage.load_json_strict(path)
    assert "第 1 行" in str(info.value)

    path.write_text('{"a": 1}', encoding="utf-8")
    with pytest.raises(storage.DataFileError) as info:
        storage.load_json_strict(path, expect_type=list)
    assert "顶层类型" in str(info.value)
    # 非法 UTF-8 字节
    bad_bytes = tmp_path / "bad.json"
    bad_bytes.write_bytes(b"\xff\xfe")
    with pytest.raises(storage.DataFileError):
        storage.load_json_strict(bad_bytes)


def test_atomic_write_and_backup_rotation(tmp_path):
    path = tmp_path / "data.json"
    storage.atomic_write_json(path, {"v": 1})
    assert json.loads(path.read_text(encoding="utf-8")) == {"v": 1}
    assert not path.with_name(path.name + ".tmp").exists()
    assert storage.list_backups(path) == []

    for i in range(2, 8):
        storage.atomic_write_json(path, {"v": i}, backup=True, reason="save",
                                  force_backup=True, keep=3, now=1000 + i * 10)
    backups = storage.list_backups(path)
    assert len(backups) == 3
    assert backups[0].name > backups[-1].name
    # 最新备份内容是倒数第二次写入
    assert json.loads(backups[0].read_text(encoding="utf-8")) == {"v": 6}

    # 普通保存按时间间隔去重：短时间内不再新增备份
    before = len(storage.list_backups(path))
    storage.atomic_write_json(path, {"v": 8}, backup=True, reason="save",
                              force_backup=False, min_backup_interval=600.0)
    storage.atomic_write_json(path, {"v": 9}, backup=True, reason="save",
                              force_backup=False, min_backup_interval=600.0)
    assert len(storage.list_backups(path)) == before

    with pytest.raises(storage.ValidationError):
        storage.atomic_write_json(tmp_path / "bad.json", {"x": object()})


def test_backup_file_missing_and_same_timestamp(tmp_path):
    path = tmp_path / "missing.json"
    assert storage.backup_file(path) is None
    path.write_text('{"a": 1}', encoding="utf-8")
    first = storage.backup_file(path, reason="自定义/原因", force=True, now=1234.5)
    second = storage.backup_file(path, reason="自定义/原因", force=True, now=1234.5)
    assert first is not None and second is not None
    assert first != second
    assert "save" in first.name or "_" in first.name
    assert storage.backup_file(path, reason="x", force=True, keep=1, now=2000) is not None
    assert len(storage.list_backups(path)) == 1


def test_quarantine_and_restore_backup(tmp_path):
    path = tmp_path / "macros.json"
    path.write_text("{broken", encoding="utf-8")
    q1 = storage.quarantine_file(path, now=1234.5)
    q2 = storage.quarantine_file(path, now=1234.5)
    assert q1.exists() and q2.exists() and q1 != q2
    assert ".corrupt-" in q1.name and path.exists()
    assert storage.quarantine_file(tmp_path / "none.json") is None

    backup = tmp_path / "backup.json"
    backup.write_text('{"macros": []}', encoding="utf-8")
    target = tmp_path / "target.json"
    target.write_text('{"macros": [{"id": "old"}]}', encoding="utf-8")
    storage.restore_backup(backup, target)
    assert json.loads(target.read_text(encoding="utf-8")) == {"macros": []}
    assert len(storage.list_backups(target)) == 1
    backup.write_text("{bad", encoding="utf-8")
    with pytest.raises(storage.DataFileError):
        storage.restore_backup(backup, target)


def test_normalize_macro_dict_validation_paths():
    with pytest.raises(storage.ValidationError) as exc:
        storage.normalize_macro_dict("not-dict", "macros[0]")
    assert "macros[0] 必须是对象" in str(exc.value)

    with pytest.raises(storage.ValidationError, match=r"macros\[0\]\.duration"):
        storage.normalize_macro_dict({"duration": -1}, "macros[0]")
    with pytest.raises(storage.ValidationError, match=r"macros\[0\]\.events\[0\]\.type"):
        storage.normalize_macro_dict({"events": [{"type": "bad"}]}, "macros[0]")
    with pytest.raises(storage.ValidationError, match=r"macros\[0\]\.events\[0\]\.t"):
        storage.normalize_macro_dict({"events": [{"type": "move", "t": "x"}]}, "macros[0]")
    with pytest.raises(storage.ValidationError, match=r"macros\[0\]\.commands"):
        storage.normalize_macro_dict({"commands": "bad"}, "macros[0]")
    with pytest.raises(storage.ValidationError, match=r"macros\[0\]\.commands\[0\]"):
        storage.normalize_macro_dict({"commands": [{"type": "unknown"}]}, "macros[0]")
    with pytest.raises(storage.ValidationError, match="kind"):
        storage.normalize_macro_dict({"kind": "weird"}, "macros[0]")
    with pytest.raises(storage.ValidationError, match="window_anchor_valid"):
        storage.normalize_macro_dict({"window_anchor_valid": "yes"}, "macros[0]")
    with pytest.raises(storage.ValidationError, match="name"):
        storage.normalize_macro_dict({"name": 1}, "macros[0]")
    with pytest.raises(storage.ValidationError, match="schema_version"):
        storage.migrate_macros_document({"schema_version": "2", "macros": []})
    with pytest.raises(storage.ValidationError, match="schema_version"):
        storage.migrate_macros_document({"schema_version": 0, "macros": []})
    with pytest.raises(storage.DataFileError, match="高于当前支持版本"):
        storage.migrate_macros_document({"schema_version": 99, "macros": []})
    with pytest.raises(storage.ValidationError, match="macros 必须是数组"):
        storage.migrate_macros_document({"schema_version": 2, "macros": {}})


def test_normalize_macro_infers_kind_and_preserves_data():
    raw = {
        "id": "abc", "name": "脚本", "created": "2026-01-01 00:00:00",
        "duration": 10, "events": [], "kind": "record",
        "commands": [{"type": "move", "x": 1, "y": 2}],
        "window_title": "记事本", "window_x": 5, "window_y": 6,
        "window_anchor_valid": False,
    }
    normalized = storage.normalize_macro_dict(raw)
    assert normalized["kind"] == "script"
    raw["commands"][0]["x"] = 999
    assert normalized["commands"][0]["x"] == 1  # 返回副本，不共享引用
    empty_script = storage.normalize_macro_dict({"kind": "script", "commands": []})
    assert empty_script["kind"] == "script" and empty_script["commands"] == []
    assert storage.normalize_macro_dict({})["id"]
    with pytest.raises(storage.ValidationError):
        storage.migrate_macros_document([{"name": "bad", "events": [{"type": "x"}]}])


def test_normalize_migrates_templates(tmp_path):
    # 1) 模板目录内文件的绝对路径改为相对引用
    inside = write_png(config.TEMPLATES_DIR / "inside.png")
    cmd_inside = {"type": "image", "image": str(inside), "threshold": 0.9,
                  "region": "", "action": "click", "button": "left",
                  "offset_x": 0, "offset_y": 0, "timeout": 0}
    normalized = storage.normalize_macro_dict(
        {"id": "a", "kind": "script", "commands": [cmd_inside]})
    assert normalized["commands"][0]["image"] == "templates/inside.png"

    # 2) 外部文件复制进模板目录并改写引用
    outside = write_png(tmp_path / "out.png", color=(1, 2, 3))
    cmd_out = {"type": "if", "image": str(outside), "threshold": 0.9,
               "region": "", "then": [], "else": []}
    warnings = []
    normalized = storage.normalize_macro_dict(
        {"id": "b", "kind": "script", "commands": [cmd_out]}, warnings=warnings)
    assert normalized["commands"][0]["image"] == "templates/out.png"
    assert (config.TEMPLATES_DIR / "out.png").is_file()
    assert warnings == []

    # 3) 找不到的模板保留占位引用并告警
    missing = str(tmp_path / "gone" / "missing.png")
    cmd_missing = {"type": "image", "image": missing, "threshold": 0.9,
                   "region": "", "action": "click", "button": "left",
                   "offset_x": 0, "offset_y": 0, "timeout": 0}
    warnings = []
    normalized = storage.normalize_macro_dict(
        {"id": "c", "kind": "script", "commands": [cmd_missing]}, warnings=warnings)
    assert normalized["commands"][0]["image"] == "templates/missing.png"
    assert any("模板缺失" in w for w in warnings)


def test_load_macros_file_migrates_v1_with_backup():
    inside = write_png(config.TEMPLATES_DIR / "btn.png")
    legacy = {
        "macros": [{
            "id": "m1", "name": "旧脚本", "kind": "script",
            "commands": [{"type": "image", "image": str(inside), "threshold": 0.9,
                          "region": "", "action": "click", "button": "left",
                          "offset_x": 0, "offset_y": 0, "timeout": 0}],
        }],
    }
    config.MACROS_FILE.write_text(json.dumps(legacy, ensure_ascii=False),
                                  encoding="utf-8")
    doc, warnings = storage.load_macros_file()
    assert doc["schema_version"] == SCHEMA_VERSION
    assert doc["macros"][0]["commands"][0]["image"] == "templates/btn.png"
    assert warnings == []
    on_disk = json.loads(config.MACROS_FILE.read_text(encoding="utf-8"))
    assert on_disk["schema_version"] == SCHEMA_VERSION
    backups = storage.list_backups(config.MACROS_FILE)
    assert len(backups) == 1 and "migrate" in backups[0].name

    # 已迁移的文件再次读取不会重复备份
    storage.load_macros_file()
    assert len(storage.list_backups(config.MACROS_FILE)) == 1

    assert storage.load_macros_file(auto_migrate=False)[0]["schema_version"] == SCHEMA_VERSION


def test_load_macros_file_missing_and_corrupt():
    doc, warnings = storage.load_macros_file()
    assert doc == {"schema_version": SCHEMA_VERSION, "macros": []}
    assert warnings == []
    config.MACROS_FILE.write_text("{bad", encoding="utf-8")
    with pytest.raises(storage.DataFileError):
        storage.load_macros_file()
    assert config.MACROS_FILE.read_text(encoding="utf-8") == "{bad"
    reset = storage.reset_macros_file()
    assert reset["macros"] == []
    assert json.loads(config.MACROS_FILE.read_text(encoding="utf-8"))["macros"] == []


def test_save_macros_document_and_macro_store_roundtrip():
    store = models.MacroStore()
    assert store.macros == []
    rec = store.add("录制1", [{"type": "click", "t": 0, "x": 1, "y": 2,
                               "button": "left", "pressed": True}], 1234,
                    window_title="win", window_x=3, window_y=4)
    script = store.add_script("脚本1", [{"type": "move", "x": 1, "y": 2}],
                              window_title="win", window_x=5, window_y=6,
                              window_anchor_valid=False)
    assert rec.click_count == 1 and rec.is_script is False
    assert script.click_count == 0 and script.is_script is True
    assert script.event_count == 1
    assert rec.duration_text() == "1.2 秒"
    long = models.Macro(id="x", name="long", created="bad", duration=65000)
    assert "1 分" in long.duration_text() and long.created_text() == "bad"
    assert models.Macro.from_dict({"created": "2026-01-01 00:00:00"}).created_text()

    reloaded = models.MacroStore()
    assert len(reloaded.macros) == 2
    by_name = {m.name: m for m in reloaded.macros}
    assert by_name["脚本1"].window_anchor_valid is False
    assert by_name["录制1"].events[0]["x"] == 1

    reloaded.rename(script.id, "改名")
    assert reloaded.get(script.id).name == "改名"
    reloaded.update_script(rec.id, [{"type": "wait", "seconds": 1}])
    assert reloaded.get(rec.id).is_script is True
    reloaded.remove(script.id)
    assert reloaded.get(script.id) is None
    assert len(models.MacroStore().macros) == 1
    assert reloaded.rename("nope", "x") is None
    assert reloaded.update_script("nope", []) is None


def test_macro_store_add_imported_unique_names_and_rollback(monkeypatch):
    store = models.MacroStore()
    existing = store.add_script("同名", [])
    imported = store.add_imported([
        {"id": existing.id, "name": "同名", "kind": "script", "commands": []},
        {"name": "同名", "kind": "script", "commands": []},
    ])
    assert [m.name for m in imported] == ["同名 (2)", "同名 (3)"]
    assert imported[0].id != existing.id
    assert len(store.macros) == 3
    assert len(models.MacroStore().macros) == 3
    before = list(store.macros)
    original_save = store.save
    monkeypatch.setattr(store, "save", lambda *a, **k: (_ for _ in ()).throw(
        storage.DataFileError("disk full")))
    with pytest.raises(storage.DataFileError):
        store.add_imported([{"name": "新脚本", "kind": "script", "commands": []}])
    assert store.macros == before
    assert store.add_imported([]) == []
    monkeypatch.setattr(store, "save", original_save)


def test_settings_load_save_migrate_and_validate():
    defaults = storage.load_settings()
    assert defaults["schema_version"] == SCHEMA_VERSION
    assert defaults["failure_policy"] == "stop"
    defaults["hotkey"] = "F10"
    assert config.DEFAULT_SETTINGS["hotkey"] == "F8"

    saved = storage.save_settings({"hotkey": "F11", "click_button": "right"})
    assert saved["schema_version"] == SCHEMA_VERSION
    assert storage.load_settings()["hotkey"] == "F11"
    assert storage.load_settings()["failure_policy"] == "stop"
    assert len(storage.list_backups(config.SETTINGS_FILE)) == 0

    with pytest.raises(storage.ValidationError, match="click_button"):
        storage.save_settings({"click_button": "weird"})
    with pytest.raises(storage.ValidationError, match="retry_count"):
        storage.save_settings({"retry_count": 99})
    with pytest.raises(storage.ValidationError, match="failure_policy"):
        storage.save_settings({"failure_policy": "x"})
    with pytest.raises(storage.ValidationError, match="playback_speed"):
        storage.save_settings({"playback_speed": 5})

    # v1 设置迁移并保留备份
    config.SETTINGS_FILE.write_text(json.dumps({"hotkey": "F6"}), encoding="utf-8")
    loaded = storage.load_settings()
    assert loaded["hotkey"] == "F6" and loaded["schema_version"] == SCHEMA_VERSION
    assert len(storage.list_backups(config.SETTINGS_FILE)) == 1
    on_disk = json.loads(config.SETTINGS_FILE.read_text(encoding="utf-8"))
    assert on_disk["schema_version"] == SCHEMA_VERSION

    config.SETTINGS_FILE.write_text('{"schema_version": 99}', encoding="utf-8")
    with pytest.raises(storage.DataFileError, match="高于当前支持版本"):
        storage.load_settings()
    config.SETTINGS_FILE.write_text('{"schema_version": "2"}', encoding="utf-8")
    with pytest.raises(storage.ValidationError):
        storage.load_settings()
    config.SETTINGS_FILE.write_text("{bad", encoding="utf-8")
    with pytest.raises(storage.DataFileError):
        storage.load_settings()
    reset = storage.reset_settings_file()
    assert reset["hotkey"] == "F8"
    assert storage.load_settings()["hotkey"] == "F8"


def test_debug_state_breakpoints_and_corrupt_recovery():
    state, warning = storage.load_debug_state()
    assert state == {"schema_version": 1, "breakpoints": {}} and warning is None
    storage.set_breakpoints(state, "m1", {(1, "children", 0), (0,), (1,)})
    storage.save_debug_state(state)
    loaded, warning = storage.load_debug_state()
    assert warning is None
    assert storage.get_breakpoints(loaded, "m1") == {(0,), (1,), (1, "children", 0)}
    assert storage.get_breakpoints(loaded, "missing") == set()
    # 非法断点条目被忽略
    loaded["breakpoints"]["m2"] = [["ok"], "bad", 3, "ok2"]
    assert storage.get_breakpoints(loaded, "m2") == {("ok",)}
    assert storage.get_breakpoints({"breakpoints": {"x": "not-list"}}, "x") == set()

    config.DEBUG_STATE_FILE.write_text("{bad", encoding="utf-8")
    recovered, warning = storage.load_debug_state()
    assert recovered == {"schema_version": 1, "breakpoints": {}}
    assert warning and "损坏" in warning
    quarantines = list(config.DATA_DIR.glob("debug_state.json.corrupt-*"))
    assert quarantines

    config.DEBUG_STATE_FILE.write_text('{"breakpoints": []}', encoding="utf-8")
    _recovered, warning = storage.load_debug_state()
    assert warning and "损坏" in warning