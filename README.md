# InPlaceTranslate — Windows 无感原位覆盖翻译工具

一款专为 Windows 桌面（IDE / Antigravity / Codex / VS Code / JetBrains / PDF / 任意本地软件）打造的**原位无感覆盖翻译**小工具。

鼠标划词或按住 `Alt` 悬停生词时，自动采样背景色，在**原文像素坐标正上方严丝合缝盖出译文**；鼠标移开、松开 `Alt`、点击空白处或滚动滚轮瞬间恢复原文——**不弹窗挡视线、不抢焦点、不改脏源码**。

---

## 核心特性

- **双模式触发**
  - **划词松手原位覆盖**：拖选文本或双击生词，松手即在原位盖出中文；移开/点击/打字/滚轮瞬间消失。
  - **`Alt` + 悬停原位覆盖**：按住 `Alt` 将鼠标停在生词上（默认 150ms），免划词直接原位覆盖；松开 `Alt` 或移开瞬间恢复。
- **像素级主题融合**：自动采样目标词外缘像素颜色，无缝融入深色/浅色 IDE 主题，鼠标事件完全穿透。
- **极速本地 OCR**：调用 Windows 10/11 原生 `Windows.Media.Ocr`（无需下载庞大模型，热识别 ~5ms）。
- **本地 77 万词库秒查 + 在线兜底**：首次启动自动在后台构建开源 ECDICT SQLite 离线词库（查词 < 1ms），支持 `camelCase` / `snake_case` 代码标识符自动拆词；离线未命中自动走在线翻译或自定义 OpenAI 兼容大模型 API。
- **终端防误杀**：在 Windows Terminal / PowerShell / CMD 等终端窗口中自动禁用划词 `Ctrl+C`，避免误杀正在运行的命令。

---

## 快速使用

### 方式一：直接下载免安装 `.exe`（推荐）
1. 前往本仓库的 **Releases** 页面下载 `InPlaceTranslate.exe`。
2. 放在任意文件夹中双击运行（右下角系统托盘出现绿色 `T` 图标）。
3. 首次运行会自动在同级目录生成 `config.json`，并在后台下载构建离线词库 `data/dict.db`（约 30 秒，构建前已内置常用编程词与在线兜底，可立即使用）。

### 方式二：源码运行（需 Python 3.12+ / `uv`）
```powershell
uv sync
uv run python main.py
```

---

## 配置说明（`config.json`）

右键托盘图标 -> **打开配置文件**，可自定义：
- `enable_selection_mode` / `enable_alt_hover_mode`：开关双模式
- `hover_delay_ms`：`Alt` 悬停触发延迟（毫秒）
- `llm_api_base` / `llm_api_key` / `llm_model`：可选接入任意 OpenAI 兼容大模型（如 DeepSeek、通义千问、智谱、OpenAI、Ollama）作为在线兜底

---

## 本地打包 `.exe`

```powershell
uv sync --group dev
uv run pyinstaller --noconfirm InPlaceTranslate.spec
```
生成的独立可执行文件位于 `dist/InPlaceTranslate.exe`。

## 自动发布 Release

推送 `v*` 格式的 Git 标签即可触发 GitHub Actions 自动在 Windows Runner 上编译打包并发布 Release：
```powershell
git tag v0.1.0
git push origin v0.1.0
```
