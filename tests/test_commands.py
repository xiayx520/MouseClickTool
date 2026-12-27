"""命令树操作、校验、描述脱敏、录制转脚本和连点频率换算测试。"""

import math

import pytest

from app import commands
from app.engine import interval_from_settings


def _sample_tree():
    return [
        {"type": "move", "x": 1, "y": 2},
        {"type": "loop", "times": 2, "children": [
            {"type": "click", "x": 3, "y": 4, "button": "left"},
            {"type": "if", "image": "templates/a.png", "threshold": 0.9,
             "region": "", "then": [
                 {"type": "text", "text": "hello"},
             ], "else": []},
        ]},
    ]


def test_new_command_defaults_and_containers():
    move = commands.new_command("move")
    assert move == {"type": "move", "x": 0, "y": 0}
    loop = commands.new_command("loop")
    assert loop["times"] == 3 and loop["children"] == []
    cond = commands.new_command("if")
    assert cond["then"] == [] and cond["else"] == [] and cond["image"] == ""
    image = commands.new_command("image")
    assert image["action"] == "click" and image["timeout"] == 0.0


def test_tree_navigation_walk_resolve_and_edit():
    tree = _sample_tree()
    assert commands.count_commands(tree) == 5
    paths = [path for path, _cmd, _depth in commands.flat_walk(tree)]
    assert paths == [(0,), (1,), (1, "children", 0), (1, "children", 1),
                     (1, "children", 1, "then", 0)]
    depths = [depth for _p, _c, depth in commands.flat_walk(tree)]
    assert depths == [0, 0, 1, 1, 2]

    branches = dict(commands.container_branches(tree))
    assert "最外层" in branches
    labels = [label for label, _path in commands.container_branches(tree)]
    assert any("循环" in label for label in labels)
    assert any("成立时" in label for label in labels)
    assert any("不成立时" in label for label in labels)

    then_list = commands.list_at(tree, (1, "children", 1, "then"))
    assert then_list[0]["text"] == "hello"
    parent, idx, node = commands.resolve(tree, (1, "children", 1, "then", 0))
    assert parent is then_list and idx == 0 and node["type"] == "text"
    assert commands.resolve(tree, ()) == (None, -1, None)
    assert commands.resolve(tree, (99,)) == (None, -1, None)

    commands.add_command(tree, (1, "children"), {"type": "wait", "seconds": 1})
    assert commands.count_commands(tree) == 6
    assert commands.replace_command(tree, (0,), {"type": "move", "x": 9, "y": 8})
    assert tree[0]["x"] == 9
    assert commands.delete_command(tree, (1, "children", 2))
    assert commands.count_commands(tree) == 5
    assert commands.delete_command(tree, (50,)) is False
    assert commands.replace_command(tree, (50,), {}) is False


def test_move_command_swaps_and_bounds():
    tree = _sample_tree()
    new_path = commands.move_command(tree, (1, "children", 0), 1)
    assert new_path == (1, "children", 1)
    assert tree[1]["children"][1]["type"] == "click"
    assert commands.move_command(tree, (1, "children", 1), 1) is None
    assert commands.move_command(tree, (1, "children", 0), -1) is None
    assert commands.move_command(tree, (99,), 1) is None


def test_validation_errors_include_json_paths():
    errors, _warnings = commands.validate_command_tree([
        {"type": "move", "x": "abc", "y": 1},
        {"type": "unknown"},
        {"type": "loop", "times": -1, "children": [
            {"type": "wait", "seconds": float("nan")},
        ]},
        {"type": "if", "image": "C:/tmp/a.png", "threshold": 1.5,
         "region": "5,5,1,1", "then": "bad", "else": "bad"},
    ])
    joined = "\n".join(errors)
    assert "commands[0]" in joined and "字段 x 必须是整数" in joined
    assert "commands[1]" in joined and "未知命令类型" in joined
    assert "commands[2]" in joined and "不能小于 0" in joined
    assert "commands[2].children[0]" in joined and "有限数字" in joined
    assert "commands[3]" in joined and "不能是绝对路径" in joined
    assert "不能大于 1" in joined
    assert "搜索区域" in joined and "then" in joined and "else" in joined
    errors2, _ = commands.validate_command_tree("not-a-list")
    assert "命令列表必须是数组" in errors2[0]


def test_validation_runtime_vs_static_and_valid_tree():
    cmd_empty = {"type": "image", "image": "", "region": "", "threshold": 0.9,
                 "action": "click", "button": "left", "offset_x": 0,
                 "offset_y": 0, "timeout": 0.0}
    errors, warnings = commands.validate_command(cmd_empty, runtime=False)
    assert errors == [] and any("模板" in w for w in warnings)
    errors, _ = commands.validate_command(cmd_empty, runtime=True)
    assert errors and "模板" in errors[0]

    cmd_run = {"type": "run", "path": "", "args": ""}
    errors, warnings = commands.validate_command(cmd_run, runtime=False)
    assert errors == [] and "程序" in warnings[0]
    errors, _ = commands.validate_command(cmd_run, runtime=True)
    assert errors

    cmd_key = {"type": "key", "combo": ""}
    assert commands.validate_command(cmd_key, runtime=False)[0] == []
    assert commands.validate_command(cmd_key, runtime=True)[0]

    errors, warnings = commands.validate_command_tree(_sample_tree())
    assert errors == []
    errors, _ = commands.validate_command_tree(_sample_tree(), runtime=True)
    assert errors == []
    bad_cmd, _ = commands.validate_command({"type": "click", "x": True, "y": 0,
                                            "button": "weird"})
    assert "字段 x 必须是整数" in bad_cmd and "鼠标键取值无效" in bad_cmd
    bad_scroll, _ = commands.validate_command({"type": "scroll", "x": 0, "y": 0,
                                               "dx": "a", "dy": 0})
    assert "字段 dx 必须是整数" in bad_scroll
    bad_text, _ = commands.validate_command({"type": "text", "text": 123})
    assert "字段 text 必须是字符串" in bad_text
    bad_run, _ = commands.validate_command({"type": "run", "path": 1, "args": 2})
    assert len(bad_run) == 2
    bad_children, _ = commands.validate_command({"type": "loop", "times": 1,
                                                 "children": "x"})
    assert "children" in bad_children[0]
    bad_reg, _ = commands.validate_command({"type": "image", "image": "templates/a.png",
                                            "region": "bad", "threshold": 0.9,
                                            "action": "bad", "button": "bad",
                                            "offset_x": 0, "offset_y": 0,
                                            "timeout": 0})
    assert len(bad_reg) >= 3  # 区域 / 动作 / 按钮
    assert commands.validate_command({"type": "image", "image": "templates/a.png",
                                      "threshold": 0.9, "timeout": 0},
                                     runtime=True)[0] == []


def test_describe_and_log_summary_redact_sensitive_text():
    text_cmd = {"type": "text", "text": "password-12345"}
    assert "password-12345" in commands.describe(text_cmd)
    summary = commands.log_summary(text_cmd)
    assert "password-12345" not in summary
    assert "14 个字符" in summary

    run_cmd = {"type": "run", "path": r"C:\Tools\app.exe", "args": "--token secret"}
    run_summary = commands.log_summary(run_cmd)
    assert "app.exe" in run_summary and "secret" not in run_summary
    assert "参数" in run_summary

    image = {"type": "image", "image": "templates/btn.png", "region": "1,2,3,4",
             "threshold": 0.88, "action": "move"}
    assert "btn.png" in commands.describe(image)
    assert "移动到" in commands.describe(image)
    assert "btn.png" in commands.describe({"type": "if", "image": "x/btn.png",
                                           "region": "1,2,3,4"})
    assert "循环 3 次" in commands.describe({"type": "loop", "times": 3,
                                              "children": [1, 2]})
    assert "无限循环" in commands.describe({"type": "loop", "times": 0})
    assert "整屏" not in commands.describe(image)
    assert commands.describe({"type": "key", "combo": "ctrl+s"}) == "按下按键 [ctrl+s]"
    assert commands.describe({"type": "wait", "seconds": 1.5}) == "等待 1.5 秒"
    assert "滚动" in commands.describe({"type": "scroll", "x": 1, "y": 2, "dy": -3})
    assert commands.describe({"type": "move", "x": 1, "y": 2}) == "移动到 (1, 2)"
    assert commands.describe({"type": "click", "x": 1, "y": 2, "button": "right"}) \
        == "在 (1, 2) 右键单击"
    assert commands.log_summary({"type": "run", "path": "", "args": ""}).endswith("未选择」")


def test_events_to_commands_merges_text_and_waits():
    events = [
        {"type": "key", "t": 0, "key_type": "char", "char": "a", "pressed": True},
        {"type": "key", "t": 10, "key_type": "char", "char": "b", "pressed": True},
        {"type": "key", "t": 20, "key_type": "char", "char": "c", "pressed": True},
        {"type": "click", "t": 500, "x": 10, "y": 20, "button": "left", "pressed": True},
        {"type": "click", "t": 550, "x": 12, "y": 22, "button": "left", "pressed": False},
    ]
    result = commands.events_to_commands(events)
    assert result[0] == {"type": "text", "text": "abc"}
    assert result[1] == {"type": "wait", "seconds": 0.48}
    assert result[2] == {"type": "click", "x": 10, "y": 20, "button": "left"}


def test_events_to_commands_modifiers_click_pairing_and_scroll():
    events = [
        {"type": "key", "t": 0, "key_type": "special", "name": "ctrl_l", "pressed": True},
        {"type": "key", "t": 1, "key_type": "char", "char": "s", "pressed": True},
        {"type": "key", "t": 2, "key_type": "special", "name": "ctrl_l", "pressed": False},
        {"type": "key", "t": 3, "key_type": "special", "name": "shift_l", "pressed": True},
        {"type": "key", "t": 4, "key_type": "special", "name": "enter", "pressed": True},
        {"type": "key", "t": 5, "key_type": "special", "name": "shift_l", "pressed": False},
        # 只有松开事件的鼠标点击仍应保留
        {"type": "click", "t": 6, "x": 99, "y": 88, "button": "right", "pressed": False},
        {"type": "scroll", "t": 7, "x": 5, "y": 6, "dx": 1, "dy": -2},
        {"type": "key", "t": 8, "key_type": "char", "char": "x", "pressed": False},
        {"type": "key", "t": 9, "key_type": "weird", "pressed": True},
    ]
    result = commands.events_to_commands(events)
    assert {"type": "key", "combo": "ctrl+s"} in result
    assert {"type": "key", "combo": "shift+enter"} in result
    assert {"type": "click", "x": 99, "y": 88, "button": "right"} in result
    assert {"type": "scroll", "x": 5, "y": 6, "dx": 1, "dy": -2} in result
    assert result[-1]["type"] == "scroll"


def test_events_to_commands_moves_thinning_and_pending_flush():
    events = [
        {"type": "move", "t": 0, "x": 0, "y": 0},
        {"type": "move", "t": 5, "x": 1, "y": 1},
        {"type": "move", "t": 10, "x": 3, "y": 2},
        {"type": "move", "t": 12, "x": 5, "y": 3},
        {"type": "click", "t": 20, "x": 5, "y": 3, "button": "left", "pressed": True},
        {"type": "click", "t": 30, "x": 5, "y": 3, "button": "left", "pressed": False},
    ]
    assert all(c["type"] != "move" for c in commands.events_to_commands(events))
    kept = commands.events_to_commands(events, keep_moves=True)
    moves = [c for c in kept if c["type"] == "move"]
    assert moves[0] == {"type": "move", "x": 0, "y": 0}
    # 动作前被抽稀的最后一个点应补写，保证点击前位置完整
    assert {"type": "move", "x": 5, "y": 3} in moves
    assert len(moves) < 6

    long_moves = [{"type": "move", "t": i, "x": i, "y": i} for i in range(0, 3000)]
    thinned = commands._thin_moves([
        {"type": "move", "x": i, "y": i} for i in range(1600)
    ] + [{"type": "click", "x": 1, "y": 1, "button": "left"}])
    move_count = sum(1 for c in thinned if c["type"] == "move")
    assert move_count <= commands.MAX_MOVE_COMMANDS + 1
    assert any(c["type"] == "click" for c in thinned)
    assert len(commands.events_to_commands(long_moves, keep_moves=True)) <= 1502


def test_interval_from_settings():
    assert interval_from_settings("1次/秒", "x", "秒/次") == 1.0
    assert interval_from_settings("10次/秒", "x", "秒/次") == 0.1
    assert interval_from_settings("100次/秒", "x", "秒/次") == 0.01
    assert interval_from_settings("自定义", "0.25", "秒/次") == 0.25
    assert interval_from_settings("自定义", "4", "次/秒") == 0.25
    assert interval_from_settings("自定义", "abc", "秒/次") == 1.0
    assert interval_from_settings("自定义", "-2", "秒/次") == 1.0
    assert interval_from_settings("自定义", "0", "次/秒") == 1.0
    assert math.isclose(interval_from_settings("自定义", "3", "次/秒"), 1 / 3)