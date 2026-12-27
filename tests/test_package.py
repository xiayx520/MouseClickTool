"""项目包（.ldq）导出、预览、冲突处理、旧 JSON 兼容与失败回滚测试。"""

import hashlib
import json
import zipfile

import pytest

from app import config, models, package, storage, template_store
from app.version import APP_VERSION, PACKAGE_FORMAT, PACKAGE_FORMAT_VERSION, SCHEMA_VERSION
from tests.helpers import write_png


def _image_cmd(ref, **extra):
    cmd = {"type": "image", "image": ref, "region": "", "threshold": 0.9,
           "action": "click", "button": "left", "offset_x": 0, "offset_y": 0,
           "timeout": 0.0}
    cmd.update(extra)
    return cmd


def _macro(name="脚本A", ref="templates/btn.png", mid="m1", kind="script"):
    if kind == "script":
        return {"id": mid, "name": name, "kind": "script", "created": "",
                "duration": 0, "events": [], "commands": [_image_cmd(ref)],
                "window_title": "记事本", "window_x": 10, "window_y": 20,
                "window_anchor_valid": True}
    return {"id": mid, "name": name, "kind": "record", "created": "",
            "duration": 0, "events": [{"type": "move", "t": 0, "x": 1, "y": 2}],
            "commands": [], "window_title": "", "window_x": 0, "window_y": 0}


def _manifest(templates=None, missing=None, fmt_version=PACKAGE_FORMAT_VERSION,
              macs=None):
    return {
        "format": PACKAGE_FORMAT, "format_version": fmt_version,
        "app_version": APP_VERSION, "created_at": "2026-01-01 00:00:00",
        "entry": {}, "macros": macs or [], "templates": templates or [],
        "missing_templates": missing or [],
    }


def _write_zip(path, files):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in files:
            if isinstance(data, bytes) or isinstance(data, str):
                zf.writestr(name, data)
            else:
                zf.writestr(name, json.dumps(data, ensure_ascii=False))
    return path


def _template_entry(ref, blob):
    return {"path": ref, "sha256": hashlib.sha256(blob).hexdigest(), "size": len(blob)}


def test_export_package_contents_and_no_absolute_paths(tmp_path):
    template_path = write_png(config.TEMPLATES_DIR / "btn.png")
    write_png(config.TEMPLATES_DIR / "orphan.png", color=(1, 200, 2))
    macro = _macro()
    out = tmp_path / "project.ldq"
    result = package.export_package([macro], out)

    assert out.is_file()
    assert result["templates"] == ["templates/btn.png"]
    assert result["missing"] == []
    assert result["path"] == str(out)
    with zipfile.ZipFile(out) as zf:
        names = sorted(zf.namelist())
        assert names == ["data.json", "manifest.json", "templates/btn.png"]
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        data = json.loads(zf.read("data.json").decode("utf-8"))
        manifest_text = zf.read("manifest.json").decode("utf-8")
        data_text = zf.read("data.json").decode("utf-8")
    assert manifest["format"] == PACKAGE_FORMAT
    assert manifest["format_version"] == PACKAGE_FORMAT_VERSION
    assert manifest["app_version"] == APP_VERSION
    assert manifest["entry"]["macro_count"] == 1
    assert manifest["entry"]["script_count"] == 1
    assert manifest["templates"] == [{
        "path": "templates/btn.png",
        "sha256": template_store.sha256_file(template_path),
        "size": template_path.stat().st_size,
    }]
    assert manifest["missing_templates"] == []
    assert data["schema_version"] == SCHEMA_VERSION
    assert data["macros"][0]["commands"][0]["image"] == "templates/btn.png"
    assert str(config.DATA_DIR) not in manifest_text
    assert str(config.DATA_DIR) not in data_text
    assert "C:\\" not in data_text and "C:/" not in data_text


def test_export_only_selected_macros_and_missing_templates(tmp_path):
    write_png(config.TEMPLATES_DIR / "a.png")
    write_png(config.TEMPLATES_DIR / "b.png", color=(2, 100, 3))
    macro_a = _macro("A", "templates/a.png", "a")
    macro_b = _macro("B", "templates/b.png", "b")
    out = tmp_path / "a.ldq"
    result = package.export_package([macro_a], out)
    assert result["templates"] == ["templates/a.png"]
    with zipfile.ZipFile(out) as zf:
        data = json.loads(zf.read("data.json").decode("utf-8"))
        assert [m["name"] for m in data["macros"]] == ["A"]
        assert "templates/b.png" not in zf.namelist()

    missing_macro = _macro("缺图", "templates/missing.png", "miss")
    out2 = tmp_path / "missing.ldq"
    result2 = package.export_package([missing_macro], out2)
    assert result2["templates"] == []
    assert result2["missing"] == ["templates/missing.png"]
    assert result2["warnings"]
    with zipfile.ZipFile(out2) as zf:
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
    assert manifest["missing_templates"] == ["templates/missing.png"]

    with pytest.raises(storage.DataFileError):
        package.export_package([], tmp_path / "empty.ldq")


def test_prepare_export_migrates_external_template(tmp_path):
    external = write_png(tmp_path / "ext" / "ext.png", color=(9, 9, 9))
    macro = _macro("外部", str(external), "ext")
    prepared = package.prepare_export([macro])
    assert prepared["templates"][0]["ref"] == "templates/ext.png"
    assert (config.TEMPLATES_DIR / "ext.png").is_file()
    assert prepared["document"]["macros"][0]["commands"][0]["image"] == "templates/ext.png"


def test_roundtrip_to_new_data_dir_and_anchor_reset(tmp_path):
    template_path = write_png(config.TEMPLATES_DIR / "btn.png")
    source_dir = config.DATA_DIR
    out = tmp_path / "roundtrip.ldq"
    package.export_package([_macro()], out)

    config.set_data_dir(tmp_path / "B")
    plan = package.inspect_import(out)
    assert not plan.fatal, plan.errors
    assert plan.legacy is False
    assert plan.app_version == APP_VERSION
    assert plan.format_version == PACKAGE_FORMAT_VERSION
    assert plan.valid_macros == 1
    assert plan.items[0]["valid"] is True
    assert plan.items[0]["command_count"] == 1
    assert plan.template_counts()["new"] == 1
    assert plan.macros[0]["window_anchor_valid"] is False
    assert plan.macros[0]["commands"][0]["image"] == "templates/btn.png"
    assert list(config.TEMPLATES_DIR.glob("*")) == []
    assert str(source_dir) not in json.dumps(plan.templates, ensure_ascii=False)
    assert (config.TEMPLATES_DIR / "btn.png").exists() is False

    store = models.MacroStore()
    result = package.apply_import(store, plan)
    assert len(result["imported"]) == 1
    assert result["templates_added"] == ["templates/btn.png"]
    assert result["templates_reused"] == []
    macro = result["imported"][0]
    assert macro.window_anchor_valid is False
    assert macro.commands[0]["image"] == "templates/btn.png"
    assert (config.TEMPLATES_DIR / "btn.png").read_bytes() == template_path.read_bytes()
    assert (config.TEMPLATES_DIR / "btn.png").resolve() != template_path.resolve()
    reloaded = models.MacroStore()
    assert len(reloaded.macros) == 1
    assert reloaded.macros[0].window_anchor_valid is False
    assert reloaded.macros[0].window_title == "记事本"


def test_import_reuses_same_hash_template(tmp_path):
    write_png(config.TEMPLATES_DIR / "btn.png")
    out = tmp_path / "p.ldq"
    package.export_package([_macro()], out)
    config.set_data_dir(tmp_path / "B")
    existing = write_png(config.TEMPLATES_DIR / "btn.png")
    plan = package.inspect_import(out)
    assert plan.template_counts()["reuse"] == 1
    assert plan.template_blobs == {}
    store = models.MacroStore()
    result = package.apply_import(store, plan)
    assert result["templates_added"] == []
    assert result["templates_reused"] == ["templates/btn.png"]
    assert (config.TEMPLATES_DIR / "btn.png").read_bytes() == existing.read_bytes()


def test_import_conflict_rename_rewrites_reference(tmp_path):
    write_png(config.TEMPLATES_DIR / "btn.png")
    out = tmp_path / "p.ldq"
    package.export_package([_macro()], out)
    config.set_data_dir(tmp_path / "B")
    original = write_png(config.TEMPLATES_DIR / "btn.png", color=(1, 2, 3))
    original_bytes = original.read_bytes()

    plan = package.inspect_import(out, conflict_policy="rename")
    record = plan.templates[0]
    assert record["status"] == "conflict_rename"
    assert record["target_ref"] == "templates/btn_2.png"
    assert plan.macros[0]["commands"][0]["image"] == "templates/btn_2.png"
    assert list(plan.template_blobs) == ["templates/btn_2.png"]

    store = models.MacroStore()
    result = package.apply_import(store, plan)
    assert result["templates_added"] == ["templates/btn_2.png"]
    assert original.read_bytes() == original_bytes
    assert (config.TEMPLATES_DIR / "btn_2.png").is_file()
    assert result["imported"][0].commands[0]["image"] == "templates/btn_2.png"


def test_import_conflict_skip_blocks_dependent_macro(tmp_path):
    write_png(config.TEMPLATES_DIR / "btn.png")
    out = tmp_path / "p.ldq"
    package.export_package([_macro()], out)
    config.set_data_dir(tmp_path / "B")
    original = write_png(config.TEMPLATES_DIR / "btn.png", color=(1, 2, 3))
    original_bytes = original.read_bytes()

    plan = package.inspect_import(out, conflict_policy="skip")
    assert plan.template_counts()["skipped"] == 1
    assert plan.templates[0]["target_ref"] is None
    assert plan.valid_macros == 0
    assert plan.items[0]["valid"] is False
    assert "跳过" in plan.errors[0]
    store = models.MacroStore()
    result = package.apply_import(store, plan)
    assert result["imported"] == []
    assert result["warnings"]
    assert original.read_bytes() == original_bytes
    assert not (config.TEMPLATES_DIR / "btn_2.png").exists()
    assert models.MacroStore().macros == []

    fallback = package.inspect_import(out, conflict_policy="unknown")
    assert fallback.conflict_policy == "rename"
    assert fallback.template_counts()["conflict_rename"] == 1


def test_reapply_same_plan_creates_unique_macro_names(tmp_path):
    write_png(config.TEMPLATES_DIR / "btn.png")
    out = tmp_path / "p.ldq"
    package.export_package([_macro()], out)
    store = models.MacroStore()
    plan = package.inspect_import(out)
    first = package.apply_import(store, plan)["imported"][0]
    second_result = package.apply_import(store, plan)
    second = second_result["imported"][0]
    assert first.id != second.id
    assert second.name == "脚本A (2)"
    assert second_result["templates_added"] == []
    assert second_result["templates_reused"] == ["templates/btn.png"]
    assert len(models.MacroStore().macros) == 2


def test_import_missing_template_warns_but_imports(tmp_path):
    out = tmp_path / "missing.ldq"
    package.export_package([_macro("缺图", "templates/none.png", "m1")], out)
    plan = package.inspect_import(out)
    assert not plan.fatal
    assert plan.template_counts()["missing"] == 1
    assert plan.items[0]["valid"] is True
    assert any("缺失" in w for w in plan.warnings)
    assert any("模板缺失" in w for w in plan.items[0]["warnings"])
    assert plan.macros[0]["commands"][0]["image"] == "templates/none.png"
    store = models.MacroStore()
    result = package.apply_import(store, plan)
    assert len(result["imported"]) == 1
    assert result["imported"][0].commands[0]["image"] == "templates/none.png"
    assert result["warnings"]


def test_legacy_json_import_migrates_external_template(tmp_path):
    ext = write_png(tmp_path / "legacy_src" / "legacy.png", color=(7, 88, 9))
    legacy_data = {"macros": [_macro("旧脚本", str(ext), "old")]}
    legacy_path = tmp_path / "old.json"
    legacy_path.write_text(json.dumps(legacy_data, ensure_ascii=False), encoding="utf-8")
    target = tmp_path / "legacy_target"
    plan = package.inspect_import(legacy_path, data_dir=target)
    assert not plan.fatal, plan.errors
    assert plan.legacy is True
    assert plan.template_counts()["new"] == 1
    assert plan.templates[0]["ref"] == "templates/legacy.png"
    assert plan.macros[0]["commands"][0]["image"] == "templates/legacy.png"
    assert plan.macros[0]["window_anchor_valid"] is False

    # 使用默认模板目录应用计划（当前 fixture 数据目录）
    store = models.MacroStore()
    result = package.apply_import(store, plan)
    assert result["imported"][0].commands[0]["image"] == "templates/legacy.png"
    assert (config.TEMPLATES_DIR / "legacy.png").read_bytes() == ext.read_bytes()


def test_legacy_json_list_and_existing_target_template(tmp_path):
    write_png(config.TEMPLATES_DIR / "shared.png")
    legacy = [
        {"id": "l1", "name": "旧", "kind": "script",
         "commands": [_image_cmd("templates/shared.png")]},
        {"id": "l2", "name": "录制", "kind": "record",
         "events": [{"type": "click", "t": 0, "x": 1, "y": 2,
                     "button": "left", "pressed": True}]},
    ]
    path = tmp_path / "list.json"
    path.write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")
    plan = package.inspect_import(path)
    assert not plan.fatal
    assert plan.valid_macros == 2
    assert plan.template_counts()["reuse"] == 1
    assert plan.macros[0]["commands"][0]["image"] == "templates/shared.png"
    store = models.MacroStore()
    result = package.apply_import(store, plan)
    assert len(result["imported"]) == 2
    assert result["templates_added"] == []


def test_legacy_json_errors(tmp_path):
    missing = package.inspect_import(tmp_path / "nope.json")
    assert missing.fatal and "文件不存在" in missing.errors[0]

    bad = tmp_path / "bad.json"
    bad.write_text("{bad", encoding="utf-8")
    plan = package.inspect_import(bad)
    assert plan.fatal and "解析失败" in plan.errors[0]

    future = tmp_path / "future.json"
    future.write_text('{"schema_version": 99, "macros": []}', encoding="utf-8")
    assert package.inspect_import(future).fatal

    no_list = tmp_path / "nolist.json"
    no_list.write_text('{"macros": {}}', encoding="utf-8")
    assert package.inspect_import(no_list).fatal

    wrong_ext = tmp_path / "a.txt"
    wrong_ext.write_text("x", encoding="utf-8")
    plan = package.inspect_import(wrong_ext)
    assert plan.fatal and "不是有效" in plan.errors[0]

    big = tmp_path / "empty.json"
    big.write_text(" ", encoding="utf-8")
    invalid_json = package.inspect_import(big)
    assert invalid_json.fatal and "解析失败" in invalid_json.errors[0]


def test_package_with_mixed_valid_and_invalid_macros(tmp_path):
    valid = {"id": "v", "name": "有效", "kind": "script",
             "commands": [{"type": "move", "x": 1, "y": 2}]}
    invalid = {"id": "i", "name": "坏脚本", "kind": "script",
               "commands": [{"type": "bogus"}]}
    path = _write_zip(tmp_path / "mixed.ldq", [
        ("manifest.json", _manifest()),
        ("data.json", {"schema_version": SCHEMA_VERSION, "macros": [valid, invalid]}),
    ])
    plan = package.inspect_import(path)
    assert not plan.fatal
    assert plan.valid_macros == 1
    assert len(plan.items) == 2
    assert plan.items[0]["valid"] is True and plan.items[1]["valid"] is False
    assert any("坏脚本" in err for err in plan.errors)
    store = models.MacroStore()
    imported = package.apply_import(store, plan)["imported"]
    assert [m.name for m in imported] == ["有效"]


@pytest.mark.parametrize("files,needle", [
    ([("data.json", {"macros": []})], "缺少 manifest.json"),
    ([("manifest.json", _manifest())], "缺少 manifest.json"),
    ([("manifest.json", {"format": "other", "format_version": 2}),
      ("data.json", {"macros": []})], "format 不匹配"),
    ([("manifest.json", _manifest(fmt_version=99)),
      ("data.json", {"macros": []})], "高于当前支持版本"),
    ([("manifest.json", _manifest(fmt_version="2")),
      ("data.json", {"macros": []})], "format_version 非法"),
    ([("manifest.json", _manifest()), ("data.json", {"schema_version": 99})],
     "数据版本"),
    ([("manifest.json", _manifest()), ("data.json", {"macros": {}})],
     "macros 必须是数组"),
    ([("manifest.json", _manifest()), ("data.json", {"macros": []}),
      ("extra.txt", "x")], "未预期的文件"),
])
def test_invalid_package_headers_and_entries(tmp_path, files, needle):
    path = _write_zip(tmp_path / "bad.ldq", files)
    plan = package.inspect_import(path)
    assert plan.fatal
    assert any(needle in err for err in plan.errors), plan.errors


def test_invalid_zip_paths_and_manifest_templates(tmp_path):
    def check(files, needle):
        path = _write_zip(tmp_path / ("c%d.ldq" % check.counter), files)
        check.counter += 1
        plan = package.inspect_import(path)
        assert plan.fatal, (needle, plan.errors)
        assert any(needle in err for err in plan.errors), plan.errors

    check.counter = 0
    blob = b"fakepngdata"
    digest = hashlib.sha256(blob).hexdigest()

    check([("manifest.json", _manifest()), ("data.json", {"macros": []}),
           ("../evil.txt", "x")], "目录穿越")
    check([("manifest.json", _manifest()), ("data.json", {"macros": []}),
           ("/evil.txt", "x")], "非法路径")
    check([("manifest.json", _manifest()), ("data.json", {"macros": []}),
           ("C:/evil.txt", "x")], "盘符路径")

    base = [("manifest.json", _manifest()), ("data.json", {"macros": []})]
    check(base + [("templates/extra.png", blob)], "未在清单登记")

    check([("manifest.json", _manifest(templates=[{"path": "C:/a.png",
                                                   "sha256": digest, "size": len(blob)}])),
           ("data.json", {"macros": []})], "路径非法")
    check([("manifest.json", _manifest(templates=[{"path": "templates/a.png",
                                                   "sha256": "xyz", "size": len(blob)}])),
           ("data.json", {"macros": []}),
           ("templates/a.png", blob)], "sha256 非法")
    check([("manifest.json", _manifest(templates=[{"path": "templates/a.png",
                                                   "sha256": digest, "size": 99}])),
           ("data.json", {"macros": []}),
           ("templates/a.png", blob)], "大小与清单不一致")
    check([("manifest.json", _manifest(templates=[{"path": "templates/a.png",
                                                   "sha256": digest, "size": len(blob)}])),
           ("data.json", {"macros": []})], "缺少清单中的模板")
    check([("manifest.json", _manifest(templates=[{"path": "templates/a.png",
                                                   "sha256": "0" * 64, "size": len(blob)}])),
           ("data.json", {"macros": []}),
           ("templates/a.png", blob)], "哈希不一致")
    check([("manifest.json", _manifest(templates="bad")),
           ("data.json", {"macros": []})], "templates 必须是数组")
    check([("manifest.json", _manifest(templates=[{
        "path": "templates/a.png", "sha256": digest, "size": len(blob)}])),
           ("data.json", {"macros": []}),
           ("templates/a.png", blob),
           ("templates/b.png", blob)], "未在清单登记")


def test_corrupt_nonzip_package(tmp_path):
    path = tmp_path / "broken.ldq"
    path.write_bytes(b"not a zip")
    plan = package.inspect_import(path)
    assert plan.fatal and "不是有效" in plan.errors[0]


def test_apply_import_rollback_when_macro_save_fails(tmp_path, monkeypatch):
    write_png(config.TEMPLATES_DIR / "btn.png")
    out = tmp_path / "p.ldq"
    package.export_package([_macro()], out)
    config.set_data_dir(tmp_path / "B")
    plan = package.inspect_import(out)
    store = models.MacroStore()
    original_save = store.save
    monkeypatch.setattr(store, "save", lambda *a, **k: (_ for _ in ()).throw(
        storage.DataFileError("写入失败")))
    with pytest.raises(storage.DataFileError, match="写入失败"):
        package.apply_import(store, plan)
    assert store.macros == []
    assert not (config.TEMPLATES_DIR / "btn.png").exists()
    assert not list(config.TEMPLATES_DIR.glob("*.import-tmp"))
    monkeypatch.setattr(store, "save", original_save)
    assert models.MacroStore().macros == []
    assert package.apply_import(store, plan)["imported"]


def test_apply_import_detects_template_changed_after_preview(tmp_path):
    write_png(config.TEMPLATES_DIR / "btn.png")
    out = tmp_path / "p.ldq"
    package.export_package([_macro()], out)
    config.set_data_dir(tmp_path / "B")
    plan = package.inspect_import(out)
    write_png(config.TEMPLATES_DIR / "btn.png", color=(200, 200, 1))
    store = models.MacroStore()
    with pytest.raises(storage.DataFileError, match="发生变化"):
        package.apply_import(store, plan)
    assert store.macros == []
    assert models.MacroStore().macros == []


def test_apply_fatal_plan_raises(tmp_path):
    plan = package.inspect_import(tmp_path / "missing.ldq")
    assert plan.fatal
    with pytest.raises(storage.DataFileError):
        package.apply_import(models.MacroStore(), plan)


def test_macro_store_legacy_wrappers_use_package(tmp_path):
    write_png(config.TEMPLATES_DIR / "btn.png")
    store = models.MacroStore()
    macro = models.Macro.from_dict(_macro())
    out = tmp_path / "wrapped.ldq"
    store.export_file(macro, out)
    assert zipfile.is_zipfile(out)
    imported = store.import_file(out)
    assert len(imported) == 1
    assert store.import_file(tmp_path / "missing.ldq") == []