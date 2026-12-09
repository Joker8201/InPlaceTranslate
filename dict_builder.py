from __future__ import annotations

import csv
import io
import sqlite3
import sys
from pathlib import Path

import requests

from config import DATA_DIR, DICT_DB_PATH

# skywind3000/ECDICT 完整版 ecdict.csv（约 77 万词条，仅保留 word/zh 两列，SQLite 查询 < 1ms）
ECDICT_CSV_URLS = [
    "https://ghfast.top/https://raw.githubusercontent.com/skywind3000/ECDICT/master/ecdict.csv",
    "https://raw.githubusercontent.com/skywind3000/ECDICT/master/ecdict.csv",
]


def build_offline_dict(db_path: Path = DICT_DB_PATH) -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    resp = None
    last_err = None

    for url in ECDICT_CSV_URLS:
        try:
            print(f"[词典] 正在流式下载 ECDICT 完整词库: {url}")
            r = requests.get(url, timeout=60, stream=True)
            r.raise_for_status()
            resp = r
            break
        except Exception as exc:
            last_err = exc
            print(f"[词典] 下载失败，尝试备用源: {exc}")

    if resp is None:
        raise RuntimeError(f"无法下载离线词典: {last_err}")

    tmp_db = db_path.with_suffix(".db.tmp")
    if tmp_db.exists():
        tmp_db.unlink()

    conn = sqlite3.connect(str(tmp_db))
    cur = conn.cursor()
    cur.execute("PRAGMA synchronous = OFF;")
    cur.execute("PRAGMA journal_mode = MEMORY;")
    cur.execute(
        """
        CREATE TABLE words (
            word TEXT PRIMARY KEY,
            zh TEXT NOT NULL
        )
        """
    )

    lines = (line.decode("utf-8", errors="ignore") for line in resp.iter_lines())
    reader = csv.DictReader(lines)
    batch: list[tuple[str, str]] = []
    count = 0

    for row in reader:
        word = (row.get("word") or "").strip().lower()
        zh = (row.get("translation") or "").strip()
        if not word or not zh:
            continue
        batch.append((word, zh))
        if len(batch) >= 10000:
            cur.executemany("INSERT OR REPLACE INTO words(word, zh) VALUES (?, ?)", batch)
            count += len(batch)
            batch.clear()

    if batch:
        cur.executemany("INSERT OR REPLACE INTO words(word, zh) VALUES (?, ?)", batch)
        count += len(batch)

    conn.commit()
    conn.close()
    resp.close()

    if db_path.exists():
        db_path.unlink()
    tmp_db.rename(db_path)
    print(f"[词典] 离线 SQLite 词库构建完成：{count} 条词汇 -> {db_path}")
    return count


if __name__ == "__main__":
    try:
        build_offline_dict()
    except Exception as e:
        print(f"[词典] 构建失败: {e}", file=sys.stderr)
        sys.exit(1)
