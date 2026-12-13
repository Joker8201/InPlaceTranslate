from __future__ import annotations

import queue
import tkinter as tk
from dataclasses import dataclass
from tkinter import font as tkfont
from typing import Callable, Optional

from win_utils import make_window_click_through_topmost


@dataclass
class OverlaySpec:
    text: str
    x: int
    y: int
    w: int
    h: int
    bg_hex: str
    fg_hex: str
    border_hex: str


@dataclass
class HotkeyDialogSpec:
    current_hotkey: str
    on_save: Callable[[str], None]
    on_close: Callable[[], None]


class InPlaceOverlayApp:
    """
    运行在主线程的零抢焦、鼠标穿透、原位无缝覆盖遮罩窗口。
    使用零边距 Canvas 精确几何居中绘制文字，避免 Label 默认边框在小高度下吞字；
    每次显示使用全新 Toplevel，杜绝 DWM 缓存旧画面。
    """

    def __init__(self) -> None:
        self._cmd_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self._root = tk.Tk()
        self._root.withdraw()

        self._popup: Optional[tk.Toplevel] = None
        self._visible = False
        self._current_rect: Optional[tuple[int, int, int, int]] = None

        # 快捷键图形录制弹窗状态
        self._hotkey_win: Optional[tk.Toplevel] = None
        self._hotkey_display_var: Optional[tk.StringVar] = None
        self._hotkey_raw_spec: str = ""
        self._hotkey_on_close: Optional[Callable[[], None]] = None

    @property
    def is_visible(self) -> bool:
        return self._visible

    @property
    def current_rect(self) -> Optional[tuple[int, int, int, int]]:
        return self._current_rect

    def show(self, spec: OverlaySpec) -> None:
        self._cmd_queue.put(("show", spec))

    def hide(self) -> None:
        self._cmd_queue.put(("hide", None))

    def open_hotkey_dialog(self, spec: HotkeyDialogSpec) -> None:
        self._cmd_queue.put(("open_hotkey_dialog", spec))

    def update_recorded_hotkey(self, display_text: str, raw_spec: str) -> None:
        self._cmd_queue.put(("update_recorded_hotkey", (display_text, raw_spec)))

    def quit(self) -> None:
        self._cmd_queue.put(("quit", None))

    def _destroy_popup(self) -> None:
        if self._popup is not None:
            try:
                self._popup.destroy()
            except Exception:
                pass
            self._popup = None
        self._visible = False
        self._current_rect = None

    def _handle_show(self, spec: OverlaySpec) -> None:
        self._destroy_popup()

        # 根据原词高度动态估算匹配字号（负值表示精确像素大小）
        font_px = max(12, min(26, int(spec.h * 0.82)))
        measure_font = tkfont.Font(root=self._root, family="Microsoft YaHei UI", size=-font_px)

        text_w = measure_font.measure(spec.text)
        line_h = measure_font.metrics("linespace")
        target_w = max(spec.w + 8, text_w + 14)
        max_single_line_w = 420

        if target_w > max_single_line_w:
            final_w = max_single_line_w
            wrap_len = max_single_line_w - 14
            lines = max(1, (text_w // max(1, wrap_len - 10)) + 1)
            final_h = max(spec.h + 6, lines * line_h + 8)
        else:
            final_w = target_w
            wrap_len = 0
            final_h = max(spec.h + 6, line_h + 4)

        center_x = spec.x + spec.w // 2
        center_y = spec.y + spec.h // 2
        pos_x = center_x - final_w // 2
        pos_y = center_y - final_h // 2

        screen_w = self._root.winfo_screenwidth()
        screen_h = self._root.winfo_screenheight()
        pos_x = max(0, min(pos_x, max(0, screen_w - final_w)))
        pos_y = max(0, min(pos_y, max(0, screen_h - final_h)))

        popup = tk.Toplevel(self._root)
        popup.overrideredirect(True)
        popup.attributes("-topmost", True)
        popup.geometry(f"{final_w}x{final_h}+{pos_x}+{pos_y}")

        canvas = tk.Canvas(
            popup,
            width=final_w,
            height=final_h,
            bg=spec.bg_hex,
            bd=0,
            highlightthickness=0,
        )
        canvas.pack(fill=tk.BOTH, expand=True)

        # 绘制 1px 融合微边框与精确几何居中的译文
        canvas.create_rectangle(
            0,
            0,
            final_w - 1,
            final_h - 1,
            fill=spec.bg_hex,
            outline=spec.border_hex,
            width=1,
        )
        canvas.create_text(
            final_w // 2,
            final_h // 2,
            text=spec.text,
            fill=spec.fg_hex,
            font=("Microsoft YaHei UI", -font_px),
            anchor="center",
            justify=tk.CENTER,
            width=wrap_len if wrap_len > 0 else 0,
        )

        # 先确保 Canvas 完成首次绘制，再赋予鼠标穿透与置顶样式
        popup.update()
        hwnd = popup.winfo_id()
        make_window_click_through_topmost(hwnd)
        popup.update()

        self._popup = popup
        self._current_rect = (pos_x, pos_y, pos_x + final_w, pos_y + final_h)
        self._visible = True

    def _handle_hide(self) -> None:
        if self._visible or self._popup is not None:
            self._destroy_popup()

    def _close_hotkey_dialog(self) -> None:
        cb = self._hotkey_on_close
        self._hotkey_on_close = None
        if self._hotkey_win is not None:
            try:
                self._hotkey_win.destroy()
            except Exception:
                pass
            self._hotkey_win = None
        self._hotkey_display_var = None
        self._hotkey_raw_spec = ""
        if cb is not None:
            try:
                cb()
            except Exception:
                pass

    def _handle_open_hotkey_dialog(self, spec: HotkeyDialogSpec) -> None:
        self._destroy_popup()
        if self._hotkey_win is not None:
            try:
                self._hotkey_win.lift()
                self._hotkey_win.focus_force()
                return
            except Exception:
                self._close_hotkey_dialog()

        win = tk.Toplevel(self._root)
        win.title("自定义悬停快捷键")
        win.configure(bg="#18181b")
        win.resizable(False, False)
        win.attributes("-topmost", True)

        self._hotkey_win = win
        self._hotkey_raw_spec = ""
        self._hotkey_on_close = spec.on_close
        self._hotkey_display_var = tk.StringVar(value="请按下任意单键、组合键或鼠标侧键...")

        container = tk.Frame(win, bg="#18181b", padx=28, pady=22)
        container.pack(fill=tk.BOTH, expand=True)

        tk.Label(
            container,
            text=f"当前生效快捷键：{spec.current_hotkey}",
            bg="#18181b",
            fg="#a1a1aa",
            font=("Microsoft YaHei UI", -15),
        ).pack(pady=(0, 12))

        box = tk.Label(
            container,
            textvariable=self._hotkey_display_var,
            bg="#27272a",
            fg="#4ade80",
            font=("Microsoft YaHei UI", -20, "bold"),
            padx=20,
            pady=16,
            relief=tk.SOLID,
            bd=1,
            highlightthickness=1,
            highlightbackground="#3f3f46",
        )
        box.pack(fill=tk.X, pady=(0, 10))

        tk.Label(
            container,
            text="支持任意单键（Ctrl / Shift / F2 / CapsLock）、组合键（Ctrl + Q）或鼠标侧键",
            bg="#18181b",
            fg="#a1a1aa",
            font=("Microsoft YaHei UI", -13),
            wraplength=460,
            justify=tk.CENTER,
        ).pack(pady=(0, 18))

        btn_row = tk.Frame(container, bg="#18181b")
        btn_row.pack()

        def _on_save() -> None:
            raw = self._hotkey_raw_spec.strip()
            if not raw:
                if self._hotkey_display_var is not None:
                    self._hotkey_display_var.set("请先按下要设置的按键再点保存")
                return
            spec.on_save(raw)
            self._close_hotkey_dialog()

        def _on_reset() -> None:
            self._hotkey_raw_spec = ""
            if self._hotkey_display_var is not None:
                self._hotkey_display_var.set("请按下任意单键、组合键或鼠标侧键...")

        tk.Button(
            btn_row,
            text="保存生效",
            command=_on_save,
            bg="#16a34a",
            fg="#ffffff",
            activebackground="#15803d",
            activeforeground="#ffffff",
            relief=tk.FLAT,
            font=("Microsoft YaHei UI", -15, "bold"),
            padx=20,
            pady=7,
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=8)

        tk.Button(
            btn_row,
            text="重新录制",
            command=_on_reset,
            bg="#3f3f46",
            fg="#f4f4f5",
            activebackground="#52525b",
            activeforeground="#ffffff",
            relief=tk.FLAT,
            font=("Microsoft YaHei UI", -15),
            padx=16,
            pady=7,
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=8)

        tk.Button(
            btn_row,
            text="取消",
            command=self._close_hotkey_dialog,
            bg="#27272a",
            fg="#d4d4d8",
            activebackground="#3f3f46",
            activeforeground="#ffffff",
            relief=tk.FLAT,
            font=("Microsoft YaHei UI", -15),
            padx=16,
            pady=7,
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=8)

        # 根据实际控件尺寸自适应窗口宽高并居中，避免高 DPI 缩放下文字被裁切
        win.update_idletasks()
        w = max(520, win.winfo_reqwidth())
        h = max(250, win.winfo_reqheight())
        sw = self._root.winfo_screenwidth()
        sh = self._root.winfo_screenheight()
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 2)
        win.geometry(f"{w}x{h}+{x}+{y}")

        win.protocol("WM_DELETE_WINDOW", self._close_hotkey_dialog)
        win.lift()
        win.focus_force()

    def _handle_update_recorded_hotkey(self, display_text: str, raw_spec: str) -> None:
        if self._hotkey_win is None or self._hotkey_display_var is None:
            return
        self._hotkey_raw_spec = raw_spec
        self._hotkey_display_var.set(display_text)

    def _poll_queue(self) -> None:
        latest_overlay_cmd: Optional[tuple[str, Optional[OverlaySpec]]] = None
        try:
            while True:
                cmd, payload = self._cmd_queue.get_nowait()
                if cmd == "quit":
                    self._close_hotkey_dialog()
                    self._destroy_popup()
                    self._root.destroy()
                    return
                if cmd == "open_hotkey_dialog" and isinstance(payload, HotkeyDialogSpec):
                    self._handle_open_hotkey_dialog(payload)
                elif cmd == "update_recorded_hotkey" and isinstance(payload, tuple):
                    self._handle_update_recorded_hotkey(payload[0], payload[1])
                elif cmd in ("show", "hide"):
                    latest_overlay_cmd = (cmd, payload if isinstance(payload, OverlaySpec) else None)
        except queue.Empty:
            pass

        if latest_overlay_cmd is not None:
            cmd, payload = latest_overlay_cmd
            if cmd == "show" and payload is not None:
                self._handle_show(payload)
            elif cmd == "hide":
                self._handle_hide()

        self._root.after(16, self._poll_queue)

    def run_mainloop(self) -> None:
        self._root.after(16, self._poll_queue)
        self._root.mainloop()
