"""第一模块数据 → 检索索引的自动同步（惰性检查 + 手动触发）。"""
import os
import sqlite3
import threading
import time
from pathlib import Path

_LOCK = threading.Lock()
_STATE = {"fingerprint": None, "synced_at": None, "messages": 0, "error": None}


def part1_db_path() -> Path:
    """第一模块数据库路径：优先 PART1_DB，默认取同级的 IdeaFlow_part1。"""
    env = os.environ.get("PART1_DB")
    if env:
        return Path(env)
    return (Path(__file__).resolve().parents[2]
            / "IdeaFlow_part1" / "sessionhub" / "backend" / "sessionhub.db")


def search_db_path() -> Path:
    return Path(os.environ.get("SEARCH_DB", "search.db"))


def _fingerprint(path: Path):
    try:
        st = path.stat()
        return (int(st.st_mtime_ns), st.st_size)
    except OSError:
        return None


def maybe_sync(force: bool = False) -> bool:
    """源库有变化时重建索引；返回是否真的执行了重建。"""
    src = part1_db_path()
    fp = _fingerprint(src)
    if fp is None:
        _STATE["error"] = f"找不到第一模块数据库：{src}"
        return False
    if not force and fp == _STATE["fingerprint"]:
        return False

    with _LOCK:
        fp2 = _fingerprint(src)
        if not force and fp2 == _STATE["fingerprint"]:
            return False
        from adapters.part1_source import load_from_part1_db
        from indexer import Indexer

        conn = sqlite3.connect(str(search_db_path()), check_same_thread=False)
        try:
            conn.execute("PRAGMA busy_timeout = 5000")
            messages = load_from_part1_db(str(src))
            if not messages:
                _STATE.update(fingerprint=fp2, synced_at=_now(), error="源库中没有消息")
                return False
            n = Indexer(conn).rebuild(messages)
            _STATE.update(fingerprint=fp2, synced_at=_now(), messages=n, error=None)
            return True
        except Exception as exc:                     # 同步失败不影响检索本身
            _STATE.update(error=str(exc))
            return False
        finally:
            conn.close()


def sync_status() -> dict:
    src = part1_db_path()
    return {
        "part1Db": str(src),
        "part1DbExists": src.exists(),
        "lastSyncedAt": _STATE["synced_at"],
        "messages": _STATE["messages"],
        "error": _STATE["error"],
    }


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")