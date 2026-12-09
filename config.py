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


@dataclass
class AppConfig:
    # 双模式开关
    enable_selection_mode: bool = True
    enable_alt_hover_mode: bool = True

    # Alt + 悬停的停顿触发延迟（毫秒）
    hover_delay_ms: int = 150
    # 鼠标移出遮罩区域多少像素后自动隐藏（防微抖）
    hide_margin_px: int = 10

    # 离线词典优先 + 在线兜底
    enable_online_fallback: bool = True
    online_timeout_sec: float = 2.5

    # 可选：自定义 OpenAI 兼容接口（例如 DeepSeek / OpenAI）
    # 留空则使用默认免费在线翻译接口兜底
    llm_api_base: str = ""
    llm_api_key: str = ""
    llm_model: str = "deepseek-chat"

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
        return AppConfig(**merged)
    except Exception:
        return AppConfig()


def save_config(cfg: AppConfig) -> None:
    CONFIG_PATH.write_text(
        json.dumps(asdict(cfg), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
