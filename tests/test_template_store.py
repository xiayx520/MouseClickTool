"""模板仓库：便携引用规范化、路径穿越防护、外部迁入与哈希去重。"""

import pytest

from app import config, template_store
from app.template_store import TemplateError
from tests.helpers import write_png


def test_normalize_ref_accepts_portable_names():
    assert template_store.normalize_ref("templates/btn.png") == "templates/btn.png"
    assert template_store.normalize_ref("btn.png") == "templates/btn.png"
    assert template_store.normalize_ref(r"templates\btn.PNG") == "templates/btn.PNG"
    assert template_store.is_safe_ref("templates/a.jpg") is True


@pytest.mark.parametrize("bad", [
    "", "   ", "C:/tmp/a.png", "C:\\tmp\\a.png", "/etc/a.png",
    "templates/../secret.png", "../a.png", "templates/sub/a.png",
    "templates/a.exe", "templates/", "a.txt",
])
def test_normalize_ref_rejects_unsafe_paths(bad):
    with pytest.raises(TemplateError):
        template_store.normalize_ref(bad)


def test_safe_basename_sanitizes_reserved_characters():
    assert template_store.safe_basename('a<b>:c?.png') == "a_b__c_.png"
    with pytest.raises(TemplateError):
        template_store.safe_basename(" ... ")


def test_resolve_and_path_to_ref(tmp_path):
    base = tmp_path / "templates"
    base.mkdir()
    target = write_png(base / "btn.png")
    resolved = template_store.resolve_template_ref("templates/btn.png", base)
    assert resolved == target.resolve()
    assert template_store.path_to_ref(target, base) == "templates/btn.png"
    outside = write_png(tmp_path / "outside.png")
    with pytest.raises(TemplateError):
        template_store.path_to_ref(outside, base)
    nested = base / "sub"
    nested.mkdir()
    deep = write_png(nested / "deep.png")
    with pytest.raises(TemplateError):
        template_store.path_to_ref(deep, base)
    # 不要求文件存在，但路径必须安全
    assert not template_store.resolve_template_ref("templates/none.png", base).exists()


def test_import_template_file_copies_and_deduplicates(tmp_path):
    src = write_png(tmp_path / "src" / "button.png")
    ref1 = template_store.import_template_file(src)
    assert ref1 == "templates/button.png"
    assert (config.TEMPLATES_DIR / "button.png").is_file()
    # 相同内容再次导入，即使换了来源文件名也复用同一个文件
    other = write_png(tmp_path / "other" / "renamed.png")
    ref2 = template_store.import_template_file(other)
    assert ref2 == "templates/button.png"
    # 同名不同内容生成不冲突的新文件名
    clash = write_png(tmp_path / "clash" / "button.png", color=(10, 200, 10))
    ref3 = template_store.import_template_file(clash)
    assert ref3 == "templates/button_2.png"
    assert (config.TEMPLATES_DIR / "button_2.png").is_file()
    # 已经位于模板目录的文件直接返回引用
    inside = config.TEMPLATES_DIR / "button.png"
    assert template_store.import_template_file(inside) == "templates/button.png"
    with pytest.raises(TemplateError):
        template_store.import_template_file(tmp_path / "missing.png")


def test_write_template_blob_validation():
    with pytest.raises(TemplateError):
        template_store.write_template_blob("a.png", b"")
    ref = template_store.write_template_blob("x.png", b"fakepng")
    assert ref == "templates/x.png"
    assert (config.TEMPLATES_DIR / "x.png").read_bytes() == b"fakepng"


def test_normalize_reference_statuses(tmp_path):
    assert template_store.normalize_reference("") == ("", "empty")
    assert template_store.normalize_reference("   ") == ("", "empty")

    existing = write_png(config.TEMPLATES_DIR / "local.png")
    assert template_store.normalize_reference("templates/local.png") == (
        "templates/local.png", "ok")
    assert template_store.normalize_reference(str(existing)) == (
        "templates/local.png", "ok")

    outside = write_png(tmp_path / "external.png", color=(5, 100, 200))
    ref, status = template_store.normalize_reference(str(outside))
    assert status == "migrated" and ref == "templates/external.png"
    assert (config.TEMPLATES_DIR / "external.png").is_file()

    ref, status = template_store.normalize_reference(
        str(tmp_path / "not_here" / "gone.png"))
    assert status == "missing" and ref == "templates/gone.png"

    ref, status = template_store.normalize_reference("templates/missing.png")
    assert status == "missing" and ref == "templates/missing.png"

    # copy_external=False 时不写文件，仅生成安全占位引用
    outside2 = write_png(tmp_path / "other" / "ext2.png")
    ref, status = template_store.normalize_reference(str(outside2), copy_external=False)
    assert ref == "templates/ext2.png" and status == "ok"
    assert not (config.TEMPLATES_DIR / "ext2.png").exists()


def test_template_status_and_unique_filename():
    write_png(config.TEMPLATES_DIR / "ok.png")
    outside = write_png(config.TEMPLATES_DIR.parent / "outside_status.png")
    assert template_store.template_status("templates/ok.png") == "ok"
    assert template_store.template_status("templates/none.png") == "missing"
    assert template_store.template_status("") == "missing"
    assert template_store.template_status(str(outside)) == "external"
    assert template_store.template_status(str(outside) + ".nope") == "missing"
    assert template_store.unique_template_filename(
        "a.png", {"a.png", "a_2.png"}) == "a_3.png"
    assert template_store.unique_template_filename("b.png", set()) == "b.png"
    with pytest.raises(TemplateError):
        template_store.unique_template_filename("a.exe", set())