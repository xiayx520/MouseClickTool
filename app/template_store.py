"""模板图片仓库：便携引用解析、外部图片迁入与哈希校验。"""

import hashlib
import os
import re
from pathlib import Path, PurePosixPath

from . import config

TEMPLATE_PREFIX = "templates/"
ALLOWED_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp"}


class TemplateError(ValueError):
    """模板引用非法或无法访问。"""


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _templates_dir(templates_dir=None):
    return Path(templates_dir) if templates_dir is not None else config.TEMPLATES_DIR


def safe_basename(name):
    """只保留安全的单层文件名，拒绝目录与 Windows 保留字符。"""
    text = str(name or "").replace("\\", "/")
    base = text.rsplit("/", 1)[-1].strip()
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", base)
    base = base.strip(" .")
    if not base:
        raise TemplateError("模板文件名为空")
    return base


def normalize_ref(ref):
    """把引用规范为 ``templates/<文件名>``，非法或越界引用抛 TemplateError。"""
    text = str(ref or "").strip().replace("\\", "/")
    if not text:
        raise TemplateError("模板引用为空")
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        raise TemplateError("模板引用不能是绝对路径：%s" % ref)
    if text.startswith(TEMPLATE_PREFIX):
        rest = text[len(TEMPLATE_PREFIX):]
    else:
        rest = text
    parts = PurePosixPath(rest).parts
    if len(parts) != 1 or parts[0] in ("", ".", ".."):
        raise TemplateError("模板引用越出模板目录：%s" % ref)
    name = safe_basename(parts[0])
    if Path(name).suffix.lower() not in ALLOWED_SUFFIXES:
        raise TemplateError("不支持的模板图片格式：%s" % name)
    return TEMPLATE_PREFIX + name


def is_safe_ref(ref):
    try:
        normalize_ref(ref)
        return True
    except TemplateError:
        return False


def resolve_template_ref(ref, templates_dir=None):
    """把便携引用解析为本地绝对路径；不要求文件存在，但拒绝越界路径。"""
    canonical = normalize_ref(ref)
    name = canonical[len(TEMPLATE_PREFIX):]
    base = _templates_dir(templates_dir).resolve()
    path = (base / name).resolve()
    if path.parent != base:
        raise TemplateError("模板引用越出模板目录：%s" % ref)
    return path


def path_to_ref(path, templates_dir=None):
    """把模板目录内的路径转换为便携引用；目录外路径抛 TemplateError。"""
    base = _templates_dir(templates_dir).resolve()
    target = Path(path).resolve()
    try:
        relative = target.relative_to(base)
    except ValueError:
        raise TemplateError("模板不在模板目录中：%s" % path)
    if len(relative.parts) != 1:
        raise TemplateError("模板必须位于模板目录的顶层")
    return normalize_ref(TEMPLATE_PREFIX + relative.name)


def _choose_name(filename, blob, templates_dir=None):
    base = _templates_dir(templates_dir)
    base.mkdir(parents=True, exist_ok=True)
    name = safe_basename(filename)
    suffix = Path(name).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise TemplateError("不支持的模板图片格式：%s" % name)
    stem = Path(name).stem
    digest = sha256_bytes(blob)
    # 哈希去重：模板目录中已有完全相同的内容时直接复用，不再复制一份
    for existing_file in sorted(base.iterdir(), key=lambda p: p.name.lower()):
        if not existing_file.is_file():
            continue
        try:
            if sha256_file(existing_file) == digest:
                return existing_file.name
        except OSError:
            continue
    candidate = name
    index = 2
    while True:
        target = base / candidate
        if not target.exists():
            return candidate
        candidate = "%s_%d%s" % (stem, index, suffix)
        index += 1


def write_template_blob(filename, blob, templates_dir=None):
    """写入模板内容（相同内容复用文件名），返回便携引用。"""
    if not blob:
        raise TemplateError("模板内容为空")
    base = _templates_dir(templates_dir)
    name = _choose_name(filename, blob, base)
    path = base / name
    if not path.exists():
        tmp = path.with_name(path.name + ".tmp")
        with open(tmp, "wb") as f:
            f.write(blob)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        os.replace(tmp, path)
    return normalize_ref(TEMPLATE_PREFIX + name)


def import_template_file(src, templates_dir=None):
    """把用户选择的图片复制进模板目录并返回便携引用。"""
    source = Path(src)
    if not source.is_file():
        raise TemplateError("模板文件不存在：%s" % src)
    base = _templates_dir(templates_dir)
    base.mkdir(parents=True, exist_ok=True)
    try:
        if source.resolve().parent == base.resolve():
            return normalize_ref(TEMPLATE_PREFIX + source.name)
    except OSError:
        pass
    blob = source.read_bytes()
    return write_template_blob(source.name, blob, base)


def normalize_reference(value, templates_dir=None, copy_external=True):
    """迁移旧命令中的模板值，返回 ``(ref, status)``。

    status:
      - ``ok`` 已是合法且存在的模板引用
      - ``migrated`` 外部文件已复制进模板目录并改写为引用
      - ``missing`` 文件找不到，返回一个安全的占位引用供界面告警
      - ``empty`` 本来就没有设置模板
    """
    text = str(value or "").strip()
    if not text:
        return "", "empty"
    base = _templates_dir(templates_dir)
    looks_like_ref = text.replace("\\", "/").startswith(TEMPLATE_PREFIX)
    path = Path(text)
    if not looks_like_ref and (path.is_absolute() or os.sep in text or "/" in text or path.exists()):
        if path.is_file():
            if copy_external:
                ref = import_template_file(path, base)
            else:
                ref = normalize_ref(TEMPLATE_PREFIX + safe_basename(path.name))
            status = "ok"
            try:
                if copy_external and path.resolve().parent == base.resolve():
                    status = "ok"
                elif copy_external:
                    status = "migrated"
            except OSError:
                pass
            return ref, status
        # 外部文件已不存在：只保留安全的 basename 作为待修复引用
        try:
            name = safe_basename(text)
            return normalize_ref(TEMPLATE_PREFIX + name), "missing"
        except TemplateError:
            return "", "missing"

    try:
        ref = normalize_ref(text)
    except TemplateError:
        return "", "missing"
    try:
        exists = resolve_template_ref(ref, base).is_file()
    except TemplateError:
        exists = False
    return ref, ("ok" if exists else "missing")


def template_status(value, templates_dir=None):
    """返回模板当前状态：ok / missing / external。"""
    text = str(value or "").strip()
    if not text:
        return "missing"
    base = _templates_dir(templates_dir)
    try:
        normalized = normalize_ref(text)
        return "ok" if resolve_template_ref(normalized, base).is_file() else "missing"
    except TemplateError:
        path = Path(text)
        if path.is_absolute() and path.is_file():
            return "external"
        return "missing"


def unique_template_filename(filename, reserved_names):
    """在给定保留名集合中生成不冲突的安全文件名。"""
    name = safe_basename(filename)
    suffix = Path(name).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise TemplateError("不支持的模板图片格式：%s" % name)
    stem = Path(name).stem
    existing = {str(n).lower() for n in reserved_names}
    candidate = name
    index = 2
    while candidate.lower() in existing:
        candidate = "%s_%d%s" % (stem, index, suffix)
        index += 1
    return candidate