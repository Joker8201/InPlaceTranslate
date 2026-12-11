from __future__ import annotations

import re
import sqlite3
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Optional

import requests

from config import AI_CACHE_DB_PATH, DATA_DIR, DICT_DB_PATH, AppConfig

AI_SYSTEM_PROMPT_WITH_POS = (
    "你是代码与技术文档的原位覆盖英译中引擎。只输出【目标词/句】本身的极简中文译文"
    "（单词尽量2~4字，短句保持简练），不要任何解释、音标、括号注释或原文。"
    "若目标是单个英文单词，请在译文前加极简英文词性缩写（如 n. 好友、v. 派发、adj. 暂时的、adv. 立即）；"
    "若目标是短语、句子、文件名或复合代码标识符/常量缩写，直接输出中文，不要加词性。"
    "如果提供了所在行上下文，上下文仅用于判断词性与消歧，【严禁】把目标词前后的修饰词或搭配词拼进译文！"
    "例如：上下文为 'geographical barriers'、目标词为 'barriers' 时，只输出 'n. 障碍'，绝不能输出 '地理障碍'或'地理屏障'；"
    "上下文为 'online shopping'、目标词为 'shopping' 时，只输出 'n. 购物'，绝不能输出 '线上购物'。"
    "优先按计算机/软件工程/学术专业语境翻译；若存在明显OCR误识（如把l认成1或t），自动纠偏后输出正确中文。"
)

AI_SYSTEM_PROMPT_NO_POS = (
    "你是代码与技术文档的原位覆盖英译中引擎。只输出【目标词/句】本身的极简中文译文"
    "（单词尽量2~4字，短句保持简练），不要任何解释、音标、括号注释或原文。"
    "如果提供了所在行上下文，上下文仅用于消歧，【严禁】把目标词前后的修饰词或搭配词拼进译文！"
    "例如：上下文为 'geographical barriers'、目标词为 'barriers' 时，只输出 '障碍'，绝不能输出 '地理障碍'或'地理屏障'。"
    "优先按计算机/软件工程/学术专业语境翻译缩写与驼峰/下划线命名；"
    "若输入存在明显OCR误识（如把l认成1或t），请自动纠偏后直接给出正确中文。"
)

# 常见编程与界面高频词内置兜底（即使离线库尚未下载也能秒查）
BUILTIN_FALLBACK_DICT: dict[str, str] = {
    "arg": "参数",
    "args": "参数",
    "async": "异步",
    "auth": "认证",
    "await": "等待",
    "btn": "按钮",
    "cfg": "配置",
    "ctx": "上下文",
    "dir": "目录",
    "dlg": "对话框",
    "doc": "文档",
    "dst": "目标",
    "env": "环境",
    "err": "错误",
    "ex": "扩展",
    "fn": "函数",
    "idx": "索引",
    "img": "图像",
    "init": "初始化",
    "len": "长度",
    "msg": "消息",
    "num": "数字",
    "perm": "权限",
    "pos": "位置",
    "rect": "矩形",
    "req": "请求",
    "res": "响应",
    "resp": "响应",
    "src": "源码",
    "str": "字符串",
    "tmp": "临时",
    "util": "工具",
    "utils": "工具",
    "win": "窗口",
    "windows": "Windows",
    "ws": "窗口样式",
    "boolean": "布尔值",
    "buffer": "缓冲区",
    "callback": "回调",
    "cache": "缓存",
    "cancel": "取消",
    "class": "类",
    "client": "客户端",
    "commit": "提交",
    "compile": "编译",
    "component": "组件",
    "config": "配置",
    "configuration": "配置",
    "console": "控制台",
    "constant": "常量",
    "container": "容器",
    "context": "上下文",
    "cursor": "光标",
    "debug": "调试",
    "default": "默认",
    "dependency": "依赖",
    "dependencies": "依赖项",
    "deploy": "部署",
    "deprecated": "已弃用",
    "directory": "目录",
    "dispatch": "分发",
    "endpoint": "端点",
    "enum": "枚举",
    "environment": "环境",
    "error": "错误",
    "event": "事件",
    "exception": "异常",
    "execute": "执行",
    "export": "导出",
    "extension": "扩展",
    "feature": "特性",
    "fetch": "获取",
    "filter": "过滤",
    "format": "格式化",
    "function": "函数",
    "generic": "泛型",
    "handler": "处理器",
    "header": "头部",
    "hook": "钩子",
    "hover": "悬停",
    "identifier": "标识符",
    "implement": "实现",
    "implementation": "实现",
    "import": "导入",
    "index": "索引",
    "inherit": "继承",
    "initialize": "初始化",
    "inline": "内联",
    "input": "输入",
    "instance": "实例",
    "interface": "接口",
    "invalid": "无效",
    "invoke": "调用",
    "iterator": "迭代器",
    "kernel": "内核",
    "layout": "布局",
    "library": "库",
    "listener": "监听器",
    "local": "本地",
    "logger": "日志器",
    "margin": "外边距",
    "memory": "内存",
    "merge": "合并",
    "metadata": "元数据",
    "method": "方法",
    "middleware": "中间件",
    "migration": "迁移",
    "mock": "模拟",
    "module": "模块",
    "mutable": "可变",
    "namespace": "命名空间",
    "native": "原生",
    "network": "网络",
    "node": "节点",
    "null": "空值",
    "object": "对象",
    "offset": "偏移量",
    "optional": "可选",
    "output": "输出",
    "overlay": "覆盖层",
    "override": "重写",
    "package": "包",
    "padding": "内边距",
    "parameter": "参数",
    "parse": "解析",
    "patch": "补丁",
    "payload": "载荷",
    "permission": "权限",
    "pipeline": "流水线",
    "plugin": "插件",
    "pointer": "指针",
    "policy": "策略",
    "polling": "轮询",
    "prefix": "前缀",
    "preview": "预览",
    "private": "私有",
    "process": "进程",
    "profile": "配置档案",
    "promise": "期约",
    "prompt": "提示词",
    "property": "属性",
    "protocol": "协议",
    "provider": "提供者",
    "proxy": "代理",
    "public": "公开",
    "query": "查询",
    "queue": "队列",
    "readonly": "只读",
    "refactor": "重构",
    "reference": "引用",
    "regex": "正则",
    "register": "注册",
    "registry": "注册表",
    "release": "发布",
    "remote": "远程",
    "render": "渲染",
    "repository": "仓库",
    "request": "请求",
    "resolve": "解析",
    "resource": "资源",
    "response": "响应",
    "retry": "重试",
    "return": "返回",
    "route": "路由",
    "runtime": "运行时",
    "sandbox": "沙盒",
    "schema": "模式",
    "scope": "作用域",
    "script": "脚本",
    "scroll": "滚动",
    "search": "搜索",
    "section": "章节",
    "security": "安全",
    "segment": "分段",
    "select": "选择",
    "selection": "选区",
    "serialize": "序列化",
    "server": "服务器",
    "service": "服务",
    "session": "会话",
    "setting": "设置",
    "settings": "设置",
    "shell": "命令行",
    "shortcut": "快捷键",
    "signal": "信号",
    "signature": "签名",
    "snippet": "代码片段",
    "socket": "套接字",
    "source": "源码",
    "stack": "栈",
    "start": "开始·启动",
    "state": "状态",
    "static": "静态",
    "status": "状态",
    "storage": "存储",
    "stream": "流",
    "string": "字符串",
    "struct": "结构体",
    "style": "样式",
    "submit": "提交",
    "subscribe": "订阅",
    "suffix": "后缀",
    "summary": "摘要",
    "symbol": "符号",
    "sync": "同步",
    "syntax": "语法",
    "system": "系统",
    "target": "目标",
    "task": "任务",
    "template": "模板",
    "terminal": "终端",
    "theme": "主题",
    "thread": "线程",
    "threshold": "阈值",
    "timeout": "超时",
    "timestamp": "时间戳",
    "toggle": "切换",
    "token": "令牌",
    "tooltip": "提示框",
    "trace": "追踪",
    "transaction": "事务",
    "transform": "转换",
    "translate": "翻译",
    "trigger": "触发",
    "tuple": "元组",
    "type": "类型",
    "undefined": "未定义",
    "update": "更新",
    "upgrade": "升级",
    "upload": "上传",
    "usage": "用法",
    "user": "用户",
    "utility": "工具",
    "validate": "校验",
    "value": "值",
    "variable": "变量",
    "vector": "向量",
    "vendor": "供应商",
    "verify": "验证",
    "version": "版本",
    "view": "视图",
    "virtual": "虚拟",
    "visibility": "可见性",
    "warning": "警告",
    "watcher": "监听器",
    "webhook": "网络钩子",
    "widget": "小组件",
    "window": "窗口",
    "worker": "工作线程",
    "workflow": "工作流",
    "workspace": "工作区",
    "wrapper": "包装器",
}

_HAS_ENGLISH_RE = re.compile(r"[A-Za-z]")
_PURE_CHINESE_RE = re.compile(r"^[\u4e00-\u9fff\s\d\W]+$")
_CAMEL_SPLIT_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


_POS_PREFIX_RE = re.compile(r"^([a-zA-Z]{1,5}\.)\s*")


def _clean_compact_zh(raw_translation: str, include_pos: bool = False) -> str:
    """
    将 ECDICT 风格的多行词典释义精炼成 1~2 个极简中文词，方便严丝合缝盖在原词上。
    示例: 'n. 实现, 执行, 贯彻\n[计] 实现' -> 'n. 实现·执行' (include_pos=True)
    """
    if not raw_translation:
        return ""
    text = raw_translation.replace("\\n", "\n")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    candidates: list[str] = []
    first_pos = ""

    for ln in lines:
        # 去掉 [计] [医] 等领域标签
        ln = re.sub(r"^\[[^\]]+\]\s*", "", ln)
        # 提取并去掉词性前缀 n. / v. / vt. / vi. / adj. / adv. / prep. / conj. / pron.
        pos_match = _POS_PREFIX_RE.match(ln)
        if pos_match:
            if not first_pos:
                first_pos = pos_match.group(1).lower()
            ln = ln[pos_match.end() :]
        # 去掉括号内冗长注释
        ln = re.sub(r"（[^）]*）|\([^)]*\)", "", ln)
        parts = re.split(r"[,，;；/]", ln)
        for p in parts:
            p = p.strip()
            if p and p not in candidates:
                candidates.append(p)
            if len(candidates) >= 2:
                break
        if len(candidates) >= 2:
            break

    if not candidates:
        core = lines[0][:12] if lines else ""
    elif len(candidates) >= 2 and len(candidates[0]) + len(candidates[1]) <= 8:
        core = f"{candidates[0]}·{candidates[1]}"
    else:
        core = candidates[0]

    if include_pos and first_pos and core:
        return f"{first_pos} {core}"
    return core


_FILE_EXT_RE = re.compile(
    r"\.(py|pyw|js|jsx|ts|tsx|json|md|txt|css|scss|html|htm|xml|yaml|yml|toml|ini|cfg|conf|sh|bat|vbs|ps1|exe|dll|so|db|sql|go|rs|java|kt|c|h|cpp|hpp|cs|rb|php|vue|svelte)$",
    re.IGNORECASE,
)


def split_code_identifier(token: str) -> list[str]:
    """将 camelCase / PascalCase / snake_case / kebab-case 拆分为单词列表，忽略文件扩展名。"""
    cleaned = token.strip(" \t\r\n.,;:!?()[]{}<>\"'`~@#$%^&*+=/\\|")
    if not cleaned:
        return []
    cleaned = _FILE_EXT_RE.sub("", cleaned)
    parts = re.split(r"[_\-./]+", cleaned)
    words: list[str] = []
    for p in parts:
        if not p:
            continue
        sub = _CAMEL_SPLIT_RE.split(p)
        words.extend([s for s in sub if s])
    return words


def _lemmatize_candidates(word: str) -> list[str]:
    """轻量英文词形还原候选（无需 NLTK，微秒级）。"""
    w = word.lower()
    cands = [w]
    if len(w) <= 3:
        return cands
    if w.endswith("ies") and len(w) > 4:
        cands.append(w[:-3] + "y")
    if w.endswith("ied") and len(w) > 4:
        cands.append(w[:-3] + "y")
    if w.endswith("es") and len(w) > 4:
        cands.append(w[:-2])
    if w.endswith("s") and not w.endswith("ss"):
        cands.append(w[:-1])
    if w.endswith("ing") and len(w) > 5:
        base = w[:-3]
        cands.append(base)
        cands.append(base + "e")
        if len(base) >= 2 and base[-1] == base[-2]:
            cands.append(base[:-1])
    if w.endswith("ed") and len(w) > 4:
        base = w[:-2]
        cands.append(base)
        cands.append(base + "e")
        if len(base) >= 2 and base[-1] == base[-2]:
            cands.append(base[:-1])
    if w.endswith("er") and len(w) > 4:
        cands.append(w[:-2])
        cands.append(w[:-1])
    if w.endswith("est") and len(w) > 5:
        cands.append(w[:-3])
        cands.append(w[:-2])
    return cands


class HybridTranslator:
    """本地离线 SQLite 词典 + AI 优先（原生 Gemini / OpenAI 兼容）+ 永久本地缓存。"""

    def __init__(
        self,
        config: AppConfig,
        db_path: Path = DICT_DB_PATH,
        ai_cache_path: Path = AI_CACHE_DB_PATH,
    ) -> None:
        self.config = config
        self.db_path = db_path
        self.ai_cache_path = ai_cache_path
        self._local = threading.local()
        self._cache_write_lock = threading.Lock()
        self._session = requests.Session()
        self._init_ai_cache_db()
        self._translate_cached = lru_cache(maxsize=4096)(self._translate_uncached)

    def reload_config(self, new_config: AppConfig) -> None:
        """热重载配置并刷新内存缓存（磁盘 ai_cache.db 永久保留）。"""
        self.config = new_config
        self._translate_cached.cache_clear()

    def clear_ai_cache(self) -> int:
        """清空本地持久化 AI 缓存并回收磁盘空间，返回清理的记录条数。"""
        self._translate_cached.cache_clear()
        removed = 0
        with self._cache_write_lock:
            try:
                conn = sqlite3.connect(str(self.ai_cache_path))
                row = conn.execute("SELECT COUNT(*) FROM ai_cache").fetchone()
                removed = int(row[0]) if row else 0
                conn.execute("DELETE FROM ai_cache")
                conn.commit()
                conn.execute("VACUUM")
                conn.close()
            except Exception:
                pass
        return removed

    def _init_ai_cache_db(self) -> None:
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(self.ai_cache_path))
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS ai_cache (
                    key TEXT PRIMARY KEY,
                    zh TEXT NOT NULL,
                    model TEXT DEFAULT '',
                    updated_at INTEGER DEFAULT 0
                )
                """
            )
            conn.commit()
            conn.close()
        except Exception:
            pass

    def _get_ai_cache_conn(self) -> Optional[sqlite3.Connection]:
        if not self.ai_cache_path.exists():
            self._init_ai_cache_db()
        conn = getattr(self._local, "ai_cache_conn", None)
        if conn is None:
            try:
                conn = sqlite3.connect(str(self.ai_cache_path), check_same_thread=False)
                self._local.ai_cache_conn = conn
            except Exception:
                return None
        return conn

    def _extract_neighbor_fingerprint(self, text: str, context: str) -> str:
        """
        提取紧贴目标词的前后各 1 个完整词作为稳定上下文指纹，
        避免局部截屏左右边缘随鼠标微移多出/少掉半个单词导致缓存失效。
        """
        norm_text = re.sub(r"\s+", " ", text.strip())
        norm_ctx = re.sub(r"\s+", " ", (context or "").strip())
        if not norm_ctx or norm_ctx.lower() == norm_text.lower():
            return ""

        # 用词边界或子串定位目标词在上下文中的位置
        pattern = re.escape(norm_text)
        m = re.search(pattern, norm_ctx, flags=re.IGNORECASE)
        if not m:
            return ""

        before_tokens = re.findall(r"[A-Za-z0-9_'-]+", norm_ctx[: m.start()])
        after_tokens = re.findall(r"[A-Za-z0-9_'-]+", norm_ctx[m.end() :])
        prev_tok = before_tokens[-1].lower() if before_tokens else ""
        next_tok = after_tokens[0].lower() if after_tokens else ""
        if not prev_tok and not next_tok:
            return ""
        return f"{prev_tok}_{next_tok}"

    def _ai_cache_key(self, text: str, context: str = "") -> str:
        norm_text = re.sub(r"\s+", " ", text.strip())
        pos_tag = "|pos" if self.config.show_part_of_speech else "|nopos"
        fp = self._extract_neighbor_fingerprint(norm_text, context)
        if fp:
            return f"{norm_text}||{fp}{pos_tag}"
        return f"{norm_text}{pos_tag}"

    def _ai_word_fallback_key(self, text: str) -> str:
        norm_text = re.sub(r"\s+", " ", text.strip())
        pos_tag = "|pos" if self.config.show_part_of_speech else "|nopos"
        return f"{norm_text}{pos_tag}"

    def _lookup_ai_cache(self, text: str, context: str = "") -> Optional[str]:
        conn = self._get_ai_cache_conn()
        if conn is None:
            return None
        key = self._ai_cache_key(text, context)
        try:
            row = conn.execute(
                "SELECT zh FROM ai_cache WHERE key = ? LIMIT 1", (key,)
            ).fetchone()
            if row and row[0]:
                return str(row[0])
        except Exception:
            return None
        return None

    def _lookup_ai_word_fallback(self, text: str) -> Optional[str]:
        """跨语境查词时，先用同一单词历史 AI 译文做首帧，避免闪出离谱的通用词典释义。"""
        conn = self._get_ai_cache_conn()
        if conn is None:
            return None
        key = self._ai_word_fallback_key(text)
        try:
            row = conn.execute(
                "SELECT zh FROM ai_cache WHERE key = ? LIMIT 1", (key,)
            ).fetchone()
            if row and row[0]:
                return str(row[0])
        except Exception:
            return None
        return None

    def _save_ai_cache(self, text: str, zh: str, context: str = "") -> None:
        if not zh:
            return
        exact_key = self._ai_cache_key(text, context)
        word_key = self._ai_word_fallback_key(text)
        now = int(time.time())
        with self._cache_write_lock:
            try:
                conn = sqlite3.connect(str(self.ai_cache_path))
                conn.execute(
                    "INSERT OR REPLACE INTO ai_cache(key, zh, model, updated_at) VALUES (?, ?, ?, ?)",
                    (exact_key, zh, self.config.llm_model, now),
                )
                if word_key != exact_key:
                    conn.execute(
                        "INSERT OR REPLACE INTO ai_cache(key, zh, model, updated_at) VALUES (?, ?, ?, ?)",
                        (word_key, zh, self.config.llm_model, now),
                    )
                conn.commit()
                conn.close()
            except Exception:
                pass

    def _has_ai_configured(self) -> bool:
        return bool((self.config.llm_api_key or "").strip())

    def _should_use_gemini_native(self) -> bool:
        provider = (self.config.llm_provider or "").strip().lower()
        base = (self.config.llm_api_base or "").strip().lower()
        model = (self.config.llm_model or "").strip().lower()
        if provider == "gemini":
            return True
        if provider == "openai":
            return False
        return "generativelanguage.googleapis.com" in base or (
            not base and model.startswith("gemini")
        )

    def _get_conn(self) -> Optional[sqlite3.Connection]:
        if not self.db_path.exists():
            return None
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
            self._local.conn = conn
        return conn

    def _lookup_exact_offline(
        self, word: str, include_pos: Optional[bool] = None
    ) -> Optional[str]:
        if include_pos is None:
            include_pos = self.config.show_part_of_speech
        low = word.lower()
        conn = self._get_conn()

        if low in BUILTIN_FALLBACK_DICT:
            zh = BUILTIN_FALLBACK_DICT[low]
            # 若开启词性显示且本地 ECDICT 存在该词，顺手补上词性前缀
            if include_pos and conn is not None:
                try:
                    row = conn.execute(
                        "SELECT zh FROM words WHERE word = ? LIMIT 1", (low,)
                    ).fetchone()
                    if row and row[0]:
                        m = _POS_PREFIX_RE.match(
                            re.sub(r"^\[[^\]]+\]\s*", "", row[0].replace("\\n", "\n").splitlines()[0].strip())
                        )
                        if m:
                            return f"{m.group(1).lower()} {zh}"
                except Exception:
                    pass
            return zh

        if conn is None:
            return None

        cur = conn.cursor()
        for cand in _lemmatize_candidates(low):
            row = cur.execute(
                "SELECT zh FROM words WHERE word = ? LIMIT 1", (cand,)
            ).fetchone()
            if row and row[0]:
                return _clean_compact_zh(row[0], include_pos=include_pos)

        # OCR 常见等宽字体与选中光标竖线轻纠偏（仅在原词未命中时尝试：如 profi1e -> profile, barriersl -> barriers）
        ocr_fixes: list[str] = []
        if any(ch in low for ch in ("1", "0")):
            fixed = re.sub(r"(?<=[a-z])1(?=[a-z])", "l", low)
            fixed = re.sub(r"(?<=[a-z])0(?=[a-z])", "o", fixed)
            if fixed != low:
                ocr_fixes.append(fixed)
        if len(low) >= 4 and low.endswith(("l", "1", "i")):
            ocr_fixes.append(low[:-1])
        if len(low) >= 4 and low.startswith(("l", "1")):
            ocr_fixes.append(low[1:])

        for fixed in ocr_fixes:
            if fixed in BUILTIN_FALLBACK_DICT:
                return BUILTIN_FALLBACK_DICT[fixed]
            for cand in _lemmatize_candidates(fixed):
                row = cur.execute(
                    "SELECT zh FROM words WHERE word = ? LIMIT 1", (cand,)
                ).fetchone()
                if row and row[0]:
                    return _clean_compact_zh(row[0], include_pos=include_pos)
        return None

    def lookup_offline(self, text: str) -> Optional[str]:
        """毫秒级本地查询：支持单词、简单短语、以及驼峰/下划线代码标识符。"""
        cleaned = text.strip(" \t\r\n.,;:!?()[]{}<>\"'`~")
        if not cleaned or not _HAS_ENGLISH_RE.search(cleaned):
            return None

        # 去掉常见文件扩展名（如 overlay.py -> overlay）
        stem = _FILE_EXT_RE.sub("", cleaned) if " " not in cleaned else cleaned

        # 1. 直接查完整词或词组
        direct = self._lookup_exact_offline(stem)
        if direct:
            return direct

        # 2. 如果是单个代码标识符（无空格但有驼峰/下划线/短横线），拆词翻译拼接
        if " " not in cleaned:
            parts = split_code_identifier(cleaned)
            if len(parts) >= 2:
                translated_parts: list[str] = []
                hit_count = 0
                for p in parts:
                    zh = self._lookup_exact_offline(p, include_pos=False)
                    if zh:
                        # 多词拼接时每个词只取最简第一个义项
                        translated_parts.append(zh.split("·")[0])
                        hit_count += 1
                    else:
                        translated_parts.append(p)
                if hit_count > 0:
                    return "".join(translated_parts)
        else:
            # 3. 若是 2~5 词的短语（如 geographical barriers），毫秒级离线逐词拼出首帧，避免划词干等 AI
            words = re.findall(r"[A-Za-z][A-Za-z'-]*", cleaned)
            if 2 <= len(words) <= 5:
                pieces: list[str] = []
                hits = 0
                for w in words:
                    zh = self._lookup_exact_offline(w, include_pos=False)
                    if zh:
                        pieces.append(zh.split("·")[0])
                        hits += 1
                    else:
                        pieces.append(w)
                if hits > 0:
                    return "".join(pieces)

        return None

    def _clean_ai_output(self, content: str) -> str:
        text = content.strip().strip("\"'`“”‘’")
        # 防止模型偶尔输出多行解释，只保留首行精简结果
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if not lines:
            return ""
        first = lines[0].rstrip("。.")
        return first[:80]

    def _get_system_prompt(self) -> str:
        return (
            AI_SYSTEM_PROMPT_WITH_POS
            if self.config.show_part_of_speech
            else AI_SYSTEM_PROMPT_NO_POS
        )

    def _format_user_prompt(self, text: str, context: str = "") -> str:
        ctx = re.sub(r"\s+", " ", (context or "").strip())[:160]
        if ctx and ctx.lower() != text.strip().lower():
            return f"目标词: {text}\n所在行上下文: {ctx}"
        return text

    def _translate_via_gemini(self, text: str, context: str = "") -> Optional[str]:
        api_key = (self.config.llm_api_key or "").strip()
        if not api_key:
            return None
        base = (
            self.config.llm_api_base or "https://generativelanguage.googleapis.com"
        ).rstrip("/")
        model = (self.config.llm_model or "gemini-3.5-flash-lite").strip()
        if model.startswith("models/"):
            model = model[len("models/") :]

        url = f"{base}/v1beta/models/{model}:generateContent"
        headers = {
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
        }
        user_prompt = self._format_user_prompt(text, context)

        def _build_payload(with_thinking_cfg: bool) -> dict:
            gen_cfg: dict = {
                "temperature": 0.1,
                "maxOutputTokens": 64,
            }
            if with_thinking_cfg and self.config.gemini_disable_thinking:
                # Gemini 3.x / 4.x 使用 thinkingLevel="minimal"，2.5 系列使用 thinkingBudget=0
                if "2.5" in model:
                    gen_cfg["thinkingConfig"] = {"thinkingBudget": 0}
                else:
                    gen_cfg["thinkingConfig"] = {"thinkingLevel": "minimal"}
            return {
                "systemInstruction": {"parts": [{"text": self._get_system_prompt()}]},
                "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                "generationConfig": gen_cfg,
            }

        try:
            resp = self._session.post(
                url,
                json=_build_payload(True),
                headers=headers,
                timeout=self.config.online_timeout_sec,
            )
            # 若某些模型不支持 thinkingConfig 返回 400，自动去掉该字段重试一次
            if resp.status_code == 400 and self.config.gemini_disable_thinking:
                resp = self._session.post(
                    url,
                    json=_build_payload(False),
                    headers=headers,
                    timeout=self.config.online_timeout_sec,
                )
            if resp.status_code == 200:
                data = resp.json()
                candidates = data.get("candidates") or []
                if candidates:
                    parts = (candidates[0].get("content") or {}).get("parts") or []
                    out = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
                    cleaned = self._clean_ai_output(out)
                    return cleaned or None
            else:
                try:
                    print(f"[AI警告] Gemini HTTP {resp.status_code} ({model}): {resp.text[:160]}", flush=True)
                except Exception:
                    pass
        except Exception as exc:
            try:
                print(f"[AI警告] Gemini 请求异常: {exc}", flush=True)
            except Exception:
                pass
            return None
        return None

    def _translate_via_openai_compat(self, text: str, context: str = "") -> Optional[str]:
        api_key = (self.config.llm_api_key or "").strip()
        api_base = (self.config.llm_api_base or "").strip()
        if not api_base or not api_key:
            return None
        url = api_base.rstrip("/") + "/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        user_prompt = self._format_user_prompt(text, context)
        payload = {
            "model": self.config.llm_model,
            "temperature": 0.1,
            "max_tokens": 64,
            "messages": [
                {"role": "system", "content": self._get_system_prompt()},
                {"role": "user", "content": user_prompt},
            ],
        }
        try:
            resp = self._session.post(
                url,
                json=payload,
                headers=headers,
                timeout=self.config.online_timeout_sec,
            )
            if resp.status_code == 200:
                data = resp.json()
                content = data["choices"][0]["message"]["content"]
                cleaned = self._clean_ai_output(content)
                return cleaned or None
        except Exception:
            return None
        return None

    def _translate_via_llm(self, text: str, context: str = "") -> Optional[str]:
        if not self._has_ai_configured():
            return None
        if self._should_use_gemini_native():
            result = self._translate_via_gemini(text, context)
        else:
            result = self._translate_via_openai_compat(text, context)
        if result:
            self._save_ai_cache(text, result, context)
        return result

    def _translate_via_mymemory(self, text: str) -> Optional[str]:
        """免费 MyMemory 翻译接口兜底（国内/代理均可直连，免 Key）。"""
        url = "https://api.mymemory.translated.net/get"
        params = {"q": text, "langpair": "en|zh-CN"}
        try:
            resp = self._session.get(
                url, params=params, timeout=self.config.online_timeout_sec
            )
            if resp.status_code == 200:
                data = resp.json()
                translated = (data.get("responseData") or {}).get("translatedText") or ""
                translated = translated.strip().rstrip("。.")
                if translated and not translated.upper().startswith("MYMEMORY WARNING"):
                    return translated
        except Exception:
            return None
        return None

    def _translate_via_google_free(self, text: str) -> Optional[str]:
        """免费 Google Translate GTX 接口备用。"""
        url = "https://translate.googleapis.com/translate_a/single"
        params = {
            "client": "gtx",
            "sl": "auto",
            "tl": "zh-CN",
            "dt": "t",
            "q": text,
        }
        try:
            resp = self._session.get(
                url, params=params, timeout=self.config.online_timeout_sec
            )
            if resp.status_code == 200:
                data = resp.json()
                if data and data[0]:
                    translated = "".join(seg[0] for seg in data[0] if seg and seg[0])
                    return translated.strip()
        except Exception:
            return None
        return None

    def _translate_uncached(self, text: str, context: str = "") -> Optional[str]:
        # 跳过纯中文或不含英文字母的符号
        if not _HAS_ENGLISH_RE.search(text) or _PURE_CHINESE_RE.match(text):
            return None

        # 0. AI 优先 + 永久本地缓存模式（已配置 Key 且开启 prefer_ai 时优先走这里）
        if self.config.prefer_ai and self._has_ai_configured():
            cached_ai = self._lookup_ai_cache(text, context)
            if cached_ai:
                return cached_ai
            if self.config.enable_online_fallback:
                ai_res = self._translate_via_llm(text, context)
                if ai_res:
                    return ai_res

        # 1. 本地离线词典（毫秒级；当未开启 AI 优先、未填 Key 或 AI 断网时生效）
        offline = self.lookup_offline(text)
        if offline:
            return offline

        if not self.config.enable_online_fallback:
            return None

        # 2. 在线兜底（先查永久 AI 缓存 -> 自定义 AI -> MyMemory -> Google GTX）
        cached_ai = self._lookup_ai_cache(text, context)
        if cached_ai:
            return cached_ai

        query = text
        if " " not in text.strip():
            parts = split_code_identifier(text)
            if len(parts) >= 2:
                query = " ".join(parts)

        result = self._translate_via_llm(text, context) if self._has_ai_configured() else None
        if not result:
            result = self._translate_via_mymemory(query)
        if not result:
            result = self._translate_via_google_free(query)

        # 3. 断网极端兜底：2~4 个词的短语尝试离线逐词拼接
        if not result:
            words = re.findall(r"[A-Za-z]+", query)
            if 2 <= len(words) <= 4:
                pieces = []
                hits = 0
                for w in words:
                    zh = self._lookup_exact_offline(w)
                    if zh:
                        pieces.append(zh.split("·")[0])
                        hits += 1
                    else:
                        pieces.append(w)
                if hits > 0:
                    result = "".join(pieces)

        return result

    def translate(self, text: str, context: str = "") -> Optional[str]:
        cleaned = text.strip()
        if not cleaned or len(cleaned) > 300:
            return None
        norm_ctx = re.sub(r"\s+", " ", (context or "").strip())[:160]
        return self._translate_cached(cleaned, norm_ctx)

    def translate_instant(self, text: str, context: str = "") -> tuple[Optional[str], bool]:
        """
        极速首帧查询（< 2ms，不阻塞网络）：
        返回 (译文, 是否已是最优结果/无需再请求网络)。
        - 若已命中 AI 永久缓存：直接返回 (ai_zh, True)
        - 若未开启 AI 优先或未配置 Key：命中离线词典即返回 (offline_zh, True)
        - 若开启了 AI 优先且未命中 AI 缓存：先返回离线词典 (offline_zh, False)，交由后台 AI 无感精修
        """
        cleaned = text.strip()
        if not cleaned or len(cleaned) > 300:
            return None, True
        if not _HAS_ENGLISH_RE.search(cleaned) or _PURE_CHINESE_RE.match(cleaned):
            return None, True

        norm_ctx = re.sub(r"\s+", " ", (context or "").strip())[:160]
        ai_enabled = (
            self.config.prefer_ai
            and self.config.enable_online_fallback
            and self._has_ai_configured()
        )

        # 1. 优先命中精确上下文 AI 缓存（0ms 一步到位，不再发网）
        cached_ai = self._lookup_ai_cache(cleaned, norm_ctx)
        if cached_ai:
            return cached_ai, True

        # 2. 若换了新上下文，但该词曾被 AI 翻过，优先用历史 AI 译文做首帧（比通用离线词典更准），后台再按新上下文精修
        if ai_enabled:
            word_ai = self._lookup_ai_word_fallback(cleaned)
            if word_ai:
                return word_ai, False

        # 3. 毫秒级离线词典
        offline = self.lookup_offline(cleaned)
        if offline:
            return offline, (not ai_enabled)

        # 3. 离线也没查到：需要走在线/AI
        return None, (not self.config.enable_online_fallback)

    def translate_online_refine(self, text: str, context: str = "") -> Optional[str]:
        """后台异步调用 AI（或在线兜底）进行上下文精准翻译，并自动写入永久缓存。"""
        cleaned = text.strip()
        if not cleaned or len(cleaned) > 300:
            return None
        if not self.config.enable_online_fallback:
            return None

        norm_ctx = re.sub(r"\s+", " ", (context or "").strip())[:160]

        if self._has_ai_configured():
            ai_res = self._translate_via_llm(cleaned, norm_ctx)
            if ai_res:
                return ai_res

        query = cleaned
        if " " not in cleaned:
            parts = split_code_identifier(cleaned)
            if len(parts) >= 2:
                query = " ".join(parts)

        res = self._translate_via_mymemory(query)
        if not res:
            res = self._translate_via_google_free(query)
        return res
