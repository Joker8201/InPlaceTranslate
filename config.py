from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

# 兼容 PyInstaller 打包后的单文件运行：配置与离线词库始终存放在 .exe 同级目录
if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent

DATA_DIR = BASE_DIR / "data"
CONFIG_PATH = BASE_DIR / "config.json"
DICT_DB_PATH = DATA_DIR / "dict.db"
AI_CACHE_DB_PATH = DATA_DIR / "ai_cache.db"


@dataclass
class AppConfig:
    # 双模式开关
    enable_selection_mode: bool = True
    enable_alt_hover_mode: bool = True
    # 悬停触发快捷键（支持单键/组合键/鼠标侧键，如 "alt"、"ctrl"、"shift"、"ctrl+alt"、"ctrl+shift"、"f2"、"alt+q"、"mouse_x1"、"mouse_x2"）
    hover_hotkey: str = "alt"

    # 悬停触发的停顿延迟（毫秒）
    hover_delay_ms: int = 150
    # 鼠标移出遮罩区域多少像素后自动隐藏（防微抖）
    hide_margin_px: int = 10

    # AI 优先 + 永久本地缓存模式（填好 llm_api_key 后生效；没填 Key 自动走离线词典）
    prefer_ai: bool = True
    # 翻译单个英文单词时显示词性缩写（如 n. / v. / adj.）
    show_part_of_speech: bool = True
    # 离线词典兜底与在线翻译总开关
    enable_online_fallback: bool = True
    online_timeout_sec: float = 4.0

    # AI 接口配置：llm_provider 支持 "gemini"（原生 Google Gemini API）或 "openai"（任意 OpenAI 兼容接口）
    llm_provider: str = "gemini"
    llm_api_base: str = "https://generativelanguage.googleapis.com"
    llm_api_key: str = ""
    llm_model: str = "gemini-3.5-flash-lite"
    # Gemini 翻译关闭/最小化思考（3.x 用 thinkingLevel=minimal，2.5 用 thinkingBudget=0），降低延迟并省 Token
    gemini_disable_thinking: bool = True

    # 终端防 Ctrl+C 误杀名单（这些进程中禁用划词自动模拟 Ctrl+C，仅可用 Alt+悬停 OCR）
    terminal_processes: list[str] = field(
        default_factory=lambda: [
            "windowsterminal.exe",
            "powershell.exe",
            "pwsh.exe",
            "cmd.exe",
            "conhost.exe",
            "mintty.exe",
            "alacritty.exe",
            "wezterm-gui.exe",
            "hyper.exe",
        ]
    )


def load_config() -> AppConfig:
    if not CONFIG_PATH.exists():
        cfg = AppConfig()
        save_config(cfg)
        return cfg

    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        default_dict = asdict(AppConfig())
        merged = {**default_dict, **{k: v for k, v in raw.items() if k in default_dict}}
        cfg = AppConfig(**merged)
        # 若配置文件缺少新增字段，自动补全写回方便用户直接编辑
        if any(k not in raw for k in default_dict):
            save_config(cfg)
        return cfg
    except Exception:
        return AppConfig()


def save_config(cfg: AppConfig) -> None:
    CONFIG_PATH.write_text(
        json.dumps(asdict(cfg), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
