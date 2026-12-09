from __future__ import annotations

import queue
import tkinter as tk
from dataclasses import dataclass
from tkinter import font as tkfont
from typing import Optional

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


class InPlaceOverlayApp:
    """
    运行在主线程的零抢焦、鼠标穿透、原位无缝覆盖遮罩窗口。
    使用零边距 Canvas 精确几何居中绘制文字，避免 Label 默认边框在小高度下吞字；
    每次显示使用全新 Toplevel，杜绝 DWM 缓存旧画面。
    """

    def __init__(self) -> None:
        self._cmd_queue: queue.Queue[tuple[str, Optional[OverlaySpec]]] = queue.Queue()
        self._root = tk.Tk()
        self._root.withdraw()

        self._popup: Optional[tk.Toplevel] = None
        self._visible = False
        self._current_rect: Optional[tuple[int, int, int, int]] = None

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

    def _poll_queue(self) -> None:
        latest_cmd: Optional[tuple[str, Optional[OverlaySpec]]] = None
        try:
            while True:
                cmd, payload = self._cmd_queue.get_nowait()
                if cmd == "quit":
                    self._destroy_popup()
                    self._root.destroy()
                    return
                latest_cmd = (cmd, payload)
        except queue.Empty:
            pass

        if latest_cmd is not None:
            cmd, payload = latest_cmd
            if cmd == "show" and payload is not None:
                self._handle_show(payload)
            elif cmd == "hide":
                self._handle_hide()

        self._root.after(16, self._poll_queue)

    def run_mainloop(self) -> None:
        self._root.after(16, self._poll_queue)
        self._root.mainloop()
