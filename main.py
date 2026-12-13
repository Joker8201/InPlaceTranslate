from __future__ import annotations

import math
import os
import sys
import threading
import time
from typing import Optional


def _safe_log(msg: str) -> None:
    if sys.stdout is not None:
        try:
            print(msg, flush=True)
        except Exception:
            pass

import pystray
from PIL import Image, ImageDraw
from pynput import keyboard, mouse

from config import CONFIG_PATH, DICT_DB_PATH, AppConfig, load_config, save_config
from dict_builder import build_offline_dict
from ocr_locator import WindowsOcrLocator
from overlay import HotkeyDialogSpec, InPlaceOverlayApp, OverlaySpec
from translator import HybridTranslator
from win_utils import (
    enable_dpi_awareness,
    get_foreground_process_name,
    grab_selected_text_via_copy,
    is_autostart_enabled,
    set_autostart,
)


# 常见按键别名归一化表（支持单键、组合键与鼠标侧键）
_KEY_ALIASES: dict[str, str] = {
    "alt": "alt",
    "alt_l": "alt",
    "alt_r": "alt",
    "alt_gr": "alt",
    "lalt": "alt",
    "ralt": "alt",
    "ctrl": "ctrl",
    "control": "ctrl",
    "ctrl_l": "ctrl",
    "ctrl_r": "ctrl",
    "lctrl": "ctrl",
    "rctrl": "ctrl",
    "shift": "shift",
    "shift_l": "shift",
    "shift_r": "shift",
    "lshift": "shift",
    "rshift": "shift",
    "win": "cmd",
    "cmd": "cmd",
    "cmd_l": "cmd",
    "cmd_r": "cmd",
    "super": "cmd",
    "capslock": "caps_lock",
    "caps": "caps_lock",
    "caps_lock": "caps_lock",
    "esc": "esc",
    "escape": "esc",
    "tab": "tab",
    "space": "space",
    "mouse_x1": "mouse_x1",
    "x1": "mouse_x1",
    "mouse4": "mouse_x1",
    "mouse_x2": "mouse_x2",
    "x2": "mouse_x2",
    "mouse5": "mouse_x2",
    "mouse_middle": "mouse_middle",
    "middle": "mouse_middle",
}

HOVER_HOTKEY_PRESETS: list[tuple[str, str]] = [
    ("Alt", "alt"),
    ("Ctrl", "ctrl"),
    ("Shift", "shift"),
    ("Ctrl + Alt", "ctrl+alt"),
    ("Ctrl + Shift", "ctrl+shift"),
    ("CapsLock", "caps_lock"),
    ("F2", "f2"),
    ("鼠标侧键 1 (后退键)", "mouse_x1"),
    ("鼠标侧键 2 (前进键)", "mouse_x2"),
]


def parse_hotkey_spec(spec: str) -> set[str]:
    """将配置中的快捷键字符串解析为标准化键集合，例如 'Ctrl+Alt' -> {'ctrl', 'alt'}。"""
    tokens = [t.strip().lower() for t in (spec or "alt").split("+") if t.strip()]
    result: set[str] = set()
    for t in tokens:
        result.add(_KEY_ALIASES.get(t, t))
    return result or {"alt"}


def normalize_pynput_key(key: keyboard.Key | keyboard.KeyCode) -> Optional[str]:
    """将 pynput 键盘事件归一化为标准键名，优先使用 Windows VK 码避免 Ctrl 组合产生控制字符。"""
    if isinstance(key, keyboard.Key):
        name = (key.name or "").lower()
        return _KEY_ALIASES.get(name, name) or None

    if isinstance(key, keyboard.KeyCode):
        vk = getattr(key, "vk", None)
        if vk is not None:
            if 65 <= vk <= 90:  # A-Z
                return chr(vk).lower()
            if 48 <= vk <= 57:  # 0-9
                return chr(vk)
            if 112 <= vk <= 123:  # F1-F12
                return f"f{vk - 111}"
        ch = getattr(key, "char", None)
        if ch and ch.isprintable():
            return ch.lower()
    return None


def normalize_pynput_mouse_button(button: mouse.Button) -> Optional[str]:
    if button == mouse.Button.x1:
        return "mouse_x1"
    if button == mouse.Button.x2:
        return "mouse_x2"
    if button == mouse.Button.middle:
        return "mouse_middle"
    return None


_DISPLAY_KEY_LABELS: dict[str, str] = {
    "ctrl": "Ctrl",
    "alt": "Alt",
    "shift": "Shift",
    "cmd": "Win",
    "caps_lock": "CapsLock",
    "esc": "Esc",
    "tab": "Tab",
    "space": "Space",
    "mouse_x1": "鼠标侧键 1",
    "mouse_x2": "鼠标侧键 2",
    "mouse_middle": "鼠标中键",
}

_KEY_SORT_ORDER: dict[str, int] = {
    "ctrl": 0,
    "alt": 1,
    "shift": 2,
    "cmd": 3,
}


def format_hotkey_spec(keys: set[str]) -> tuple[str, str]:
    """将按键集合格式化为 (人类可读展示文本, 配置文件保存字符串)。"""
    ordered = sorted(keys, key=lambda k: (_KEY_SORT_ORDER.get(k, 10), k))
    raw_spec = "+".join(ordered)
    display_parts = [
        _DISPLAY_KEY_LABELS.get(k, k.upper() if len(k) <= 3 else k.capitalize())
        for k in ordered
    ]
    return " + ".join(display_parts), raw_spec


class InPlaceTranslateController:
    def __init__(self, config: AppConfig, overlay: InPlaceOverlayApp) -> None:
        self.config = config
        self.overlay = overlay
        self.translator = HybridTranslator(config)
        self.locator = WindowsOcrLocator(scale_factor=2)

        self.paused = False
        self._hover_required_keys: set[str] = parse_hotkey_spec(config.hover_hotkey)
        self._pressed_keys: set[str] = set()
        self._hover_hotkey_active = False
        self._active_mode: Optional[str] = None  # "hover" | "selection"
        self._trigger_seq = 0

        # GUI 快捷键录制状态
        self._recording_hotkey = False
        self._record_active_keys: set[str] = set()
        self._record_chord: set[str] = set()

        # 鼠标状态
        self._cursor_x = 0
        self._cursor_y = 0
        self._press_x = 0
        self._press_y = 0
        self._press_time = 0.0
        self._last_click_time = 0.0
        self._last_click_pos = (0, 0)

        self._hover_timer: Optional[threading.Timer] = None
        self._lock = threading.Lock()

        self._mouse_listener = mouse.Listener(
            on_move=self._on_mouse_move,
            on_click=self._on_mouse_click,
            on_scroll=self._on_mouse_scroll,
        )
        self._key_listener = keyboard.Listener(
            on_press=self._on_key_press,
            on_release=self._on_key_release,
        )

    def start(self) -> None:
        self._mouse_listener.start()
        self._key_listener.start()

    def stop(self) -> None:
        self._cancel_hover_timer()
        self._mouse_listener.stop()
        self._key_listener.stop()

    def _cancel_hover_timer(self) -> None:
        if self._hover_timer is not None:
            self._hover_timer.cancel()
            self._hover_timer = None

    def _hide_overlay(self) -> None:
        with self._lock:
            self._trigger_seq += 1
            self._active_mode = None
        self.overlay.hide()

    def _is_point_inside_overlay(self, x: int, y: int) -> bool:
        rect = self.overlay.current_rect
        if rect is None:
            return False
        margin = self.config.hide_margin_px
        x0, y0, x1, y1 = rect
        return (x0 - margin) <= x <= (x1 + margin) and (y0 - margin) <= y <= (y1 + margin)

    def update_hover_hotkey(self, spec: str) -> None:
        self.config.hover_hotkey = spec
        self._hover_required_keys = parse_hotkey_spec(spec)
        self._pressed_keys.clear()
        self._hover_hotkey_active = False
        self._cancel_hover_timer()
        if self._active_mode == "hover":
            self._hide_overlay()

    def start_hotkey_recording(self) -> None:
        self._hide_overlay()
        self._cancel_hover_timer()
        self._recording_hotkey = True
        self._record_active_keys.clear()
        self._record_chord.clear()

    def stop_hotkey_recording(self) -> None:
        self._recording_hotkey = False
        self._record_active_keys.clear()
        self._record_chord.clear()
        self._pressed_keys.clear()
        self._hover_hotkey_active = False

    def _record_key_down(self, norm_key: str) -> None:
        # 若此前所有键已全部松开，新按键开启新一轮组合录制
        if not self._record_active_keys:
            self._record_chord.clear()
        self._record_active_keys.add(norm_key)
        self._record_chord.add(norm_key)
        display_text, raw_spec = format_hotkey_spec(self._record_chord)
        self.overlay.update_recorded_hotkey(display_text, raw_spec)

    def _record_key_up(self, norm_key: str) -> None:
        self._record_active_keys.discard(norm_key)

    def _schedule_hover_lookup(self, x: int, y: int) -> None:
        self._cancel_hover_timer()
        if (
            self.paused
            or not self.config.enable_alt_hover_mode
            or not self._hover_hotkey_active
        ):
            return

        with self._lock:
            self._trigger_seq += 1
            seq = self._trigger_seq

        delay_sec = max(0.05, self.config.hover_delay_ms / 1000.0)
        timer = threading.Timer(delay_sec, self._run_hover_lookup, args=(seq, x, y))
        timer.daemon = True
        self._hover_timer = timer
        timer.start()

    def _run_hover_lookup(self, seq: int, x: int, y: int) -> None:
        if self.paused or not self._hover_hotkey_active:
            return
        with self._lock:
            if seq != self._trigger_seq:
                return

        try:
            target = self.locator.locate_word_at_cursor(x, y)
        except Exception:
            return

        if target is None:
            return

        # 阶段 1：毫秒级首帧立刻出字（命中 AI 缓存直接一步到位；否则先出离线词典零等待）
        instant_zh, is_final = self.translator.translate_instant(
            target.text, context=target.context
        )
        if instant_zh:
            with self._lock:
                if seq != self._trigger_seq or not self._hover_hotkey_active:
                    return
                self._active_mode = "hover"

            self.overlay.show(
                OverlaySpec(
                    text=instant_zh,
                    x=target.x,
                    y=target.y,
                    w=target.w,
                    h=target.h,
                    bg_hex=target.bg_hex,
                    fg_hex=target.fg_hex,
                    border_hex=target.border_hex,
                )
            )
            _safe_log(
                f"[hover:instant] '{target.text}' -> '{instant_zh}' @ ({target.x},{target.y},{target.w}x{target.h})"
            )

        if is_final:
            return

        # 阶段 2：后台静默请 AI 结合上下文精修，并自动写入永久缓存；若鼠标未移开则原地无感刷新
        refined_zh = self.translator.translate_online_refine(
            target.text, context=target.context
        )
        if not refined_zh or refined_zh == instant_zh:
            return

        with self._lock:
            if seq != self._trigger_seq or not self._hover_hotkey_active:
                return
            self._active_mode = "hover"

        self.overlay.show(
            OverlaySpec(
                text=refined_zh,
                x=target.x,
                y=target.y,
                w=target.w,
                h=target.h,
                bg_hex=target.bg_hex,
                fg_hex=target.fg_hex,
                border_hex=target.border_hex,
            )
        )
        _safe_log(
            f"[hover:ai] '{target.text}' -> '{refined_zh}' @ ({target.x},{target.y},{target.w}x{target.h})"
        )

    def _run_selection_lookup(
        self, seq: int, sx: int, sy: int, ex: int, ey: int
    ) -> None:
        # 终端窗口保护：不模拟 Ctrl+C 防止误杀正在运行的命令
        proc = get_foreground_process_name()
        if proc in self.config.terminal_processes:
            return

        # 稍等 35ms 让目标应用完成选区状态更新
        time.sleep(0.035)
        with self._lock:
            if seq != self._trigger_seq:
                return

        selected = grab_selected_text_via_copy()
        if not selected:
            return

        try:
            target = self.locator.locate_selection_box(sx, sy, ex, ey, selected)
        except Exception:
            return

        # 阶段 1：毫秒级首帧秒出
        instant_zh, is_final = self.translator.translate_instant(
            selected, context=target.context
        )
        if instant_zh:
            with self._lock:
                if seq != self._trigger_seq:
                    return
                self._active_mode = "selection"

            self.overlay.show(
                OverlaySpec(
                    text=instant_zh,
                    x=target.x,
                    y=target.y,
                    w=target.w,
                    h=target.h,
                    bg_hex=target.bg_hex,
                    fg_hex=target.fg_hex,
                    border_hex=target.border_hex,
                )
            )
            _safe_log(
                f"[selection:instant] '{selected}' -> '{instant_zh}' @ ({target.x},{target.y},{target.w}x{target.h})"
            )

        if is_final:
            return

        # 阶段 2：后台 AI 结合上下文精修并缓存；若选区未取消则原地无感刷新
        refined_zh = self.translator.translate_online_refine(
            selected, context=target.context
        )
        if not refined_zh or refined_zh == instant_zh:
            return

        with self._lock:
            if seq != self._trigger_seq:
                return
            self._active_mode = "selection"

        self.overlay.show(
            OverlaySpec(
                text=refined_zh,
                x=target.x,
                y=target.y,
                w=target.w,
                h=target.h,
                bg_hex=target.bg_hex,
                fg_hex=target.fg_hex,
                border_hex=target.border_hex,
            )
        )
        _safe_log(
            f"[selection:ai] '{selected}' -> '{refined_zh}' @ ({target.x},{target.y},{target.w}x{target.h})"
        )

    def _on_mouse_move(self, x: int, y: int) -> None:
        self._cursor_x = x
        self._cursor_y = y

        if self.overlay.is_visible:
            if not self._is_point_inside_overlay(x, y):
                self._hide_overlay()
                if self._hover_hotkey_active:
                    self._schedule_hover_lookup(x, y)
            return

        if (
            self._hover_hotkey_active
            and self.config.enable_alt_hover_mode
            and not self.paused
        ):
            self._schedule_hover_lookup(x, y)

    def _on_mouse_click(self, x: int, y: int, button: mouse.Button, pressed: bool) -> None:
        # 快捷键录制模式：允许录制鼠标侧键/中键，忽略左键右键以便点击弹窗按钮
        if self._recording_hotkey:
            mouse_key = normalize_pynput_mouse_button(button)
            if mouse_key:
                if pressed:
                    self._record_key_down(mouse_key)
                else:
                    self._record_key_up(mouse_key)
            return

        # 支持鼠标侧键 / 中键作为悬停快捷键
        mouse_key = normalize_pynput_mouse_button(button)
        if mouse_key and mouse_key in self._hover_required_keys:
            if pressed:
                self._pressed_keys.add(mouse_key)
                if (
                    not self._hover_hotkey_active
                    and self._hover_required_keys.issubset(self._pressed_keys)
                ):
                    self._hover_hotkey_active = True
                    if not self.paused and self.config.enable_alt_hover_mode:
                        self._schedule_hover_lookup(x, y)
            else:
                self._pressed_keys.discard(mouse_key)
                if self._hover_hotkey_active and not self._hover_required_keys.issubset(
                    self._pressed_keys
                ):
                    self._hover_hotkey_active = False
                    self._cancel_hover_timer()
                    if self._active_mode == "hover":
                        self._hide_overlay()
            return

        if button != mouse.Button.left:
            if pressed and self.overlay.is_visible:
                self._hide_overlay()
            return

        now = time.monotonic()
        if pressed:
            # 任何左键按下都先隐藏旧遮罩（包括点击空白处取消选中）
            if self.overlay.is_visible:
                self._hide_overlay()
            self._press_x = x
            self._press_y = y
            self._press_time = now
            return

        # 左键松手：判断是否为“拖选”或“双击选词”
        if self.paused or not self.config.enable_selection_mode:
            return

        drag_dist = math.hypot(x - self._press_x, y - self._press_y)
        is_double_click = (
            (now - self._last_click_time) <= 0.42
            and math.hypot(x - self._last_click_pos[0], y - self._last_click_pos[1]) <= 6
        )

        self._last_click_time = now
        self._last_click_pos = (x, y)

        if drag_dist >= 8.0 or is_double_click:
            with self._lock:
                self._trigger_seq += 1
                seq = self._trigger_seq
            sx = x - 24 if is_double_click else self._press_x
            ex = x + 24 if is_double_click else x
            threading.Thread(
                target=self._run_selection_lookup,
                args=(seq, sx, self._press_y, ex, y),
                daemon=True,
            ).start()

    def _on_mouse_scroll(self, x: int, y: int, dx: int, dy: int) -> None:
        if self.overlay.is_visible:
            self._hide_overlay()

    def _on_key_press(self, key: keyboard.Key | keyboard.KeyCode) -> None:
        norm = normalize_pynput_key(key)
        if self._recording_hotkey:
            if norm:
                self._record_key_down(norm)
            return

        if norm:
            self._pressed_keys.add(norm)
            if norm in self._hover_required_keys:
                if (
                    not self._hover_hotkey_active
                    and self._hover_required_keys.issubset(self._pressed_keys)
                ):
                    self._hover_hotkey_active = True
                    if not self.paused and self.config.enable_alt_hover_mode:
                        self._schedule_hover_lookup(self._cursor_x, self._cursor_y)
                return

        # 按其他非悬停触发键（打字、Esc 等）立刻隐藏遮罩
        if self.overlay.is_visible:
            self._hide_overlay()

    def _on_key_release(self, key: keyboard.Key | keyboard.KeyCode) -> None:
        norm = normalize_pynput_key(key)
        if self._recording_hotkey:
            if norm:
                self._record_key_up(norm)
            return

        if norm:
            self._pressed_keys.discard(norm)
            if self._hover_hotkey_active and not self._hover_required_keys.issubset(
                self._pressed_keys
            ):
                self._hover_hotkey_active = False
                self._cancel_hover_timer()
                if self._active_mode == "hover":
                    self._hide_overlay()


def _create_tray_icon_image(paused: bool = False) -> Image.Image:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    bg = (120, 120, 128, 255) if paused else (34, 197, 94, 255)
    draw.rounded_rectangle((4, 4, 60, 60), radius=14, fill=bg)
    # 简洁的 "T" 图标
    draw.rectangle((16, 18, 48, 25), fill=(255, 255, 255, 255))
    draw.rectangle((28, 25, 36, 48), fill=(255, 255, 255, 255))
    return img


def _ensure_dict_background() -> None:
    if DICT_DB_PATH.exists():
        return
    try:
        build_offline_dict(DICT_DB_PATH)
    except Exception as exc:
        print(f"[提示] 离线词典后台下载失败（将使用内置词库+在线兜底）: {exc}")


def main() -> None:
    enable_dpi_awareness()
    config = load_config()

    # 若离线词库不存在，后台静默下载构建（不阻塞启动）
    if not DICT_DB_PATH.exists():
        threading.Thread(target=_ensure_dict_background, daemon=True).start()

    overlay = InPlaceOverlayApp()
    controller = InPlaceTranslateController(config, overlay)
    controller.start()

    def on_toggle_pause(icon: pystray.Icon, item: pystray.MenuItem) -> None:
        controller.paused = not controller.paused
        if controller.paused:
            controller._hide_overlay()
        icon.icon = _create_tray_icon_image(controller.paused)

    def on_toggle_selection(icon: pystray.Icon, item: pystray.MenuItem) -> None:
        controller.config.enable_selection_mode = not controller.config.enable_selection_mode
        save_config(controller.config)

    def on_toggle_alt_hover(icon: pystray.Icon, item: pystray.MenuItem) -> None:
        controller.config.enable_alt_hover_mode = not controller.config.enable_alt_hover_mode
        save_config(controller.config)

    def on_toggle_prefer_ai(icon: pystray.Icon, item: pystray.MenuItem) -> None:
        controller.config.prefer_ai = not controller.config.prefer_ai
        save_config(controller.config)
        controller.translator.reload_config(controller.config)
        _safe_log(f"[配置] AI 优先模式已{'开启' if controller.config.prefer_ai else '关闭'}")

    def on_toggle_pos(icon: pystray.Icon, item: pystray.MenuItem) -> None:
        controller.config.show_part_of_speech = not controller.config.show_part_of_speech
        save_config(controller.config)
        controller.translator.reload_config(controller.config)
        _safe_log(f"[配置] 显示词性已{'开启' if controller.config.show_part_of_speech else '关闭'}")

    def on_reload_config(icon: pystray.Icon, item: pystray.MenuItem) -> None:
        new_cfg = load_config()
        controller.config = new_cfg
        controller.update_hover_hotkey(new_cfg.hover_hotkey)
        controller.translator.reload_config(new_cfg)
        _safe_log(
            f"[配置] 已热重载 config.json (hotkey={new_cfg.hover_hotkey}, prefer_ai={new_cfg.prefer_ai}, provider={new_cfg.llm_provider}, model={new_cfg.llm_model})"
        )

    def on_open_hotkey_dialog(icon: pystray.Icon, item: pystray.MenuItem) -> None:
        current_display, _ = format_hotkey_spec(
            parse_hotkey_spec(controller.config.hover_hotkey)
        )

        def _save_hotkey(new_spec: str) -> None:
            controller.update_hover_hotkey(new_spec)
            save_config(controller.config)
            _safe_log(f"[配置] 通过界面自定义悬停快捷键为: {new_spec}")

        controller.start_hotkey_recording()
        overlay.open_hotkey_dialog(
            HotkeyDialogSpec(
                current_hotkey=current_display,
                on_save=_save_hotkey,
                on_close=controller.stop_hotkey_recording,
            )
        )

    def make_hotkey_setter(hotkey_spec: str):
        def _setter(icon: pystray.Icon, item: pystray.MenuItem) -> None:
            controller.update_hover_hotkey(hotkey_spec)
            save_config(controller.config)
            _safe_log(f"[配置] 悬停触发快捷键已切换为: {hotkey_spec}")
        return _setter

    def make_hotkey_checker(hotkey_spec: str):
        target_set = parse_hotkey_spec(hotkey_spec)
        return lambda item: parse_hotkey_spec(controller.config.hover_hotkey) == target_set

    def on_clear_ai_cache(icon: pystray.Icon, item: pystray.MenuItem) -> None:
        removed = controller.translator.clear_ai_cache()
        _safe_log(f"[缓存] 已清理 {removed} 条 AI 本地缓存")

    def on_toggle_autostart(icon: pystray.Icon, item: pystray.MenuItem) -> None:
        target_state = not is_autostart_enabled()
        ok = set_autostart(target_state)
        if ok:
            _safe_log(f"[配置] 开机自动启动已{'开启' if target_state else '关闭'}")
        else:
            _safe_log("[配置] 修改开机自动启动失败")

    def on_open_config(icon: pystray.Icon, item: pystray.MenuItem) -> None:
        if not CONFIG_PATH.exists():
            save_config(controller.config)
        os.startfile(str(CONFIG_PATH))

    def on_quit(icon: pystray.Icon, item: pystray.MenuItem) -> None:
        controller.stop()
        icon.stop()
        overlay.quit()

    tray = pystray.Icon(
        "InPlaceTranslate",
        _create_tray_icon_image(False),
        "InPlaceTranslate - 原位无感翻译",
        menu=pystray.Menu(
            pystray.MenuItem(
                "暂停翻译",
                on_toggle_pause,
                checked=lambda item: controller.paused,
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "划词松手原位覆盖",
                on_toggle_selection,
                checked=lambda item: controller.config.enable_selection_mode,
            ),
            pystray.MenuItem(
                "快捷键 + 悬停原位覆盖",
                on_toggle_alt_hover,
                checked=lambda item: controller.config.enable_alt_hover_mode,
            ),
            pystray.MenuItem(
                "悬停触发快捷键",
                pystray.Menu(
                    pystray.MenuItem(
                        "自定义录制快捷键...",
                        on_open_hotkey_dialog,
                    ),
                    pystray.Menu.SEPARATOR,
                    *[
                        pystray.MenuItem(
                            label,
                            make_hotkey_setter(spec),
                            checked=make_hotkey_checker(spec),
                            radio=True,
                        )
                        for label, spec in HOVER_HOTKEY_PRESETS
                    ],
                ),
            ),
            pystray.MenuItem(
                "AI 优先模式 (永久缓存)",
                on_toggle_prefer_ai,
                checked=lambda item: controller.config.prefer_ai,
            ),
            pystray.MenuItem(
                "显示单词词性 (n./v./adj.)",
                on_toggle_pos,
                checked=lambda item: controller.config.show_part_of_speech,
            ),
            pystray.MenuItem(
                "开机自动启动",
                on_toggle_autostart,
                checked=lambda item: is_autostart_enabled(),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("打开配置文件 (config.json)", on_open_config),
            pystray.MenuItem("重新加载配置", on_reload_config),
            pystray.MenuItem("清理 AI 缓存", on_clear_ai_cache),
            pystray.MenuItem("退出", on_quit),
        ),
    )

    tray.run_detached()
    _safe_log("InPlaceTranslate 已启动（托盘图标在右下角）：")
    _safe_log("  1. 划词/双击松手 -> 原位覆盖译文，移开/点击/滚轮即恢复")
    _safe_log(f"  2. 按住 [{controller.config.hover_hotkey}] + 鼠标悬停生词 -> 原位覆盖译文，松开或移开即恢复")
    try:
        overlay.run_mainloop()
    finally:
        controller.stop()


if __name__ == "__main__":
    main()
