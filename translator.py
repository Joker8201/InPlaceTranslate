from __future__ import annotations

import re
import sqlite3
import threading
from functools import lru_cache
from pathlib import Path
from typing import Optional

import requests

from config import AppConfig, DICT_DB_PATH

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


def _clean_compact_zh(raw_translation: str) -> str:
    """
    将 ECDICT 风格的多行词典释义精炼成 1~2 个极简中文词，方便严丝合缝盖在原词上。
    示例: 'n. 实现, 执行, 贯彻\n[计] 实现' -> '实现 / 执行'
    """
    if not raw_translation:
        return ""
    text = raw_translation.replace("\\n", "\n")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    candidates: list[str] = []

    for ln in lines:
        # 去掉 [计] [医] 等领域标签
        ln = re.sub(r"^\[[^\]]+\]\s*", "", ln)
        # 去掉词性前缀 n. / v. / vt. / vi. / adj. / adv. / prep. / conj. / pron.
        ln = re.sub(r"^[a-zA-Z]{1,5}\.\s*", "", ln)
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
        return lines[0][:12] if lines else ""

    # 优先控制总长度，避免把单个单词盖得过长
    if len(candidates) >= 2 and len(candidates[0]) + len(candidates[1]) <= 8:
        return f"{candidates[0]}·{candidates[1]}"
    return candidates[0]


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
    """本地离线 SQLite 词典秒查 + 联网 API 兜底 + 内存缓存。"""

    def __init__(self, config: AppConfig, db_path: Path = DICT_DB_PATH) -> None:
        self.config = config
        self.db_path = db_path
        self._local = threading.local()
        self._session = requests.Session()
        self._translate_cached = lru_cache(maxsize=4096)(self._translate_uncached)

    def _get_conn(self) -> Optional[sqlite3.Connection]:
        if not self.db_path.exists():
            return None
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
            self._local.conn = conn
        return conn

    def _lookup_exact_offline(self, word: str) -> Optional[str]:
        low = word.lower()
        if low in BUILTIN_FALLBACK_DICT:
            return BUILTIN_FALLBACK_DICT[low]

        conn = self._get_conn()
        if conn is None:
            return None

        cur = conn.cursor()
        for cand in _lemmatize_candidates(low):
            row = cur.execute(
                "SELECT zh FROM words WHERE word = ? LIMIT 1", (cand,)
            ).fetchone()
            if row and row[0]:
                return _clean_compact_zh(row[0])

        # OCR 常见等宽字体轻纠偏（仅在原词未命中时尝试：如 profi1e -> profile）
        if any(ch in low for ch in ("1", "0")):
            fixed = re.sub(r"(?<=[a-z])1(?=[a-z])", "l", low)
            fixed = re.sub(r"(?<=[a-z])0(?=[a-z])", "o", fixed)
            if fixed != low:
                if fixed in BUILTIN_FALLBACK_DICT:
                    return BUILTIN_FALLBACK_DICT[fixed]
                for cand in _lemmatize_candidates(fixed):
                    row = cur.execute(
                        "SELECT zh FROM words WHERE word = ? LIMIT 1", (cand,)
                    ).fetchone()
                    if row and row[0]:
                        return _clean_compact_zh(row[0])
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
                    zh = self._lookup_exact_offline(p)
                    if zh:
                        # 多词拼接时每个词只取最简第一个义项
                        translated_parts.append(zh.split("·")[0])
                        hit_count += 1
                    else:
                        translated_parts.append(p)
                if hit_count > 0:
                    return "".join(translated_parts)

        return None

    def _translate_via_llm(self, text: str) -> Optional[str]:
        if not self.config.llm_api_base or not self.config.llm_api_key:
            return None
        url = self.config.llm_api_base.rstrip("/") + "/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.config.llm_api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.config.llm_model,
            "temperature": 0.1,
            "max_tokens": 80,
            "messages": [
                {
                    "role": "system",
                    "content": "你是极简英译中引擎。只输出最简短、精准的中文译文，不要解释、不要标点废话、不要原文。",
                },
                {"role": "user", "content": text},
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
                content = data["choices"][0]["message"]["content"].strip()
                return content
        except Exception:
            return None
        return None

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

    def _translate_uncached(self, text: str) -> Optional[str]:
        # 跳过纯中文或不含英文字母的符号
        if not _HAS_ENGLISH_RE.search(text) or _PURE_CHINESE_RE.match(text):
            return None

        # 1. 优先本地离线词典（毫秒级）
        offline = self.lookup_offline(text)
        if offline:
            return offline

        if not self.config.enable_online_fallback:
            return None

        # 2. 在线兜底（自定义 LLM -> MyMemory -> Google GTX）
        # 如果包含驼峰/下划线，先预处理成空格分隔，在线翻译更准
        query = text
        if " " not in text.strip():
            parts = split_code_identifier(text)
            if len(parts) >= 2:
                query = " ".join(parts)

        result = self._translate_via_llm(query)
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

    def translate(self, text: str) -> Optional[str]:
        cleaned = text.strip()
        if not cleaned or len(cleaned) > 300:
            return None
        return self._translate_cached(cleaned)
