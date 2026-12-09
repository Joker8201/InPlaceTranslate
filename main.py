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
from overlay import InPlaceOverlayApp, OverlaySpec
from translator import HybridTranslator
from win_utils import (
    enable_dpi_awareness,
    get_foreground_process_name,
    grab_selected_text_via_copy,
)


class InPlaceTranslateController:
    def __init__(self, config: AppConfig, overlay: InPlaceOverlayApp) -> None:
        self.config = config
        self.overlay = overlay
        self.translator = HybridTranslator(config)
        self.locator = WindowsOcrLocator(scale_factor=2)

        self.paused = False
        self._alt_pressed = False
        self._active_mode: Optional[str] = None  # "hover" | "selection"
        self._trigger_seq = 0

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

    def _schedule_hover_lookup(self, x: int, y: int) -> None:
        self._cancel_hover_timer()
        if self.paused or not self.config.enable_alt_hover_mode or not self._alt_pressed:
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
        if self.paused or not self._alt_pressed:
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

        translated = self.translator.translate(target.text)
        if not translated:
            return

        with self._lock:
            if seq != self._trigger_seq or not self._alt_pressed:
                return
            self._active_mode = "hover"

        self.overlay.show(
            OverlaySpec(
                text=translated,
                x=target.x,
                y=target.y,
                w=target.w,
                h=target.h,
                bg_hex=target.bg_hex,
                fg_hex=target.fg_hex,
                border_hex=target.border_hex,
            )
        )
        _safe_log(f"[hover] '{target.text}' -> '{translated}' @ ({target.x},{target.y},{target.w}x{target.h})")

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

        translated = self.translator.translate(selected)
        if not translated:
            return

        with self._lock:
            if seq != self._trigger_seq:
                return

        try:
            target = self.locator.locate_selection_box(sx, sy, ex, ey, selected)
        except Exception:
            return

        with self._lock:
            if seq != self._trigger_seq:
                return
            self._active_mode = "selection"

        self.overlay.show(
            OverlaySpec(
                text=translated,
                x=target.x,
                y=target.y,
                w=target.w,
                h=target.h,
                bg_hex=target.bg_hex,
                fg_hex=target.fg_hex,
                border_hex=target.border_hex,
            )
        )
        _safe_log(f"[selection] '{selected}' -> '{translated}' @ ({target.x},{target.y},{target.w}x{target.h})")

    def _on_mouse_move(self, x: int, y: int) -> None:
        self._cursor_x = x
        self._cursor_y = y

        if self.overlay.is_visible:
            if not self._is_point_inside_overlay(x, y):
                self._hide_overlay()
                if self._alt_pressed:
                    self._schedule_hover_lookup(x, y)
            return

        if self._alt_pressed and self.config.enable_alt_hover_mode and not self.paused:
            self._schedule_hover_lookup(x, y)

    def _on_mouse_click(self, x: int, y: int, button: mouse.Button, pressed: bool) -> None:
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

    def _is_alt_key(self, key: keyboard.Key | keyboard.KeyCode) -> bool:
        return key in (keyboard.Key.alt, keyboard.Key.alt_l, keyboard.Key.alt_r, keyboard.Key.alt_gr)

    def _on_key_press(self, key: keyboard.Key | keyboard.KeyCode) -> None:
        if self._is_alt_key(key):
            if not self._alt_pressed:
                self._alt_pressed = True
                if not self.paused and self.config.enable_alt_hover_mode:
                    self._schedule_hover_lookup(self._cursor_x, self._cursor_y)
            return

        # 按其他任意键（打字、Esc 等）立刻隐藏遮罩
        if self.overlay.is_visible:
            self._hide_overlay()

    def _on_key_release(self, key: keyboard.Key | keyboard.KeyCode) -> None:
        if self._is_alt_key(key):
            self._alt_pressed = False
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
        config.enable_selection_mode = not config.enable_selection_mode
        save_config(config)

    def on_toggle_alt_hover(icon: pystray.Icon, item: pystray.MenuItem) -> None:
        config.enable_alt_hover_mode = not config.enable_alt_hover_mode
        save_config(config)

    def on_open_config(icon: pystray.Icon, item: pystray.MenuItem) -> None:
        if not CONFIG_PATH.exists():
            save_config(config)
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
                checked=lambda item: config.enable_selection_mode,
            ),
            pystray.MenuItem(
                "Alt + 悬停原位覆盖",
                on_toggle_alt_hover,
                checked=lambda item: config.enable_alt_hover_mode,
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("打开配置文件 (config.json)", on_open_config),
            pystray.MenuItem("退出", on_quit),
        ),
    )

    tray.run_detached()
    _safe_log("InPlaceTranslate 已启动（托盘图标在右下角）：")
    _safe_log("  1. 划词/双击松手 -> 原位覆盖译文，移开/点击/滚轮即恢复")
    _safe_log("  2. 按住 Alt + 鼠标悬停生词 -> 原位覆盖译文，松开 Alt 或移开即恢复")
    try:
        overlay.run_mainloop()
    finally:
        controller.stop()


if __name__ == "__main__":
    main()
