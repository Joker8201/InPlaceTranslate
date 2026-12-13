# InPlaceTranslate — Windows 无感原位覆盖翻译工具

一款专为 Windows 桌面（IDE / Antigravity / Codex / VS Code / JetBrains / PDF / 任意本地软件）打造的**原位无感覆盖翻译**小工具。

鼠标划词或按住 `Alt` 悬停生词时，自动采样背景色，在**原文像素坐标正上方严丝合缝盖出译文**；鼠标移开、松开 `Alt`、点击空白处或滚动滚轮瞬间恢复原文——**不弹窗挡视线、不抢焦点、不改脏源码**。

---

## 效果演示

**Alt + 悬停 / 划词原位覆盖（移开瞬间恢复原文）：**

![效果演示 1](assets/demo1.gif)

![效果演示 2](assets/demo2.gif)

---

## 核心特性

- **双模式触发（快捷键完全可自定义）**
  - **划词松手原位覆盖**：拖选文本或双击生词，松手即在原位盖出中文；移开/点击/打字/滚轮瞬间消失。
  - **快捷键 + 悬停原位覆盖**：默认按住 `Alt` 悬停生词原位覆盖，右键托盘 -> **悬停触发快捷键** 可一键切换为 `Ctrl`、`Shift`、`Ctrl+Alt`、`Ctrl+Shift`、`CapsLock`、`F2` 或 **鼠标侧键（`mouse_x1` / `mouse_x2`）**，也支持在 `config.json` 的 `hover_hotkey` 中自由填写任意单键或组合键（如 `alt+q`）。
- **像素级主题融合**：自动采样目标词外缘像素颜色，无缝融入深色/浅色 IDE 主题，鼠标事件完全穿透。
- **极速本地 OCR + 所在行上下文感知**：调用 Windows 10/11 原生 `Windows.Media.Ocr`（热识别 ~5ms），同时提取目标词所在整行上下文发给 AI 消歧（比如 `friends` 在社交语境翻“好友”，在剧集语境才翻“老友记”）。
- **两段式零等待 + AI 永久缓存**：
  - **首帧 < 1ms 瞬出**：命中本地 `data/ai_cache.db`（邻词稳定指纹，免疫截屏边缘抖动）直接 0.3ms 一步到位；未命中先出本地 77 万离线词库零等待。
  - **AI 后台原地无感精修**：后台请求 Google Gemini（原生支持 `gemini-3.5-flash-lite` + `thinkingLevel: minimal` 省费加速）或 OpenAI 兼容模型，返回后原地刷新并永久存盘。
- **单词词性显示**：单个英文单词自动附带极简词性缩写（如 `n. 好友`、`v. 派发`、`adj. 临时性`），复合代码标识符和短句保持简洁，托盘可一键开关。
- **开机自动启动 & 一键清理缓存**：右键托盘图标可直接开关开机自启（写入当前用户 `HKCU\...\Run`，无黑框、无需管理员权限）、热重载配置或一键清理 AI 缓存。
- **终端防误杀**：在 Windows Terminal / PowerShell / CMD 等终端窗口中自动禁用划词 `Ctrl+C`，避免误杀正在运行的命令。

---

## 快速使用

### 方式一：直接下载免安装 `.exe`（推荐）
1. 前往本仓库的 **Releases** 页面下载 `InPlaceTranslate.exe`。
2. 放在任意固定文件夹中双击运行（右下角系统托盘出现绿色 `T` 图标）。
3. 首次运行会自动在同级目录生成 `config.json`，并在后台下载构建离线词库 `data/dict.db`（约 30 秒，构建前已内置常用编程词与在线兜底，可立即使用）。
4. 右键托盘图标勾选 **开机自动启动** 即可常驻。

### 方式二：源码运行（需 Python 3.12+ / `uv`）
```powershell
uv sync
uv run python main.py
```

---

## 配置说明（`config.json`）

右键托盘图标 -> **打开配置文件**，改完保存后再点托盘里的 **重新加载配置** 即可热生效（无需重启）：
- `enable_selection_mode` / `enable_alt_hover_mode`：开关双模式
- `hover_hotkey`：自定义悬停触发快捷键（支持单键、组合键、鼠标侧键，如 `"alt"`、`"ctrl"`、`"ctrl+shift"`、`"alt+q"`、`"f2"`、`"mouse_x1"`）
- `hover_delay_ms`：悬停触发延迟（毫秒）
- `prefer_ai`：**AI 优先 + 永久本地缓存**（`true` 时两段式瞬出 + AI 结合上下文精修并永久缓存到 `data/ai_cache.db`）
- `show_part_of_speech`：单个英文单词是否显示词性缩写（如 `n.` / `v.` / `adj.`）
- **接入 Google Gemini API（推荐 `gemini-3.5-flash-lite`）**：
  ```json
  {
    "prefer_ai": true,
    "llm_provider": "gemini",
    "llm_api_base": "https://generativelanguage.googleapis.com",
    "llm_api_key": "你的_GEMINI_API_KEY",
    "llm_model": "gemini-3.5-flash-lite",
    "gemini_disable_thinking": true
  }
  ```
  - `gemini_disable_thinking: true` 会自动最小化/关闭思考 Token（Gemini 3.x 用 `thinkingLevel: "minimal"`，2.5 用 `thinkingBudget: 0`），显著降低延迟并省 50%~80% 输出费用。
- **接入 OpenAI / DeepSeek / 通义千问 / Ollama 等**：将 `llm_provider` 改为 `"openai"`，填入对应的 `llm_api_base`（含 `/v1`）、`llm_api_key` 和 `llm_model` 即可。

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
git tag v0.2.0
git push origin v0.2.0
```
