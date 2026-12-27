"""pynput 按键映射与组合键解析。"""

from pynput import keyboard, mouse

BUTTONS = {
    "left": mouse.Button.left,
    "right": mouse.Button.right,
    "middle": mouse.Button.middle,
}

BUTTON_LABELS = {"left": "左键", "middle": "中键", "right": "右键"}

MODIFIER_KEYS = {
    "ctrl": keyboard.Key.ctrl, "ctrl_l": keyboard.Key.ctrl_l,
    "ctrl_r": keyboard.Key.ctrl_r, "shift": keyboard.Key.shift,
    "shift_l": keyboard.Key.shift_l, "shift_r": keyboard.Key.shift_r,
    "alt": keyboard.Key.alt, "alt_l": keyboard.Key.alt_l,
    "alt_r": keyboard.Key.alt_r, "alt_gr": keyboard.Key.alt_gr,
    "win": keyboard.Key.cmd, "cmd": keyboard.Key.cmd,
    "cmd_l": keyboard.Key.cmd_l, "cmd_r": keyboard.Key.cmd_r,
}

SPECIAL_KEYS = {
    "enter": keyboard.Key.enter, "tab": keyboard.Key.tab,
    "space": keyboard.Key.space, "esc": keyboard.Key.esc,
    "backspace": keyboard.Key.backspace, "delete": keyboard.Key.delete,
    "home": keyboard.Key.home, "end": keyboard.Key.end,
    "page_up": keyboard.Key.page_up, "page_down": keyboard.Key.page_down,
    "up": keyboard.Key.up, "down": keyboard.Key.down,
    "left": keyboard.Key.left, "right": keyboard.Key.right,
    "insert": keyboard.Key.insert, "caps_lock": keyboard.Key.caps_lock,
    "print_screen": keyboard.Key.print_screen, "pause": keyboard.Key.pause,
}
for _i in range(1, 13):
    SPECIAL_KEYS["f%d" % _i] = getattr(keyboard.Key, "f%d" % _i)

KEY_ALIASES = {"escape": "esc", "return": "enter", "pgup": "page_up",
               "pgdn": "page_down", "del": "delete", "windows": "win", "super": "win"}


def serialize_key(key):
    """把 pynput 按键转成可存储的字典。"""
    if isinstance(key, keyboard.Key):
        return {"key_type": "special", "name": key.name}
    char = getattr(key, "char", None)
    if char:
        return {"key_type": "char", "char": char}
    vk = getattr(key, "vk", None)
    if vk is not None:
        return {"key_type": "vk", "vk": int(vk)}
    return None


def key_from_event(ev):
    """把录制/存储的按键字典还原为 pynput 可用的按键对象。"""
    ktype = ev.get("key_type")
    if ktype == "special":
        return SPECIAL_KEYS.get(ev.get("name"), None)
    if ktype == "char":
        return ev.get("char")
    if ktype == "vk":
        vk = ev.get("vk")
        return keyboard.KeyCode.from_vk(int(vk)) if vk is not None else None
    return None


def parse_combo(text):
    """把 'ctrl+shift+s' 解析为 ([修饰键对象], 主键对象或字符)。"""
    raw = [p.strip() for p in str(text).split("+") if p.strip()]
    if not raw:
        return [], None
    modifiers = []
    for p in raw[:-1]:
        p = KEY_ALIASES.get(p.lower(), p.lower())
        if p in MODIFIER_KEYS:
            modifiers.append(MODIFIER_KEYS[p])
    main_raw = raw[-1]
    main = KEY_ALIASES.get(main_raw.lower(), main_raw.lower())
    if main in SPECIAL_KEYS:
        main_key = SPECIAL_KEYS[main]
    elif len(main_raw) == 1:
        main_key = main_raw
    else:
        main_key = main
    return modifiers, main_key