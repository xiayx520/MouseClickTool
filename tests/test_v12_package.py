"""v1.2.0 项目包 v3：子脚本闭包导出、依赖校验、循环检测与 ID 重映射。"""

import json
import zipfile

import pytest

from app import models, package, storage
from app.version import APP_VERSION, PACKAGE_FORMAT_VERSION


def _script(mid, name, commands, **extra):
    data = {"id": mid, "name": name, "kind": "script", "created": "",
            "duration": 0, "events": [], "commands": commands,
            "group": "", "description": "", "params": [],
            "window_title": "", "window_x": 0, "window_y": 0,
            "window_anchor_valid": True}
    data.update(extra)
    return data


def _call(target, result_var=""):
    return {"type": "call", "script_id": target, "args": {}, "result_var": result_var}


def _write_raw_package(path, macros, manifest_extra=None):
    manifest = {
        "format": "liandianqi-project",
        "format_version": PACKAGE_FORMAT_VERSION,
        "app_version": APP_VERSION,
        "created_at": "2026-01-01 00:00:00",
        "entry": {},
        "macros": [{"id": m.get("id"), "name": m.get("name"), "kind": "script"}
                   for m in macros],
        "scripts": [], "dependencies": [], "missing_scripts": [],
        "templates": [], "missing_templates": [],
    }
    if manifest_extra:
        manifest.update(manifest_extra)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False))
        zf.writestr("data.json", json.dumps(
            {"schema_version": 3, "macros": macros}, ensure_ascii=False))
    return path


def test_export_v3_collects_transitive_closure_and_missing_scripts(tmp_path):
    leaf = _script("leaf", "底层", [{"type": "set", "name": "x", "expression": "1"}],
                   group="工具", params=[{"name": "n", "type": "int", "default": 1}])
    mid = _script("mid", "中间", [_call("leaf", "r"), {"type": "text", "text": "${r}"}])
    root = _script("root", "根", [_call("mid"), _call("ghost")])
    unused = _script("unused", "无关", [{"type": "text", "text": "x"}])
    out = tmp_path / "closure.ldq"
    result = package.export_package([root], out, all_macros=[root, mid, leaf, unused])
    assert [m["id"] for m in result["manifest"]["macros"]] == ["root", "mid", "leaf"]
    assert result["missing_scripts"] == [{
        "id": "ghost", "name": "", "referenced_by": "根", "referenced_by_id": "root"}]
    manifest = result["manifest"]
    assert manifest["format_version"] == 3
    assert manifest["app_version"] == APP_VERSION
    assert manifest["entry"] == {"macro_count": 3, "script_count": 3,
                                 "dependency_count": 3}
    assert manifest["scripts"] == [
        {"id": "root", "name": "根", "kind": "script",
         "depends_on": ["mid", "ghost"]},
        {"id": "mid", "name": "中间", "kind": "script", "depends_on": ["leaf"]},
        {"id": "leaf", "name": "底层", "kind": "script", "depends_on": []},
    ]
    assert manifest["dependencies"] == [
        {"from": "root", "from_name": "根", "to": "mid"},
        {"from": "root", "from_name": "根", "to": "ghost"},
        {"from": "mid", "from_name": "中间", "to": "leaf"},
    ]
    assert manifest["missing_scripts"] == result["missing_scripts"]
    assert any("导出时缺少子脚本" in w for w in result["warnings"])
    with zipfile.ZipFile(out) as zf:
        data = json.loads(zf.read("data.json").decode("utf-8"))
    assert data["schema_version"] == 3
    by_id = {m["id"]: m for m in data["macros"]}
    assert by_id["leaf"]["group"] == "工具"
    assert by_id["leaf"]["params"][0]["name"] == "n"
    assert by_id["root"]["commands"][0]["script_id"] == "mid"

    # 未提供全部脚本时无法取得闭包，应报告缺失
    out2 = tmp_path / "single.ldq"
    result2 = package.export_package([root], out2)
    assert [m["id"] for m in result2["manifest"]["macros"]] == ["root"]
    assert result2["missing_scripts"][0]["id"] == "mid"

    # 选中脚本本身缺少 id 时自动补全并可被 all_macros 引用
    anon = _script("", "匿名", [{"type": "text", "text": "a"}])
    prepared = package.prepare_export([anon])
    assert prepared["document"]["macros"][0]["id"]
    assert prepared["missing_scripts"] == []


def test_roundtrip_import_remaps_ids_and_repeat_import_keeps_graph(tmp_path):
    child = _script("old_child", "子脚本", [
        {"type": "set", "name": "x", "expression": "1"}], group="组")
    root = _script("old_root", "根脚本", [
        _call("old_child", "r"), {"type": "text", "text": "${r}"}])
    pkg = tmp_path / "round.ldq"
    package.export_package([root], pkg, all_macros=[root, child])

    plan = package.inspect_import(pkg)
    assert not plan.fatal and not plan.errors
    assert len(plan.macros) == 2
    assert len(plan.scripts) == 2 and len(plan.dependencies) == 1
    assert plan.missing_scripts == []
    new_ids = {m["id"] for m in plan.macros}
    assert new_ids.isdisjoint({"old_root", "old_child"})
    new_root = next(m for m in plan.macros if m["name"] == "根脚本")
    new_child = next(m for m in plan.macros if m["name"] == "子脚本")
    assert new_root["commands"][0]["script_id"] == new_child["id"]
    assert plan.scripts[0]["original_id"] == "old_root"
    assert plan.dependencies == [{
        "from": new_root["id"], "from_name": "根脚本",
        "to": new_child["id"], "to_name": "子脚本",
    }]
    assert all(item["valid"] for item in plan.items)
    assert all(item["window_anchor_valid"] is False for item in plan.macros)

    store = models.MacroStore(auto_load=False)
    first = package.apply_import(store, plan)["imported"]
    assert {m.id for m in first} == new_ids
    imported_root = next(m for m in first if m.name == "根脚本")
    imported_child = next(m for m in first if m.name == "子脚本")
    assert imported_root.commands[0]["script_id"] == imported_child.id

    # 同一计划重复导入：整包重新映射 ID，并同步改写 call 引用
    second = package.apply_import(store, plan)["imported"]
    assert {m.id for m in second}.isdisjoint(new_ids)
    second_root = next(m for m in second if m.name.startswith("根脚本"))
    second_child = next(m for m in second if m.name.startswith("子脚本"))
    assert second_root.commands[0]["script_id"] == second_child.id
    assert second_root.commands[0]["script_id"] != imported_child.id
    assert store.get(imported_child.id) is not None
    assert store.get(second_child.id) is not None

    # 导出时对同一 all_macros 内重复 id 的去重：保留首个定义
    dup_a = _script("dup", "A", [{"type": "text", "text": "a"}])
    dup_b = _script("dup", "B", [{"type": "text", "text": "b"}])
    prepared = package.prepare_export([dup_a], all_macros=[dup_a, dup_b])
    assert len(prepared["document"]["macros"]) == 1
    assert prepared["document"]["macros"][0]["name"] == "A"


def test_import_missing_invalid_and_cascading_dependencies(tmp_path):
    bad = _script("bad", "坏脚本", [{"type": "move", "x": "${1 +}", "y": 0}])
    root_bad = _script("root_bad", "引坏", [_call("bad")])
    root_missing = _script("root_missing", "引缺", [_call("missing")])
    root_good = _script("good", "正常", [{"type": "text", "text": "ok"}])
    pkg = _write_raw_package(tmp_path / "dep.ldq", [
        bad, root_bad, root_missing, root_good])
    plan = package.inspect_import(pkg)
    assert not plan.fatal
    assert [m["id"] for m in plan.macros] == [plan.items[3]["id"]]
    assert plan.items[0]["valid"] is False and plan.items[0]["errors"]
    assert plan.items[1]["valid"] is False
    assert any("依赖的子脚本无效：坏脚本（bad）" in e for e in plan.items[1]["errors"])
    assert plan.items[2]["valid"] is False
    assert any("缺少依赖的子脚本：missing" in e for e in plan.items[2]["errors"])
    assert any(m["id"] == "missing" and m["referenced_by"] == "引缺"
               for m in plan.missing_scripts)
    assert plan.items[3]["valid"] is True
    assert plan.dependencies == []


def test_import_duplicate_ids_and_call_cycle_cascade(tmp_path):
    dup1 = _script("dup", "重复一", [{"type": "text", "text": "1"}])
    dup2 = _script("dup", "重复二", [{"type": "text", "text": "2"}])
    pkg = _write_raw_package(tmp_path / "dup.ldq", [dup1, dup2])
    plan = package.inspect_import(pkg)
    assert plan.macros == []
    assert all(not item["valid"] for item in plan.items)
    assert all(any("重复的脚本 id：dup" in e for e in item["errors"])
               for item in plan.items)

    a = _script("a", "甲", [_call("b")])
    b = _script("b", "乙", [_call("a")])
    c = _script("c", "丙", [_call("a")])
    d = _script("d", "丁", [_call("d")])  # 自调用
    ok = _script("ok", "独立", [{"type": "text", "text": "ok"}])
    pkg2 = _write_raw_package(tmp_path / "cycle.ldq", [a, b, c, d, ok])
    plan2 = package.inspect_import(pkg2)
    assert [m["name"] for m in plan2.macros] == ["独立"]
    by_name = {item["name"]: item for item in plan2.items}
    for name in ("甲", "乙", "丁"):
        assert by_name[name]["valid"] is False
        assert any("循环调用" in e for e in by_name[name]["errors"])
    assert by_name["丙"]["valid"] is False
    assert any("依赖的子脚本无效：甲（a）" in e for e in by_name["丙"]["errors"])
    assert plan2.dependencies == []


def test_import_legacy_v2_json_with_call_remaps_relationship(tmp_path):
    path = tmp_path / "old.json"
    path.write_text(json.dumps({"schema_version": 2, "macros": [
        _script("old1", "旧根", [_call("old2")]),
        _script("old2", "旧子", [{"type": "set", "name": "x", "expression": "1"}]),
    ]}, ensure_ascii=False), encoding="utf-8")
    plan = package.inspect_import(path)
    assert plan.legacy is True and plan.format_version == 1
    assert len(plan.macros) == 2 and not plan.errors
    root = next(m for m in plan.macros if m["name"] == "旧根")
    child = next(m for m in plan.macros if m["name"] == "旧子")
    assert root["commands"][0]["script_id"] == child["id"]
    assert root["params"] == [] and root["group"] == ""

    fatal_plan = package.inspect_import(tmp_path / "none.ldq")
    assert fatal_plan.fatal and fatal_plan.errors
    with pytest.raises(storage.DataFileError):
        package.apply_import(models.MacroStore(auto_load=False), fatal_plan)