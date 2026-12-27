"""v1.2.0 数据格式 v3：脚本分组/参数/描述、模板迁移、设置与兼容。"""

import json

import pytest

from app import config, models, storage
from app.version import APP_VERSION, SCHEMA_VERSION

from tests.helpers import write_png


def _params():
    return [
        {"name": "count", "type": "int", "default": 2, "required": True,
         "sensitive": False, "description": "次数"},
        {"name": "label", "type": "str", "default": "开始", "required": False,
         "sensitive": True},
        {"name": "ratio", "type": "float", "required": False},
        {"name": "flag", "type": "bool", "default": False, "required": False},
    ]


def test_version_constants_and_default_settings():
    assert APP_VERSION == "1.2.0"
    assert SCHEMA_VERSION == 3
    assert config.DEFAULT_SETTINGS["schema_version"] == SCHEMA_VERSION
    assert config.DEFAULT_SETTINGS["max_steps"] == 100000
    assert config.DEFAULT_SETTINGS["max_while_iterations"] == 10000
    assert config.DEFAULT_SETTINGS["max_call_depth"] == 8
    assert config.DEFAULT_SETTINGS["process_output_limit"] == 65536


def test_normalize_macro_v3_new_metadata_and_param_types():
    raw = {
        "id": "s1", "name": "脚本", "kind": "script", "group": "常用",
        "description": "说明文字", "params": [
            {"name": "n", "type": "int", "default": "3", "required": True},
            {"name": "s", "type": "str", "default": "a", "sensitive": True},
            {"name": "f", "type": "float", "default": 2},
            {"name": "b", "type": "bool", "default": "是"},
        ],
        "commands": [{"type": "while", "condition": "n > 0", "max_iterations": 5,
                      "children": [
                          {"type": "if_expr", "condition": "n == 1",
                           "then": [{"type": "break"}], "else": [
                               {"type": "set", "name": "n",
                                "expression": "n - 1"}]}]}],
    }
    result = storage.normalize_macro_dict(raw)
    assert result["group"] == "常用" and result["description"] == "说明文字"
    params = {p["name"]: p for p in result["params"]}
    assert params["n"]["default"] == 3 and params["n"]["required"] is True
    assert params["s"]["default"] == "a" and params["s"]["sensitive"] is True
    assert params["f"]["default"] == 2.0
    assert params["b"]["default"] is True
    assert all("description" in p for p in result["params"])
    assert result["commands"][0]["children"][0]["type"] == "if_expr"

    defaults = storage.normalize_macro_dict({"id": "x", "name": "旧", "commands": []})
    assert defaults["group"] == "" and defaults["description"] == ""
    assert defaults["params"] == [] and defaults["kind"] == "record"


def test_normalize_macro_v3_validation_errors():
    base = {"id": "s1", "name": "脚本", "kind": "script", "commands": []}
    cases = [
        ({"params": {"a": 1}}, "params 必须是数组"),
        ({"params": [1]}, "必须是对象"),
        ({"params": [{"name": "1bad"}]}, r"params\[0\]\.name"),
        ({"params": [{"name": "__x"}]}, r"params\[0\]\.name"),
        ({"params": [{"name": "if"}]}, r"params\[0\]\.name"),
        ({"params": [{"name": "x", "type": "weird"}]}, "type 只能是"),
        ({"params": [{"name": "x", "required": "yes"}]}, "required 必须是布尔值"),
        ({"params": [{"name": "x", "sensitive": 1}]}, "sensitive 必须是布尔值"),
        ({"params": [{"name": "x", "description": 5}]}, "description 必须是字符串"),
        ({"params": [{"name": "x", "type": "int", "default": "abc"}]}, "default"),
        ({"params": [{"name": "x", "type": "int", "default": True}]}, "default"),
        ({"params": [{"name": "x"}, {"name": "x"}]}, "name 重复"),
        ({"group": 5}, "group 必须是字符串"),
        ({"group": "a\nb"}, "group 不能包含换行"),
        ({"description": ["x"]}, "description 必须是字符串"),
    ]
    for patch, message in cases:
        raw = dict(base)
        raw.update(patch)
        with pytest.raises(storage.ValidationError, match=message):
            storage.normalize_macro_dict(raw)


def test_normalize_macro_v3_command_validation_and_template_migration(tmp_path):
    write_png(config.TEMPLATES_DIR / "a.png")
    raw = {"id": "s2", "name": "模板", "kind": "script", "commands": [
        {"type": "while", "condition": "True", "max_iterations": 3, "children": [
            {"type": "if_expr", "condition": "True", "then": [
                {"type": "image", "image": str(config.TEMPLATES_DIR / "a.png"),
                 "region": "", "threshold": 0.9, "action": "click",
                 "button": "left", "offset_x": 0, "offset_y": 0, "timeout": 0.0},
            ], "else": []}]},
    ]}
    out = storage.normalize_macro_dict(raw)
    nested = out["commands"][0]["children"][0]["then"][0]
    assert nested["image"] == "templates/a.png"

    with pytest.raises(storage.ValidationError, match="插值语法"):
        storage.normalize_macro_dict({"id": "s3", "name": "坏", "kind": "script",
                                      "commands": [{"type": "move", "x": "${1 +}", "y": 0}]})
    with pytest.raises(storage.ValidationError, match="只能在循环内"):
        storage.normalize_macro_dict({"id": "s4", "name": "坏", "kind": "script",
                                      "commands": [{"type": "break"}]})
    ok = storage.normalize_macro_dict({"id": "s5", "name": "好", "kind": "script",
                                       "commands": [{"type": "move", "x": "${1 + 2}", "y": 0}]})
    assert ok["commands"][0]["x"] == "${1 + 2}"


def test_migrate_v1_v2_documents_to_v3():
    v1 = {"schema_version": 1, "macros": [
        {"id": "m1", "name": "录制", "events": [{"type": "click", "t": 0, "x": 1, "y": 2}]},
        {"id": "m2", "name": "脚本", "commands": [
            {"type": "loop", "times": 2, "children": [
                {"type": "if", "condition": "true", "image": "", "then": [
                    {"type": "move", "x": 1, "y": 1}], "else": []}]}]},
    ]}
    doc = storage.migrate_macros_document(v1)
    assert doc["schema_version"] == SCHEMA_VERSION
    assert doc["macros"][0]["group"] == "" and doc["macros"][0]["params"] == []
    assert doc["macros"][1]["kind"] == "script"
    assert doc["macros"][1]["commands"][0]["children"][0]["type"] == "if"
    assert "group" in doc["macros"][1]

    v2 = {"schema_version": 2, "macros": [
        {"id": "m3", "name": "旧脚本", "kind": "script", "commands": [
            {"type": "set", "name": "x", "expression": "1"},
            {"type": "if_expr", "condition": "x", "then": [
                {"type": "clipboard_set", "text": "a"}], "else": []},
        ]},
    ]}
    doc2 = storage.migrate_macros_document(v2)
    assert doc2["schema_version"] == 3
    assert doc2["macros"][0]["group"] == ""
    assert doc2["macros"][0]["commands"][0]["type"] == "set"
    with pytest.raises(storage.DataFileError, match="高于当前支持版本"):
        storage.migrate_macros_document({"schema_version": 4, "macros": []})


def test_load_macros_file_migrates_v2_with_backup_and_preserves_data():
    path = config.MACROS_FILE
    original = {"schema_version": 2, "macros": [
        {"id": "m1", "name": "脚本A", "kind": "script", "group": "组",
         "commands": [{"type": "set", "name": "x", "expression": "1"}]},
    ]}
    path.write_text(json.dumps(original, ensure_ascii=False), encoding="utf-8")
    doc, warnings = storage.load_macros_file(path)
    assert warnings == []
    assert doc["schema_version"] == SCHEMA_VERSION
    assert doc["macros"][0]["id"] == "m1"
    assert doc["macros"][0]["group"] == "组"
    assert doc["macros"][0]["description"] == ""
    assert doc["macros"][0]["params"] == []
    disk = json.loads(path.read_text(encoding="utf-8"))
    assert disk["schema_version"] == SCHEMA_VERSION
    backups = storage.list_backups(path)
    assert backups and "migrate" in backups[0].name
    raw_backup = json.loads(backups[0].read_text(encoding="utf-8"))
    assert raw_backup["schema_version"] == 2

    # 已是 v3 时不重复备份
    before = len(storage.list_backups(path))
    doc2, _ = storage.load_macros_file(path)
    assert doc2 == doc and len(storage.list_backups(path)) == before


def test_settings_v2_upgrade_and_v3_validation():
    path = config.SETTINGS_FILE
    old = {"schema_version": 2, "hotkey": "F8", "stop_hotkey": "F9",
           "failure_policy": "stop"}
    path.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
    settings = storage.load_settings(path)
    assert settings["schema_version"] == SCHEMA_VERSION
    assert settings["hotkey"] == "F8"
    assert settings["max_steps"] == 100000
    assert settings["max_while_iterations"] == 10000
    assert settings["max_call_depth"] == 8
    assert settings["process_output_limit"] == 65536
    disk = json.loads(path.read_text(encoding="utf-8"))
    assert disk["schema_version"] == SCHEMA_VERSION
    assert storage.list_backups(path)

    settings["max_steps"] = 500
    settings["max_call_depth"] = 2
    storage.save_settings(settings, path)
    reloaded = storage.load_settings(path)
    assert reloaded["max_steps"] == 500 and reloaded["max_call_depth"] == 2

    bad_values = [
        ("max_steps", 99), ("max_steps", True), ("max_steps", "100"),
        ("max_while_iterations", 0), ("max_call_depth", 0),
        ("max_call_depth", 101), ("process_output_limit", 1000),
        ("process_output_limit", 1.5),
    ]
    for key, value in bad_values:
        data = dict(settings)
        data[key] = value
        with pytest.raises(storage.ValidationError, match=key):
            storage.save_settings(data, path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["schema_version"] = 9
    path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(storage.DataFileError, match="高于当前支持版本"):
        storage.load_settings(path)


def test_macro_store_groups_meta_import_and_export(tmp_path):
    store = models.MacroStore(auto_load=False)
    a = store.add_script("A", group="常用", description="描述A", params=_params()[:2])
    b = store.add_script("B", group="工具")
    rec = store.add("录制", [{"type": "click", "t": 0, "x": 1, "y": 2}], 100)
    assert store.scripts() == [b, a]
    assert store.groups() == ["工具", "常用"]
    updated = store.update_meta(a.id, name="A2", group="工具", description="新",
                                params=_params())
    assert updated.name == "A2" and updated.group == "工具"
    assert updated.description == "新" and len(updated.params) == 4
    assert store.rename_group("工具", "日常") == 2
    assert store.groups() == ["日常"]
    assert store.clear_group("日常") == 2
    assert store.groups() == []
    assert store.update_meta("missing", name="x") is None
    assert b.to_dict()["group"] == ""

    # remap_ids=False 保留计划 id；冲突时强制重新生成
    data = {"id": "fixed1", "name": "导入", "commands": []}
    added = store.add_imported([data], force_backup=False, remap_ids=False)
    assert added[0].id == "fixed1" and added[0].name == "导入"
    added2 = store.add_imported([dict(data)], force_backup=False, remap_ids=False)
    assert added2[0].id != "fixed1"
    added3 = store.add_imported([dict(data)], force_backup=False)
    assert added3[0].id != "fixed1"
    assert store.get("fixed1") is not None

    # export_file 透传 all_macros 收集子脚本依赖
    child = store.add_script("子", commands=[{"type": "set", "name": "x", "expression": "1"}])
    root = store.add_script("根", commands=[{"type": "call", "script_id": child.id, "args": {}}])
    out = tmp_path / "pkg.ldq"
    store.export_file(root, out)
    import zipfile
    with zipfile.ZipFile(out) as zf:
        doc = json.loads(zf.read("data.json").decode("utf-8"))
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
    assert {m["id"] for m in doc["macros"]} == {root.id, child.id}
    assert manifest["format_version"] == 3
    assert manifest["entry"]["dependency_count"] == 1