"""本地数据文件：严格校验、版本迁移、备份轮转与恢复辅助。"""

import copy
import json
import os
import re
import shutil
import time
import uuid
from pathlib import Path

from . import config, template_store
from .version import SCHEMA_VERSION

_MISSING = object()
REASON_SAFE = re.compile(r"[^a-zA-Z0-9_-]+")


class DataFileError(Exception):
    """数据文件无法读取、格式非法或版本不受支持。"""


class ValidationError(DataFileError):
    """数据结构校验失败，消息包含具体字段路径。"""


# ---------------------------------------------------------------- JSON 读写

def load_json_strict(path, default=_MISSING, expect_type=None):
    path = Path(path)
    if not path.exists():
        if default is not _MISSING:
            return copy.deepcopy(default)
        raise DataFileError("文件不存在：%s" % path)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as exc:
        raise DataFileError(
            "JSON 解析失败（%s 第 %d 行第 %d 列）：%s"
            % (path, exc.lineno, exc.colno, exc.msg))
    except (OSError, UnicodeError) as exc:
        raise DataFileError("无法读取文件 %s：%s" % (path, exc))
    if expect_type is not None and not isinstance(data, expect_type):
        expected = getattr(expect_type, "__name__", str(expect_type))
        raise DataFileError("文件 %s 的顶层类型应为 %s" % (path, expected))
    return data


def _fsync_file(f):
    try:
        f.flush()
        os.fsync(f.fileno())
    except OSError:
        pass


def atomic_write_json(path, data, backup=False, reason="save",
                      force_backup=False, keep=10, min_backup_interval=0.0,
                      now=None):
    """原子写入 JSON；可选在覆盖前生成备份。now 用于测试固定备份时间戳。"""
    path = Path(path)
    try:
        payload = json.dumps(data, ensure_ascii=False, indent=2)
    except (TypeError, ValueError) as exc:
        raise ValidationError("数据无法序列化为 JSON：%s" % exc)
    path.parent.mkdir(parents=True, exist_ok=True)
    if backup and path.exists():
        backup_file(path, reason=reason, force=force_backup, keep=keep,
                    min_interval_seconds=min_backup_interval, now=now)
    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(payload)
            _fsync_file(f)
        os.replace(str(tmp), str(path))
    except OSError as exc:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise DataFileError("写入文件 %s 失败：%s" % (path, exc))
    return path


# ---------------------------------------------------------------- 备份与恢复

def _timestamp(now=None):
    value = time.time() if now is None else float(now)
    return time.strftime("%Y%m%d-%H%M%S", time.localtime(value)) + "-%03d" % (
        int((value % 1) * 1000))


def list_backups(path):
    path = Path(path)
    backups_dir = config.BACKUPS_DIR
    if not backups_dir.exists():
        return []
    pattern = "%s-*%s" % (path.stem, path.suffix)
    files = [p for p in backups_dir.glob(pattern) if p.is_file()]
    return sorted(files, key=lambda p: p.name, reverse=True)


def backup_file(path, reason="save", force=False, keep=10,
                min_interval_seconds=0.0, now=None):
    """把现有文件复制到 backups/，按时间命名并保留最近 keep 份。"""
    path = Path(path)
    if not path.is_file():
        return None
    backups_dir = config.BACKUPS_DIR
    backups_dir.mkdir(parents=True, exist_ok=True)
    existing = list_backups(path)
    if (not force and min_interval_seconds and existing):
        try:
            age = time.time() - existing[0].stat().st_mtime
            if age < min_interval_seconds:
                return None
        except OSError:
            pass
    stamp = _timestamp(now)
    safe_reason = REASON_SAFE.sub("_", str(reason or "save"))[:24] or "save"
    base_name = "%s-%s-%s%s" % (path.stem, stamp, safe_reason, path.suffix)
    target = backups_dir / base_name
    counter = 2
    while target.exists():
        target = backups_dir / ("%s-%s-%s_%d%s" % (
            path.stem, stamp, safe_reason, counter, path.suffix))
        counter += 1
    try:
        shutil.copy2(str(path), str(target))
    except OSError as exc:
        raise DataFileError("创建备份失败：%s" % exc)
    keep = max(1, int(keep or 1))
    for old in list_backups(path)[keep:]:
        try:
            old.unlink()
        except OSError:
            pass
    return target


def quarantine_file(path, now=None):
    """把无法解析的文件另存一份 ``*.corrupt-<时间>``，不删除原文件。"""
    path = Path(path)
    if not path.is_file():
        return None
    target = path.with_name("%s.corrupt-%s" % (path.name, _timestamp(now)))
    counter = 2
    while target.exists():
        target = path.with_name("%s.corrupt-%s_%d" % (
            path.name, _timestamp(now), counter))
        counter += 1
    try:
        shutil.copy2(str(path), str(target))
    except OSError as exc:
        raise DataFileError("保存损坏文件副本失败：%s" % exc)
    return target


def restore_backup(backup_path, target_path, backup_current=True):
    """把备份文件原子恢复到目标路径。"""
    backup_path = Path(backup_path)
    target_path = Path(target_path)
    data = load_json_strict(backup_path)
    if backup_current and target_path.exists():
        backup_file(target_path, reason="pre_restore", force=True)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = target_path.with_name(target_path.name + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            _fsync_file(f)
        os.replace(str(tmp), str(target_path))
    except OSError as exc:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise DataFileError("恢复备份失败：%s" % exc)
    return target_path


# ---------------------------------------------------------------- 宏与命令

_MACRO_EVENT_TYPES = {"move", "click", "scroll", "key", "text"}


def _require_dict(value, where):
    if not isinstance(value, dict):
        raise ValidationError("%s 必须是对象" % where)
    return value


def _require_str(value, where, default=None):
    if value is None and default is not None:
        return default
    if not isinstance(value, str):
        raise ValidationError("%s 必须是字符串" % where)
    return value


def _require_int(value, where, default=None, minimum=None):
    if value is None and default is not None:
        return default
    if isinstance(value, bool):
        raise ValidationError("%s 必须是整数" % where)
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValidationError("%s 必须是整数" % where)
    if isinstance(value, float) and not value.is_integer():
        raise ValidationError("%s 必须是整数" % where)
    if minimum is not None and number < minimum:
        raise ValidationError("%s 不能小于 %d" % (where, minimum))
    return number


def _validate_events(events, where):
    if not isinstance(events, list):
        raise ValidationError("%s 必须是数组" % where)
    for i, ev in enumerate(events):
        ep = "%s[%d]" % (where, i)
        _require_dict(ev, ep)
        if ev.get("type") not in _MACRO_EVENT_TYPES:
            raise ValidationError("%s.type 不是支持的录制事件类型" % ep)
        if "t" in ev and not isinstance(ev["t"], (int, float)):
            raise ValidationError("%s.t 必须是数字" % ep)


def _migrate_command_templates(commands_list, where, templates_dir, warnings,
                               copy_external=True):
    """改写命令树中的模板引用，返回是否有改动。"""
    changed = False
    if not isinstance(commands_list, list):
        return changed
    for index, cmd in enumerate(commands_list):
        if not isinstance(cmd, dict):
            continue
        node = "%s[%d]" % (where, index)
        if cmd.get("type") in ("image", "if"):
            old = cmd.get("image", "")
            if str(old or "").strip():
                ref, status = template_store.normalize_reference(
                    old, templates_dir, copy_external=copy_external)
                if ref and ref != old:
                    cmd["image"] = ref
                    changed = True
                if status == "missing":
                    warnings.append("%s：模板缺失或无法迁入（%s）" % (node, old))
        if cmd.get("type") in ("loop", "while"):
            changed |= _migrate_command_templates(
                cmd.get("children", []), node + ".children", templates_dir,
                warnings, copy_external)
        elif cmd.get("type") in ("if", "if_expr"):
            changed |= _migrate_command_templates(
                cmd.get("then", []), node + ".then", templates_dir,
                warnings, copy_external)
            changed |= _migrate_command_templates(
                cmd.get("else", []), node + ".else", templates_dir,
                warnings, copy_external)
    return changed


def _normalize_params(raw_params, where):
    """校验脚本参数声明，返回规范化列表。"""
    from . import expressions
    if raw_params is None:
        return []
    if not isinstance(raw_params, list):
        raise ValidationError("%s 必须是数组" % where)
    result = []
    seen = set()
    for index, item in enumerate(raw_params):
        path = "%s[%d]" % (where, index)
        _require_dict(item, path)
        name = item.get("name")
        try:
            expressions.validate_variable_name(name)
        except expressions.ExpressionError as exc:
            raise ValidationError("%s.name %s" % (path, exc))
        if name in seen:
            raise ValidationError("%s.name 重复：%s" % (path, name))
        seen.add(name)
        type_name = item.get("type", "str")
        if type_name not in expressions.PARAM_TYPES:
            raise ValidationError("%s.type 只能是 str / int / float / bool" % path)
        required = item.get("required", False)
        if not isinstance(required, bool):
            raise ValidationError("%s.required 必须是布尔值" % path)
        sensitive = item.get("sensitive", False)
        if not isinstance(sensitive, bool):
            raise ValidationError("%s.sensitive 必须是布尔值" % path)
        description = _require_str(item.get("description"), path + ".description", default="")
        default = item.get("default")
        if default is not None:
            try:
                default = expressions.coerce_param(default, type_name, name)
            except expressions.ExpressionError as exc:
                raise ValidationError("%s.default %s" % (path, exc))
            # 写回按类型规范化后的值
            default = default
        result.append({
            "name": name,
            "type": type_name,
            "default": default,
            "required": required,
            "sensitive": sensitive,
            "description": description,
        })
    return result


def normalize_macro_dict(item, where="macro", templates_dir=None, warnings=None,
                         copy_external=True):
    """校验并规范化单条宏/脚本，返回新字典；不修改传入对象。"""
    warnings = warnings if warnings is not None else []
    data = copy.deepcopy(_require_dict(item, where))
    macro_id = data.get("id") or uuid.uuid4().hex[:12]
    if not isinstance(macro_id, str):
        raise ValidationError("%s.id 必须是字符串" % where)
    name = _require_str(data.get("name"), where + ".name", default="未命名")
    created = _require_str(data.get("created"), where + ".created", default="")
    duration = _require_int(data.get("duration"), where + ".duration",
                            default=0, minimum=0)
    events = data.get("events", [])
    if events is None:
        events = []
    _validate_events(events, where + ".events")
    commands_list = data.get("commands", [])
    if commands_list is None:
        commands_list = []
    if not isinstance(commands_list, list):
        raise ValidationError("%s.commands 必须是数组" % where)
    _migrate_command_templates(
        commands_list, where + ".commands", templates_dir, warnings,
        copy_external=copy_external)
    from . import commands as command_utils
    cmd_errors, cmd_warnings = command_utils.validate_command_tree(
        commands_list, prefix=where + ".commands", runtime=False)
    if cmd_errors:
        raise ValidationError("；".join(cmd_errors))
    warnings.extend(cmd_warnings)

    kind = data.get("kind") or "record"
    if kind not in ("record", "script"):
        raise ValidationError("%s.kind 只能是 record 或 script" % where)
    if commands_list:
        kind = "script"
    elif kind == "script":
        # 允许空脚本
        commands_list = []
    window_title = _require_str(data.get("window_title"), where + ".window_title",
                                default="")
    window_x = _require_int(data.get("window_x"), where + ".window_x", default=0)
    window_y = _require_int(data.get("window_y"), where + ".window_y", default=0)
    anchor_valid = data.get("window_anchor_valid", True)
    if not isinstance(anchor_valid, bool):
        raise ValidationError("%s.window_anchor_valid 必须是布尔值" % where)
    group = _require_str(data.get("group"), where + ".group", default="")
    if "\n" in group or "\r" in group:
        raise ValidationError("%s.group 不能包含换行" % where)
    description = _require_str(data.get("description"), where + ".description",
                               default="")
    params = _normalize_params(data.get("params"), where + ".params")

    normalized = {
        "id": macro_id,
        "name": name,
        "created": created,
        "duration": duration,
        "events": events,
        "commands": commands_list,
        "kind": kind,
        "group": group,
        "description": description,
        "params": params,
        "window_title": window_title,
        "window_x": window_x,
        "window_y": window_y,
        "window_anchor_valid": anchor_valid,
    }
    return normalized


def migrate_macros_document(raw, templates_dir=None, warnings=None):
    """把 v1 / 无版本宏文档迁移为 v2，返回新文档。"""
    warnings = warnings if warnings is not None else []
    if isinstance(raw, list):
        raw = {"macros": raw}
    _require_dict(raw, "macros.json")
    version = raw.get("schema_version", 1)
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise ValidationError("macros.json.schema_version 非法")
    if version > SCHEMA_VERSION:
        raise DataFileError(
            "宏数据版本 v%d 高于当前支持版本 v%d，请升级连点器后再打开"
            % (version, SCHEMA_VERSION))
    macros_raw = raw.get("macros", [])
    if not isinstance(macros_raw, list):
        raise ValidationError("macros.json.macros 必须是数组")
    macros = []
    for i, item in enumerate(macros_raw):
        macros.append(normalize_macro_dict(
            item, "macros[%d]" % i, templates_dir=templates_dir, warnings=warnings))
    return {"schema_version": SCHEMA_VERSION, "macros": macros}


def load_macros_file(path=None, auto_migrate=True):
    """读取 macros.json，返回 ``(document, warnings)``。

    旧版文件先备份再写回 v2；损坏文件抛 DataFileError，不会用空数据覆盖。
    """
    path = Path(path) if path is not None else config.MACROS_FILE
    if not path.exists():
        return {"schema_version": SCHEMA_VERSION, "macros": []}, []
    raw = load_json_strict(path)
    needs_migration = not isinstance(raw, dict) or raw.get("schema_version") != SCHEMA_VERSION
    warnings = []
    doc = migrate_macros_document(raw, templates_dir=config.TEMPLATES_DIR,
                                  warnings=warnings)
    if needs_migration and auto_migrate:
        backup_file(path, reason="migrate", force=True)
        atomic_write_json(path, doc)
    return doc, warnings


def save_macros_document(doc, path=None, backup=True, reason="save",
                         force_backup=False):
    path = Path(path) if path is not None else config.MACROS_FILE
    doc = dict(doc)
    doc["schema_version"] = SCHEMA_VERSION
    atomic_write_json(path, doc, backup=backup, reason=reason,
                      force_backup=force_backup,
                      min_backup_interval=0.0 if force_backup else 600.0)


def reset_macros_file(path=None):
    path = Path(path) if path is not None else config.MACROS_FILE
    doc = {"schema_version": SCHEMA_VERSION, "macros": []}
    atomic_write_json(path, doc)
    return doc


# ---------------------------------------------------------------- 设置

def _validate_settings_data(raw):
    _require_dict(raw, "settings.json")
    version = raw.get("schema_version", 1)
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ValidationError("settings.json.schema_version 非法")
    if version > SCHEMA_VERSION:
        raise DataFileError(
            "设置数据版本 v%d 高于当前支持版本 v%d" % (version, SCHEMA_VERSION))
    checks = {
        "click_button": lambda v: v in ("left", "middle", "right"),
        "frequency": lambda v: isinstance(v, str),
        "hotkey": lambda v: isinstance(v, str) and bool(v.strip()),
        "stop_hotkey": lambda v: isinstance(v, str) and bool(v.strip()),
        "record_moves": lambda v: isinstance(v, bool),
        "record_keys": lambda v: isinstance(v, bool),
        "always_on_top": lambda v: isinstance(v, bool),
        "min_to_tray": lambda v: isinstance(v, bool),
        "bind_window": lambda v: isinstance(v, bool),
        "window_require_foreground": lambda v: isinstance(v, bool),
        "click_limit": lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 0,
        "click_delay": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0,
        "click_jitter": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 90,
        "click_hold": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 10,
        "playback_speed": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and 0.5 <= v <= 2.0,
        "failure_policy": lambda v: v in ("stop", "continue", "retry"),
        "retry_count": lambda v: isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 10,
        "retry_delay": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 60,
        "window_title": lambda v: isinstance(v, str),
        "max_steps": lambda v: isinstance(v, int) and not isinstance(v, bool) and 100 <= v <= 10000000,
        "max_while_iterations": lambda v: isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 10000000,
        "max_call_depth": lambda v: isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 100,
        "process_output_limit": lambda v: isinstance(v, int) and not isinstance(v, bool) and 1024 <= v <= 10000000,
    }
    for key, check in checks.items():
        if key in raw and not check(raw[key]):
            raise ValidationError("settings.json.%s 取值非法：%r" % (key, raw[key]))
    return version


def load_settings(path=None, auto_migrate=True):
    path = Path(path) if path is not None else config.SETTINGS_FILE
    if not path.exists():
        return copy.deepcopy(config.DEFAULT_SETTINGS)
    raw = load_json_strict(path)
    version = _validate_settings_data(raw)
    if version != SCHEMA_VERSION and auto_migrate:
        backup_file(path, reason="migrate", force=True)
        migrated = dict(raw)
        migrated["schema_version"] = SCHEMA_VERSION
        atomic_write_json(path, migrated)
    settings = copy.deepcopy(config.DEFAULT_SETTINGS)
    settings.update(raw)
    settings["schema_version"] = SCHEMA_VERSION
    return settings


def save_settings(settings, path=None):
    path = Path(path) if path is not None else config.SETTINGS_FILE
    data = dict(settings)
    data["schema_version"] = SCHEMA_VERSION
    _validate_settings_data(data)
    atomic_write_json(path, data, backup=True, reason="settings",
                      min_backup_interval=600.0)
    return data


def reset_settings_file(path=None):
    path = Path(path) if path is not None else config.SETTINGS_FILE
    data = copy.deepcopy(config.DEFAULT_SETTINGS)
    atomic_write_json(path, data)
    return data


# ---------------------------------------------------------------- 调试状态

def _debug_default():
    return {"schema_version": 1, "breakpoints": {}}


def load_debug_state():
    """断点等本地调试状态；损坏时保留副本并返回空状态与告警。"""
    path = config.DEBUG_STATE_FILE
    if not path.exists():
        return _debug_default(), None
    try:
        raw = load_json_strict(path)
        if not isinstance(raw, dict) or not isinstance(raw.get("breakpoints", {}), dict):
            raise ValidationError("debug_state.json 结构非法")
        state = _debug_default()
        state["breakpoints"] = raw.get("breakpoints", {})
        return state, None
    except DataFileError as exc:
        try:
            quarantine_file(path)
        except DataFileError:
            pass
        return _debug_default(), "调试状态文件已损坏，已重置：%s" % exc


def save_debug_state(state):
    data = dict(state or {})
    data["schema_version"] = 1
    data.setdefault("breakpoints", {})
    atomic_write_json(config.DEBUG_STATE_FILE, data, backup=False)
    return data


def get_breakpoints(state, macro_id):
    raw = state.get("breakpoints", {}).get(str(macro_id), [])
    result = set()
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, list):
                try:
                    result.add(tuple(item))
                except TypeError:
                    pass
    return result


def set_breakpoints(state, macro_id, paths):
    state.setdefault("breakpoints", {})[str(macro_id)] = [
        list(path) for path in sorted(paths, key=lambda p: (len(p), p))
    ]
    return state