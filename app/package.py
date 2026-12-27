"""项目包（.ldq）导入导出：内嵌模板、哈希校验、预览与原子安装。"""

import copy
import json
import os
import tempfile
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from . import commands as command_utils
from . import config, storage, template_store
from .models import Macro
from .version import APP_VERSION, PACKAGE_FORMAT, PACKAGE_FORMAT_VERSION, SCHEMA_VERSION

MAX_PACKAGE_ENTRIES = 1000
MAX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
MAX_SINGLE_FILE_BYTES = 20 * 1024 * 1024
MAX_COMPRESSION_RATIO = 200
MAX_JSON_BYTES = 20 * 1024 * 1024


@dataclass
class ImportPlan:
    path: str
    legacy: bool = False
    format_version: int = 1
    app_version: str = ""
    macros: list = field(default_factory=list)
    items: list = field(default_factory=list)
    templates: list = field(default_factory=list)
    template_blobs: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    fatal: bool = False
    conflict_policy: str = "rename"
    # v1.2.0：子脚本依赖与重映射信息
    scripts: list = field(default_factory=list)
    dependencies: list = field(default_factory=list)
    missing_scripts: list = field(default_factory=list)

    @property
    def valid_macros(self):
        return len(self.macros)

    def template_counts(self):
        counts = {"new": 0, "reuse": 0, "conflict_rename": 0,
                  "skipped": 0, "missing": 0}
        for item in self.templates:
            counts[item["status"]] = counts.get(item["status"], 0) + 1
        return counts


def _macro_dict(macro):
    return macro.to_dict() if hasattr(macro, "to_dict") else copy.deepcopy(dict(macro))


def _parse_json_bytes(raw, label):
    try:
        return json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError:
        raise storage.DataFileError("%s 不是 UTF-8 文本" % label)
    except json.JSONDecodeError as exc:
        raise storage.DataFileError(
            "%s 解析失败（第 %d 行第 %d 列）：%s"
            % (label, exc.lineno, exc.colno, exc.msg))


def _validate_zip_member(name):
    """校验 ZIP 条目路径，拒绝绝对路径、盘符和目录穿越。"""
    text = str(name or "").replace("\\", "/")
    if not text or text.startswith("/"):
        raise storage.DataFileError("项目包包含非法路径：%r" % name)
    if len(text) >= 2 and text[1] == ":":
        raise storage.DataFileError("项目包包含盘符路径：%s" % name)
    parts = [p for p in text.split("/") if p != ""]
    if any(p in (".", "..") for p in parts):
        raise storage.DataFileError("项目包包含目录穿越路径：%s" % name)
    return "/".join(parts)


def _read_zip_json(zf, member, label):
    info = zf.getinfo(member)
    if info.file_size > MAX_JSON_BYTES:
        raise storage.DataFileError("%s 超过大小限制" % label)
    raw = zf.read(member)
    return _parse_json_bytes(raw, label)


def _load_package_archive(path, target_templates_dir):
    """读取并校验 .ldq 原始内容，返回 ``(manifest, raw_macros, source_blobs, warnings)``。"""
    warnings = []
    try:
        zf = zipfile.ZipFile(path, "r")
    except (zipfile.BadZipFile, OSError) as exc:
        raise storage.DataFileError("无法打开项目包：%s" % exc)

    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_PACKAGE_ENTRIES:
            raise storage.DataFileError("项目包条目过多（上限 %d）" % MAX_PACKAGE_ENTRIES)
        total_size = 0
        names = {}
        for info in infos:
            if info.flag_bits & 0x1:
                raise storage.DataFileError("项目包不支持加密条目")
            name = _validate_zip_member(info.filename)
            if info.is_dir() or info.filename.endswith("/"):
                continue
            if info.file_size > MAX_SINGLE_FILE_BYTES:
                raise storage.DataFileError("条目 %s 超过单文件大小限制" % name)
            total_size += info.file_size
            if total_size > MAX_UNCOMPRESSED_BYTES:
                raise storage.DataFileError("项目包解压后体积超过限制")
            if info.file_size > 0:
                ratio = float(info.file_size) / max(1, info.compress_size)
                if ratio > MAX_COMPRESSION_RATIO:
                    raise storage.DataFileError("条目 %s 压缩比异常" % name)
            if name in names:
                raise storage.DataFileError("项目包包含重复条目：%s" % name)
            if name not in ("manifest.json", "data.json") and not name.startswith("templates/"):
                raise storage.DataFileError("项目包包含未预期的文件：%s" % name)
            names[name] = info

        if "manifest.json" not in names or "data.json" not in names:
            raise storage.DataFileError("项目包缺少 manifest.json 或 data.json")

        manifest = _read_zip_json(zf, "manifest.json", "manifest.json")
        if not isinstance(manifest, dict):
            raise storage.DataFileError("manifest.json 顶层必须是对象")
        if manifest.get("format") != PACKAGE_FORMAT:
            raise storage.DataFileError("不是连点器项目包（format 不匹配）")
        fmt_version = manifest.get("format_version")
        if not isinstance(fmt_version, int) or isinstance(fmt_version, bool) or fmt_version < 1:
            raise storage.DataFileError("manifest.json.format_version 非法")
        if fmt_version > PACKAGE_FORMAT_VERSION:
            raise storage.DataFileError(
                "项目包格式 v%d 高于当前支持版本 v%d，请升级连点器后再导入"
                % (fmt_version, PACKAGE_FORMAT_VERSION))

        data = _read_zip_json(zf, "data.json", "data.json")
        if not isinstance(data, dict):
            raise storage.DataFileError("data.json 顶层必须是对象")
        data_version = data.get("schema_version", 1)
        if not isinstance(data_version, int) or isinstance(data_version, bool) or data_version < 1:
            raise storage.DataFileError("data.json.schema_version 非法")
        if data_version > SCHEMA_VERSION:
            raise storage.DataFileError(
                "项目包数据版本 v%d 高于当前支持版本 v%d" % (data_version, SCHEMA_VERSION))
        raw_macros = data.get("macros", [])
        if not isinstance(raw_macros, list):
            raise storage.DataFileError("data.json.macros 必须是数组")

        manifest_templates = manifest.get("templates", [])
        if not isinstance(manifest_templates, list):
            raise storage.DataFileError("manifest.json.templates 必须是数组")
        declared = {}
        for index, entry in enumerate(manifest_templates):
            if not isinstance(entry, dict):
                raise storage.DataFileError("manifest.templates[%d] 必须是对象" % index)
            raw_path = entry.get("path", "")
            try:
                ref = template_store.normalize_ref(raw_path)
            except template_store.TemplateError as exc:
                raise storage.DataFileError(
                    "manifest.templates[%d] 路径非法：%s" % (index, exc))
            if ref in declared:
                raise storage.DataFileError("manifest 中模板重复：%s" % ref)
            digest = entry.get("sha256", "")
            if (not isinstance(digest, str) or len(digest) != 64
                    or any(c not in "0123456789abcdef" for c in digest.lower())):
                raise storage.DataFileError("manifest 中模板 %s 的 sha256 非法" % ref)
            size = entry.get("size")
            if not isinstance(size, int) or isinstance(size, bool) or size < 0:
                raise storage.DataFileError("manifest 中模板 %s 的 size 非法" % ref)
            if ref not in names:
                raise storage.DataFileError("项目包缺少清单中的模板：%s" % ref)
            info = names[ref]
            if info.file_size != size:
                raise storage.DataFileError("模板 %s 大小与清单不一致" % ref)
            blob = zf.read(ref)
            actual = template_store.sha256_bytes(blob)
            if actual.lower() != digest.lower():
                raise storage.DataFileError("模板 %s 校验失败（哈希不一致）" % ref)
            declared[ref] = {"blob": blob, "sha256": actual, "size": size}

        for name in names:
            if name.startswith("templates/") and name not in declared:
                raise storage.DataFileError("项目包包含未在清单登记的模板：%s" % name)

    raw_missing = manifest.get("missing_templates", [])
    if isinstance(raw_missing, list):
        for ref in raw_missing:
            if isinstance(ref, str) and ref not in declared:
                warnings.append("导出时模板缺失：%s" % ref)
    return manifest, raw_macros, declared, warnings


def _load_legacy_json(path):
    path = Path(path)
    try:
        if path.stat().st_size > MAX_JSON_BYTES:
            raise storage.DataFileError("JSON 文件过大")
        raw = json.loads(path.read_text(encoding="utf-8"))
    except storage.DataFileError:
        raise
    except json.JSONDecodeError as exc:
        raise storage.DataFileError(
            "JSON 解析失败（第 %d 行第 %d 列）：%s" % (exc.lineno, exc.colno, exc.msg))
    except (OSError, UnicodeError) as exc:
        raise storage.DataFileError("无法读取 JSON 文件：%s" % exc)
    if isinstance(raw, dict):
        version = raw.get("schema_version", 1)
        if isinstance(version, int) and version > SCHEMA_VERSION:
            raise storage.DataFileError(
                "JSON 数据版本 v%d 高于当前支持版本 v%d" % (version, SCHEMA_VERSION))
        macros = raw.get("macros", [])
    else:
        macros = raw
    if not isinstance(macros, list):
        raise storage.DataFileError("JSON 中缺少可用的宏数组")
    return macros


def _collect_refs(commands_list):
    refs = set()
    for _path, cmd, _depth in command_utils.flat_walk(commands_list):
        if cmd.get("type") in ("image", "if"):
            value = str(cmd.get("image", "") or "").strip()
            if value:
                refs.add(value)
    return refs


def _rewrite_refs(commands_list, mapping):
    for _path, cmd, _depth in command_utils.flat_walk(commands_list):
        if cmd.get("type") in ("image", "if"):
            old = str(cmd.get("image", "") or "").strip()
            if old and old in mapping and mapping[old]:
                cmd["image"] = mapping[old]


def _collect_call_targets(commands_list):
    """返回命令树中 call.script_id 的有序去重列表（忽略空白）。"""
    result = []
    seen = set()
    for _path, cmd, _depth in command_utils.flat_walk(commands_list):
        if cmd.get("type") == "call":
            target = str(cmd.get("script_id", "") or "").strip()
            if target and target not in seen:
                seen.add(target)
                result.append(target)
    return result


def _rewrite_call_targets(commands_list, mapping):
    """按 old_id -> new_id 批量重写 call.script_id。"""
    for _path, cmd, _depth in command_utils.flat_walk(commands_list):
        if cmd.get("type") == "call":
            old = str(cmd.get("script_id", "") or "").strip()
            if old and old in mapping and mapping[old]:
                cmd["script_id"] = mapping[old]


def _is_mapping_target_valid(commands_list, by_id, info_by_id, target_id):
    return target_id in by_id and info_by_id.get(target_id, {}).get("valid", False)


def _find_call_cycle_nodes(graph):
    """返回有向图中所有处于循环调用中的节点集合。"""
    state = {}
    stack = []
    cycle_nodes = set()

    def dfs(node):
        state[node] = 1
        stack.append(node)
        for target in graph.get(node, []):
            if state.get(target, 0) == 0:
                dfs(target)
            elif state.get(target) == 1:
                cycle_nodes.update(stack[stack.index(target):])
        stack.pop()
        state[node] = 2

    for node in sorted(graph):
        if state.get(node, 0) == 0:
            dfs(node)
    return cycle_nodes


def _choose_target_ref(source_ref, blob, digest, policy, target_templates_dir,
                       reserved):
    name = source_ref[len(template_store.TEMPLATE_PREFIX):]
    base = Path(target_templates_dir)
    existing = base / name
    if not existing.exists():
        reserved.add(name.lower())
        return "templates/" + name, "new"
    try:
        existing_digest = template_store.sha256_file(existing)
    except OSError:
        existing_digest = ""
    if existing_digest.lower() == digest.lower():
        reserved.add(name.lower())
        return "templates/" + name, "reuse"
    if policy == "skip":
        return None, "skipped"
    new_name = template_store.unique_template_filename(name, reserved)
    reserved.add(new_name.lower())
    return "templates/" + new_name, "conflict_rename"


def inspect_import(path, data_dir=None, conflict_policy="rename", templates_dir=None):
    """校验项目包/旧 JSON 并生成导入预览计划；不写入任何用户数据。"""
    path = Path(path)
    if conflict_policy not in ("rename", "skip"):
        conflict_policy = "rename"
    if templates_dir is not None:
        target_templates_dir = Path(templates_dir)
    elif data_dir is not None:
        target_templates_dir = Path(data_dir) / "templates"
    else:
        target_templates_dir = config.TEMPLATES_DIR

    plan = ImportPlan(path=str(path), conflict_policy=conflict_policy)
    try:
        if not path.is_file():
            raise storage.DataFileError("文件不存在：%s" % path)
        if path.stat().st_size > MAX_UNCOMPRESSED_BYTES:
            raise storage.DataFileError("项目文件过大")
        is_zip = zipfile.is_zipfile(str(path))
        legacy = not is_zip and path.suffix.lower() == ".json"
        if not is_zip and not legacy:
            raise storage.DataFileError("不是有效的项目包（.ldq）或旧版 JSON 文件")

        if legacy:
            raw_macros = _load_legacy_json(path)
            manifest = {}
            source_blobs = {}
            plan.legacy = True
            plan.format_version = 1
            plan.app_version = ""
        else:
            manifest, raw_macros, source_blobs, pkg_warnings = _load_package_archive(
                path, target_templates_dir)
            plan.warnings.extend(pkg_warnings)
            plan.format_version = manifest.get("format_version", 1)
            plan.app_version = str(manifest.get("app_version", "") or "")

        entries = []
        referenced = set()
        with tempfile.TemporaryDirectory(prefix="ldq-inspect-") as staging:
            staging_dir = Path(staging)
            for index, raw_item in enumerate(raw_macros):
                item_warnings = []
                raw_name = raw_item.get("name") if isinstance(raw_item, dict) else ""
                raw_id = raw_item.get("id") if isinstance(raw_item, dict) else ""
                info = {"index": index, "name": str(raw_name or "未命名"), "kind": "record",
                        "command_count": 0, "valid": True, "errors": [],
                        "warnings": [], "macro_index": None,
                        "original_id": str(raw_id or "")}
                try:
                    normalized = storage.normalize_macro_dict(
                        raw_item, "macros[%d]" % index, templates_dir=staging_dir,
                        warnings=item_warnings,
                        copy_external=legacy)
                    normalized["window_anchor_valid"] = False
                except storage.DataFileError as exc:
                    info["valid"] = False
                    info["errors"].append(str(exc))
                    entries.append({"info": info, "data": None, "refs": set()})
                    continue
                info["name"] = normalized.get("name") or "未命名"
                info["kind"] = normalized.get("kind", "record")
                info["original_id"] = normalized.get("id", "")
                info["command_count"] = command_utils.count_commands(
                    normalized.get("commands", []))
                # 模板缺失由后面的模板清单统一提示，去掉规范化阶段的重复告警
                info["warnings"].extend(
                    w for w in item_warnings if "模板缺失或无法迁入" not in w)
                refs = _collect_refs(normalized.get("commands", []))
                referenced.update(refs)
                if legacy:
                    for ref in refs:
                        if ref not in source_blobs:
                            staged = template_store.resolve_template_ref(ref, staging_dir)
                            target = template_store.resolve_template_ref(
                                ref, target_templates_dir)
                            if staged.is_file():
                                blob = staged.read_bytes()
                            elif target.is_file():
                                blob = target.read_bytes()
                            else:
                                continue
                            source_blobs[ref] = {
                                "blob": blob,
                                "sha256": template_store.sha256_bytes(blob),
                                "size": len(blob),
                            }
                entries.append({"info": info, "data": normalized, "refs": refs})

            # 确定项目包中每个模板的状态与目标引用
            base = Path(target_templates_dir)
            reserved = set()
            if base.exists():
                reserved.update(p.name.lower() for p in base.iterdir() if p.is_file())
            by_ref = {}
            mapping = {}
            template_entries = []
            for ref in sorted(source_blobs, key=lambda r: r.lower()):
                meta = source_blobs[ref]
                blob = meta["blob"]
                digest = meta["sha256"]
                target_ref, status = _choose_target_ref(
                    ref, blob, digest, conflict_policy, target_templates_dir, reserved)
                record = {
                    "ref": ref, "name": Path(ref).name, "sha256": digest,
                    "size": len(blob), "status": status, "target_ref": target_ref,
                }
                template_entries.append(record)
                by_ref[ref] = record
                mapping[ref] = target_ref
                if status in ("new", "conflict_rename"):
                    plan.template_blobs[target_ref] = blob
                elif status == "reuse":
                    mapping[ref] = target_ref
                elif status == "skipped":
                    plan.warnings.append("模板同名冲突且选择跳过：%s" % ref)
            # 被命令引用但包内没有的模板
            missing_refs = sorted(referenced - set(source_blobs), key=lambda r: r.lower())
            for ref in missing_refs:
                record = {"ref": ref, "name": Path(ref).name, "sha256": "",
                          "size": 0, "status": "missing", "target_ref": ref}
                template_entries.append(record)
                mapping[ref] = ref
            plan.templates = sorted(template_entries,
                                    key=lambda t: (t["status"] == "missing", t["name"].lower()))

            # 单条校验：模板跳过依赖、命令树语法和运行时提示
            id_counts = {}
            for entry in entries:
                info = entry["info"]
                if info.get("original_id"):
                    id_counts[info["original_id"]] = id_counts.get(info["original_id"], 0) + 1
            candidates = {}
            info_by_id = {}
            for entry in entries:
                info, data, refs = entry["info"], entry["data"], entry["refs"]
                if not info["valid"] or data is None:
                    continue
                skipped = [r for r in sorted(refs) if mapping.get(r, r) is None]
                if skipped:
                    info["valid"] = False
                    info["errors"].append(
                        "依赖的模板存在同名冲突且已选择跳过：%s"
                        % "、".join(Path(r).name for r in skipped))
                    continue
                _rewrite_refs(data.get("commands", []), mapping)
                for ref in sorted(refs):
                    if ref in missing_refs:
                        info["warnings"].append("模板缺失：%s，运行前需重新选择" % ref)
                errors, warnings = command_utils.validate_command_tree(
                    data.get("commands", []), runtime=False)
                if errors:
                    info["valid"] = False
                    info["errors"].extend(errors)
                    continue
                runtime_errors, _rw = command_utils.validate_command_tree(
                    data.get("commands", []), runtime=True)
                for err in runtime_errors:
                    message = "命令尚不完整：%s" % err
                    if message not in info["warnings"]:
                        info["warnings"].append(message)
                orig_id = data.get("id", "")
                if not orig_id:
                    orig_id = uuid.uuid4().hex[:12]
                    data["id"] = orig_id
                    info["original_id"] = orig_id
                if id_counts.get(orig_id, 0) > 1:
                    info["valid"] = False
                    info["errors"].append("项目包中存在重复的脚本 id：%s" % orig_id)
                    continue
                info["dependencies"] = []
                candidates[orig_id] = data
                info_by_id[orig_id] = info

            # 建立包内 id 索引（包含无效条目），用于给出缺失/无效依赖原因
            known_entries = {}
            for entry in entries:
                info = entry["info"]
                orig_id = info.get("original_id", "")
                if orig_id:
                    known_entries.setdefault(orig_id, info)
            targets_map = {
                orig_id: _collect_call_targets(data.get("commands", []))
                for orig_id, data in candidates.items()
            }

            # 依赖缺失或指向无效条目时级联失效
            active = dict(candidates)
            changed = True
            while changed:
                changed = False
                for orig_id in list(active):
                    info = info_by_id[orig_id]
                    if not info["valid"]:
                        active.pop(orig_id, None)
                        continue
                    missing_targets = []
                    invalid_targets = []
                    missing_ids = []
                    for target in targets_map.get(orig_id, []):
                        target_info = known_entries.get(target)
                        if target_info is None:
                            missing_ids.append(target)
                        elif target not in active or not info_by_id.get(target, {}).get("valid"):
                            invalid_targets.append((target, target_info))
                    if missing_ids:
                        for target in missing_ids:
                            plan.missing_scripts.append({
                                "id": target, "name": "",
                                "referenced_by": info.get("name", ""),
                                "referenced_by_id": orig_id,
                            })
                            info["errors"].append("缺少依赖的子脚本：%s" % target)
                        info["valid"] = False
                        active.pop(orig_id, None)
                        changed = True
                        continue
                    if invalid_targets:
                        for target, target_info in invalid_targets:
                            label = target_info.get("name", target)
                            info["errors"].append(
                                "依赖的子脚本无效：%s（%s）" % (label, target))
                        info["valid"] = False
                        active.pop(orig_id, None)
                        changed = True
                        continue

            # 静态调用环检测（仅在当前有效条目组成的图上检测），随后再次级联失效
            graph = {
                orig_id: [t for t in targets_map.get(orig_id, []) if t in active]
                for orig_id in active
            }
            cycle_nodes = _find_call_cycle_nodes(graph)
            if cycle_nodes:
                cycle_names = "、".join(
                    str(info_by_id[n].get("name", n)) for n in sorted(cycle_nodes))
                for orig_id in sorted(cycle_nodes):
                    info = info_by_id[orig_id]
                    info["valid"] = False
                    info["errors"].append("子脚本存在循环调用：%s" % cycle_names)
                    active.pop(orig_id, None)
                changed = True
                while changed:
                    changed = False
                    for orig_id in list(active):
                        info = info_by_id[orig_id]
                        invalid_targets = []
                        for target in targets_map.get(orig_id, []):
                            target_info = known_entries.get(target)
                            if target not in active or not info_by_id.get(target, {}).get("valid"):
                                invalid_targets.append((target, target_info or {}))
                        if invalid_targets:
                            for target, target_info in invalid_targets:
                                info["errors"].append(
                                    "依赖的子脚本无效：%s（%s）" % (
                                        target_info.get("name", target), target))
                            info["valid"] = False
                            active.pop(orig_id, None)
                            changed = True

            # 为全部有效条目分配新的本地 id，并批量重映射包内 call 引用
            id_mapping = {orig_id: uuid.uuid4().hex[:12] for orig_id in active}
            for orig_id, data in active.items():
                data["id"] = id_mapping[orig_id]
                _rewrite_call_targets(data.get("commands", []), id_mapping)
                info = info_by_id[orig_id]
                info["id"] = id_mapping[orig_id]
                info["dependencies"] = [
                    {"id": t, "new_id": id_mapping.get(t, ""),
                     "name": active[t].get("name", "") if t in active else ""}
                    for t in targets_map.get(orig_id, [])
                ]
                plan.scripts.append({
                    "id": data["id"], "original_id": orig_id,
                    "name": data.get("name", ""), "kind": data.get("kind", "script"),
                    "depends_on": [id_mapping[t] for t in targets_map.get(orig_id, [])
                                   if t in id_mapping],
                })
            for orig_id, data in active.items():
                for target in targets_map.get(orig_id, []):
                    if target in active:
                        plan.dependencies.append({
                            "from": data["id"],
                            "from_name": data.get("name", ""),
                            "to": active[target]["id"],
                            "to_name": active[target].get("name", ""),
                        })

            # 按输入顺序产出导入项与有效宏
            valid_macros = []
            for entry in entries:
                info, data = entry["info"], entry["data"]
                if info["valid"] and data is not None and info.get("original_id") in id_mapping:
                    info["macro_index"] = len(valid_macros)
                    valid_macros.append(data)
                elif info["valid"]:
                    info["valid"] = False
                    if not info["errors"]:
                        info["errors"].append("脚本依赖校验未通过")
                plan.items.append(info)
            plan.macros = valid_macros
            if not plan.macros and not any(t["status"] in ("new", "reuse", "conflict_rename")
                                           for t in plan.templates):
                plan.warnings.append("没有可导入的宏或模板")
            plan.errors.extend(
                "%s：%s" % (item["name"], err)
                for item in plan.items if not item["valid"] for err in item["errors"])
    except storage.DataFileError as exc:
        plan.fatal = True
        plan.errors.append(str(exc))
    except (OSError, zipfile.BadZipFile, KeyError) as exc:
        plan.fatal = True
        plan.errors.append("读取项目包失败：%s" % exc)
    return plan


def apply_import(store, plan):
    """按已生成的预览计划安装模板并写入宏；失败时回滚模板与宏列表。"""
    if plan.fatal:
        raise storage.DataFileError("；".join(plan.errors) or "导入计划无效")
    if not plan.macros:
        return {"imported": [], "templates_added": [], "templates_reused": [],
                "warnings": list(plan.warnings)}
    base = Path(config.TEMPLATES_DIR)
    base.mkdir(parents=True, exist_ok=True)
    created_paths = []
    added_refs = []
    reused_refs = []
    try:
        for target_ref, blob in plan.template_blobs.items():
            target = template_store.resolve_template_ref(target_ref, base)
            if target.exists():
                if template_store.sha256_file(target) != template_store.sha256_bytes(blob):
                    raise storage.DataFileError(
                        "模板 %s 在预览后发生变化，请重新预览导入" % target.name)
                reused_refs.append(target_ref)
                continue
            tmp = target.with_name(target.name + ".import-tmp")
            with open(tmp, "wb") as f:
                f.write(blob)
                f.flush()
                try:
                    os.fsync(f.fileno())
                except OSError:
                    pass
            os.replace(str(tmp), str(target))
            created_paths.append(target)
            added_refs.append(target_ref)
        for tpl in plan.templates:
            if tpl["status"] == "reuse" and tpl["target_ref"]:
                reused_refs.append(tpl["target_ref"])
        data_list = [copy.deepcopy(dict(item)) for item in plan.macros]
        existing_ids = {m.id for m in store.macros}
        if any(item.get("id") in existing_ids for item in data_list):
            # 同一计划重复导入或与本地已有脚本 id 冲突时，整包重新映射并同步 call 引用
            mapping = {item.get("id"): uuid.uuid4().hex[:12] for item in data_list}
            for item in data_list:
                old_id = item.get("id")
                item["id"] = mapping.get(old_id, uuid.uuid4().hex[:12])
                _rewrite_call_targets(item.get("commands", []), mapping)
        macros = [Macro.from_dict(item) for item in data_list]
        imported = store.add_imported(macros, force_backup=True, remap_ids=False)
        return {"imported": imported, "templates_added": added_refs,
                "templates_reused": sorted(set(reused_refs)),
                "warnings": list(plan.warnings)}
    except Exception as exc:
        for path in created_paths:
            try:
                path.unlink()
            except OSError:
                pass
        if isinstance(exc, storage.DataFileError):
            raise
        raise storage.DataFileError("导入失败：%s" % exc)


def prepare_export(macros, templates_dir=None, all_macros=None):
    """规范化待导出宏，递归收集子脚本闭包与模板，返回预览所需信息。"""
    target_templates_dir = Path(templates_dir) if templates_dir else config.TEMPLATES_DIR
    selected = []
    for macro in macros or []:
        data = _macro_dict(macro)
        if not data.get("id"):
            data["id"] = uuid.uuid4().hex[:12]
        selected.append(data)
    pool_source = all_macros if all_macros is not None else macros
    pool = {}
    for macro in pool_source or []:
        data = _macro_dict(macro)
        mid = str(data.get("id") or "")
        if mid:
            pool[mid] = data
    for data in selected:
        pool.setdefault(str(data["id"]), data)

    included = []
    included_ids = set()
    queued_ids = set()
    queue = []
    for data in selected:
        mid = str(data.get("id"))
        if mid in queued_ids:
            continue
        queued_ids.add(mid)
        queue.append(data)
    missing_scripts = []
    missing_seen = set()
    export_warnings = []
    while queue:
        data = queue.pop(0)
        mid = str(data.get("id") or "")
        if mid in included_ids:
            continue
        included_ids.add(mid)
        included.append(data)
        for target in _collect_call_targets(data.get("commands", [])):
            if target in included_ids or target in queued_ids:
                continue
            dependency = pool.get(target)
            if dependency is None:
                if target not in missing_seen:
                    missing_seen.add(target)
                    missing_scripts.append({
                        "id": target, "name": "",
                        "referenced_by": data.get("name", ""),
                        "referenced_by_id": mid,
                    })
                    export_warnings.append(
                        "导出时缺少子脚本：%s（%s）" % (data.get("name", "未命名"), target))
                continue
            queued_ids.add(target)
            queue.append(copy.deepcopy(dependency))

    raw_doc = {"macros": included}
    warnings = []
    doc = storage.migrate_macros_document(
        raw_doc, templates_dir=target_templates_dir, warnings=warnings)
    warnings.extend(export_warnings)
    refs = set()
    for macro in doc.get("macros", []):
        refs.update(_collect_refs(macro.get("commands", [])))
    templates = []
    missing = []
    for ref in sorted(refs, key=lambda r: r.lower()):
        path = template_store.resolve_template_ref(ref, target_templates_dir)
        if not path.is_file():
            missing.append(ref)
            continue
        blob_size = path.stat().st_size
        templates.append({
            "ref": ref, "name": path.name,
            "sha256": template_store.sha256_file(path),
            "size": blob_size, "_path": path,
        })
    return {"document": doc, "templates": templates, "missing": missing,
            "warnings": warnings, "missing_scripts": missing_scripts}


def export_package(macros, path, app_version=APP_VERSION, templates_dir=None,
                   all_macros=None):
    """导出选中的宏/脚本及其引用的子脚本闭包和模板为 .ldq 项目包。"""
    if not macros:
        raise storage.DataFileError("没有可导出的宏或脚本")
    path = Path(path)
    prepared = prepare_export(macros, templates_dir=templates_dir,
                              all_macros=all_macros)
    doc = prepared["document"]
    templates = prepared["templates"]
    template_dir = Path(templates_dir) if templates_dir else config.TEMPLATES_DIR
    created_at = time.strftime("%Y-%m-%d %H:%M:%S")
    scripts_manifest = []
    dependencies = []
    for macro in doc.get("macros", []):
        targets = _collect_call_targets(macro.get("commands", []))
        scripts_manifest.append({
            "id": macro.get("id"),
            "name": macro.get("name"),
            "kind": macro.get("kind"),
            "depends_on": targets,
        })
        for target in targets:
            dependencies.append({
                "from": macro.get("id"),
                "from_name": macro.get("name"),
                "to": target,
            })
    missing_scripts = list(prepared.get("missing_scripts", []))
    manifest = {
        "format": PACKAGE_FORMAT,
        "format_version": PACKAGE_FORMAT_VERSION,
        "app_version": app_version,
        "created_at": created_at,
        "entry": {
            "macro_count": len(doc["macros"]),
            "script_count": sum(1 for m in doc["macros"] if m.get("kind") == "script"),
            "dependency_count": len(dependencies),
        },
        "macros": [
            {"id": m.get("id"), "name": m.get("name"), "kind": m.get("kind")}
            for m in doc["macros"]
        ],
        "scripts": scripts_manifest,
        "dependencies": dependencies,
        "missing_scripts": missing_scripts,
        "templates": [
            {"path": t["ref"], "sha256": t["sha256"], "size": t["size"]}
            for t in templates
        ],
        "missing_templates": list(prepared["missing"]),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("manifest.json", json.dumps(
                manifest, ensure_ascii=False, indent=2))
            zf.writestr("data.json", json.dumps(
                doc, ensure_ascii=False, indent=2))
            for template in templates:
                blob = template_store.resolve_template_ref(
                    template["ref"], template_dir).read_bytes()
                if template_store.sha256_bytes(blob) != template["sha256"]:
                    raise storage.DataFileError(
                        "模板 %s 在导出过程中发生变化" % template["ref"])
                zf.writestr(template["ref"], blob)
        os.replace(str(tmp), str(path))
    except Exception as exc:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        if isinstance(exc, storage.DataFileError):
            raise
        raise storage.DataFileError("导出失败：%s" % exc)
    return {
        "path": str(path), "manifest": manifest,
        "templates": [t["ref"] for t in templates],
        "missing": list(prepared["missing"]),
        "missing_scripts": missing_scripts,
        "warnings": list(prepared["warnings"]),
    }