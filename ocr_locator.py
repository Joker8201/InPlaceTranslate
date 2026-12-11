from __future__ import annotations

import asyncio
import math
import re
from dataclasses import dataclass
from statistics import median
from typing import Optional

import mss
from PIL import Image, ImageOps
from winrt.windows.globalization import Language
from winrt.windows.graphics.imaging import (
    BitmapAlphaMode,
    BitmapPixelFormat,
    SoftwareBitmap,
)
from winrt.windows.media.ocr import OcrEngine
from winrt.windows.storage.streams import DataWriter


@dataclass
class OcrWordBox:
    text: str
    x: int
    y: int
    w: int
    h: int
    line_text: str = ""


@dataclass
class LocatedTarget:
    text: str
    x: int
    y: int
    w: int
    h: int
    bg_hex: str
    fg_hex: str
    border_hex: str
    context: str = ""


def _rgb_to_hex(r: int, g: int, b: int) -> str:
    return f"#{max(0, min(255, r)):02x}{max(0, min(255, g)):02x}{max(0, min(255, b)):02x}"


def sample_region_colors(
    img: Image.Image, local_x: int, local_y: int, w: int, h: int
) -> tuple[str, str, str]:
    """
    采样目标矩形外缘 2~4px 一圈像素的中位数颜色作为背景色，
    再依据背景亮度给出高对比度字体色和柔和融合边框色。
    """
    img_w, img_h = img.size
    pixels = img.load()
    samples: list[tuple[int, int, int]] = []

    x0 = max(0, local_x - 3)
    x1 = min(img_w - 1, local_x + w + 3)
    y0 = max(0, local_y - 3)
    y1 = min(img_h - 1, local_y + h + 3)

    step_x = max(1, (x1 - x0) // 24)
    step_y = max(1, (y1 - y0) // 8)

    for px in range(x0, x1 + 1, step_x):
        samples.append(pixels[px, y0][:3])
        samples.append(pixels[px, y1][:3])
    for py in range(y0, y1 + 1, step_y):
        samples.append(pixels[x0, py][:3])
        samples.append(pixels[x1, py][:3])

    if not samples:
        bg_r, bg_g, bg_b = 30, 30, 30
    else:
        bg_r = int(median(p[0] for p in samples))
        bg_g = int(median(p[1] for p in samples))
        bg_b = int(median(p[2] for p in samples))

    # ITU-R BT.601 相对亮度
    luminance = 0.299 * bg_r + 0.587 * bg_g + 0.114 * bg_b
    if luminance < 135:
        # 深色主题（如 Antigravity / Codex / VS Code Dark）
        fg_hex = "#F3F4F6"
        border_hex = _rgb_to_hex(bg_r + 24, bg_g + 24, bg_b + 28)
    else:
        # 浅色主题
        fg_hex = "#111827"
        border_hex = _rgb_to_hex(bg_r - 24, bg_g - 24, bg_b - 24)

    return _rgb_to_hex(bg_r, bg_g, bg_b), fg_hex, border_hex


class WindowsOcrLocator:
    """基于 Win10/11 原生 Windows.Media.Ocr 的局部极速识词与坐标定位器。"""

    def __init__(self, scale_factor: int = 2) -> None:
        self.scale_factor = scale_factor
        self._engine: Optional[OcrEngine] = None
        self._loop = asyncio.new_event_loop()

    def _get_engine(self) -> OcrEngine:
        if self._engine is None:
            engine = OcrEngine.try_create_from_language(Language("en-US"))
            if engine is None:
                engine = OcrEngine.try_create_from_user_profile_languages()
            if engine is None:
                raise RuntimeError("无法初始化 Windows 原生 OCR 引擎，请检查系统语言包。")
            self._engine = engine
        return self._engine

    def _capture_region(self, left: int, top: int, width: int, height: int) -> tuple[Image.Image, int, int]:
        with mss.mss() as sct:
            # 虚拟桌面边界（支持多显示器）
            vmon = sct.monitors[0]
            min_x, min_y = vmon["left"], vmon["top"]
            max_x = min_x + vmon["width"]
            max_y = min_y + vmon["height"]

            clamped_left = max(min_x, min(left, max_x - 16))
            clamped_top = max(min_y, min(top, max_y - 16))
            clamped_w = min(width, max_x - clamped_left)
            clamped_h = min(height, max_y - clamped_top)

            shot = sct.grab(
                {
                    "left": clamped_left,
                    "top": clamped_top,
                    "width": clamped_w,
                    "height": clamped_h,
                }
            )
            img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
            return img, clamped_left, clamped_top

    async def _ocr_image_async(self, img: Image.Image) -> list[OcrWordBox]:
        scale = self.scale_factor
        if scale > 1:
            ocr_img = img.resize(
                (img.width * scale, img.height * scale), Image.Resampling.BICUBIC
            )
        else:
            ocr_img = img

        # 转 BGRA8 字节流
        r, g, b = ocr_img.convert("RGB").split()
        a = Image.new("L", ocr_img.size, 255)
        bgra_bytes = Image.merge("RGBA", (b, g, r, a)).tobytes()

        writer = DataWriter()
        writer.write_bytes(bgra_bytes)
        ibuffer = writer.detach_buffer()

        bitmap = SoftwareBitmap.create_copy_from_buffer(
            ibuffer,
            BitmapPixelFormat.BGRA8,
            ocr_img.width,
            ocr_img.height,
            BitmapAlphaMode.PREMULTIPLIED,
        )

        engine = self._get_engine()
        result = await engine.recognize_async(bitmap)

        boxes: list[OcrWordBox] = []
        for line in result.lines:
            line_text = getattr(line, "text", "") or " ".join(w.text for w in line.words)
            for word in line.words:
                rect = word.bounding_rect
                boxes.append(
                    OcrWordBox(
                        text=word.text,
                        x=int(round(rect.x / scale)),
                        y=int(round(rect.y / scale)),
                        w=max(1, int(round(rect.width / scale))),
                        h=max(1, int(round(rect.height / scale))),
                        line_text=line_text.strip(),
                    )
                )
        return boxes

    def recognize_region(self, img: Image.Image) -> list[OcrWordBox]:
        boxes = self._loop.run_until_complete(self._ocr_image_async(img))
        if boxes:
            return boxes
        # 深底白字/低对比度高亮选区兜底：反色成白底黑字 + 留白重试一次 OCR
        border = 10
        inv = ImageOps.expand(ImageOps.invert(img.convert("RGB")), border=border, fill=(255, 255, 255))
        retry_boxes = self._loop.run_until_complete(self._ocr_image_async(inv))
        adjusted: list[OcrWordBox] = []
        for b in retry_boxes:
            adjusted.append(
                OcrWordBox(
                    text=b.text,
                    x=max(0, b.x - border),
                    y=max(0, b.y - border),
                    w=b.w,
                    h=b.h,
                    line_text=b.line_text,
                )
            )
        return adjusted

    def locate_word_at_cursor(self, cursor_x: int, cursor_y: int) -> Optional[LocatedTarget]:
        """悬停模式：在鼠标周围极小区域内极速 OCR，找出光标正下方的单词及像素框。"""
        cap_w, cap_h = 460, 88
        img, origin_x, origin_y = self._capture_region(
            cursor_x - cap_w // 2, cursor_y - cap_h // 2, cap_w, cap_h
        )
        boxes = self.recognize_region(img)
        if not boxes:
            return None

        local_cx = cursor_x - origin_x
        local_cy = cursor_y - origin_y

        best: Optional[OcrWordBox] = None
        best_dist = float("inf")

        for b in boxes:
            # 命中判定（允许上下左右 4px 宽容度）
            if (b.x - 4) <= local_cx <= (b.x + b.w + 4) and (b.y - 4) <= local_cy <= (
                b.y + b.h + 4
            ):
                best = b
                best_dist = 0.0
                break

            # 计算点到矩形的欧氏距离
            dx = max(b.x - local_cx, 0, local_cx - (b.x + b.w))
            dy = max(b.y - local_cy, 0, local_cy - (b.y + b.h))
            dist = math.hypot(dx, dy)
            if dist < best_dist:
                best_dist = dist
                best = b

        # 距离超过 14px 说明鼠标停在空白处，不误触
        if best is None or best_dist > 14.0:
            return None

        bg_hex, fg_hex, border_hex = sample_region_colors(img, best.x, best.y, best.w, best.h)
        return LocatedTarget(
            text=best.text,
            x=origin_x + best.x,
            y=origin_y + best.y,
            w=best.w,
            h=best.h,
            bg_hex=bg_hex,
            fg_hex=fg_hex,
            border_hex=border_hex,
            context=best.line_text,
        )

    def locate_selection_box(
        self, start_x: int, start_y: int, end_x: int, end_y: int, selected_text: str
    ) -> LocatedTarget:
        """
        划词模式：结合鼠标起止点，用局部 OCR 精准贴合被选中文本的像素矩形；
        若 OCR 未匹配到，则优雅降级到鼠标起止点推导的矩形，并采样背景色。
        """
        left = min(start_x, end_x)
        right = max(start_x, end_x)
        top = min(start_y, end_y)
        bottom = max(start_y, end_y)

        pad_x = 120
        pad_y = 40
        cap_w = max(260, (right - left) + pad_x * 2)
        cap_h = max(84, (bottom - top) + pad_y * 2)
        # 限制单次局部截屏尺寸以保证速度
        cap_w = min(cap_w, 1200)
        cap_h = min(cap_h, 420)

        img, origin_x, origin_y = self._capture_region(left - pad_x, top - pad_y, cap_w, cap_h)

        # 尝试用 OCR 精准贴合选区中的英文词
        tokens = [t.lower() for t in re.findall(r"[A-Za-z0-9_]+", selected_text)]
        matched_boxes: list[OcrWordBox] = []
        if tokens:
            try:
                boxes = self.recognize_region(img)
                sel_l = left - origin_x - 16
                sel_r = right - origin_x + 16
                sel_t = top - origin_y - 20
                sel_b = bottom - origin_y + 20

                # 优先筛选落在鼠标拖拽范围附近的 OCR 词框
                near_boxes = [
                    b
                    for b in boxes
                    if (b.x + b.w) >= sel_l
                    and b.x <= sel_r
                    and (b.y + b.h) >= sel_t
                    and b.y <= sel_b
                ]
                token_set = set(tokens)
                for b in near_boxes:
                    b_norm = re.sub(r"[^a-z0-9_]", "", b.text.lower())
                    if b_norm and (
                        b_norm in token_set
                        or any(b_norm in t or t in b_norm for t in token_set if len(t) >= 3)
                    ):
                        matched_boxes.append(b)
            except Exception:
                matched_boxes = []

        context_text = ""
        if matched_boxes:
            lx = min(b.x for b in matched_boxes)
            ly = min(b.y for b in matched_boxes)
            rx = max(b.x + b.w for b in matched_boxes)
            by = max(b.y + b.h for b in matched_boxes)
            box_w = max(12, rx - lx)
            box_h = max(16, by - ly)
            # 收集不重复的所在行上下文（最多前 2 行）
            seen_lines: list[str] = []
            for b in matched_boxes:
                if b.line_text and b.line_text not in seen_lines:
                    seen_lines.append(b.line_text)
            context_text = " ".join(seen_lines[:2])
        else:
            # 降级：用鼠标起止点估算矩形
            lx = max(0, left - origin_x)
            ly = max(0, ((top + bottom) // 2) - origin_y - 11)
            box_w = max(36, right - left)
            box_h = max(22, bottom - top + 16) if abs(bottom - top) > 12 else 24

        bg_hex, fg_hex, border_hex = sample_region_colors(img, lx, ly, box_w, box_h)
        return LocatedTarget(
            text=selected_text,
            x=origin_x + lx,
            y=origin_y + ly,
            w=box_w,
            h=box_h,
            bg_hex=bg_hex,
            fg_hex=fg_hex,
            border_hex=border_hex,
            context=context_text,
        )
