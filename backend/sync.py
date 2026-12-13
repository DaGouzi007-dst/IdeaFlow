"""第一模块数据 → 检索索引的自动同步（惰性检查 + 手动触发 + 状态上报）。"""
import os
import sqlite3
import threading
import time
from pathlib import Path

_LOCK = threading.Lock()
# fingerprint: 最近一次“成功同步”时源库的 (mtime_ns, size)
# stale: 源库已变化但尚未成功同步，或源库不可用（旧索引仍在使用）
_STATE = {
    "fingerprint": None,
    "synced_at": None,
    "messages": 0,
    "error": None,
    "stale": False,
}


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


def index_count() -> int:
    """当前索引中的消息数；库不存在或未建表时返回 0（不会创建空库文件）。"""
    path = search_db_path()
    if not path.exists():
        return 0
    try:
        conn = sqlite3.connect(str(path), check_same_thread=False)
        try:
            return conn.execute("SELECT COUNT(*) FROM search_doc").fetchone()[0]
        finally:
            conn.close()
    except Exception:
        return 0


def maybe_sync(force: bool = False) -> bool:
    """源库有变化时重建索引；返回是否真的执行了重建。

    源库不可用或同步失败时保留旧索引，并把 stale 置为 True。
    """
    src = part1_db_path()
    fp = _fingerprint(src)
    if fp is None:
        _STATE["error"] = f"找不到第一模块数据库：{src}"
        _STATE["stale"] = True
        return False

    if not force and fp == _STATE["fingerprint"]:
        # 源库自上次成功同步后没有变化：清掉历史错误
        _STATE["error"] = None
        _STATE["stale"] = False
        return False

    with _LOCK:
        fp2 = _fingerprint(src)
        if fp2 is None:
            _STATE["error"] = f"找不到第一模块数据库：{src}"
            _STATE["stale"] = True
            return False
        if not force and fp2 == _STATE["fingerprint"]:
            _STATE["error"] = None
            _STATE["stale"] = False
            return False

        from adapters.part1_source import load_from_part1_db
        from indexer import Indexer

        conn = sqlite3.connect(str(search_db_path()), check_same_thread=False)
        try:
            conn.execute("PRAGMA busy_timeout = 5000")
            messages = load_from_part1_db(str(src))
            if not messages:
                # 源库存在但没有消息：旧索引可能已过期，保留但标记 stale
                _STATE["error"] = "源库中没有消息"
                _STATE["stale"] = True
                return False
            n = Indexer(conn).rebuild(messages)
            _STATE.update(fingerprint=fp2, synced_at=_now(), messages=n,
                          error=None, stale=False)
            return True
        except Exception as exc:
            # 同步失败不影响检索本身，旧索引继续可用
            _STATE["error"] = str(exc)
            _STATE["stale"] = True
            return False
        finally:
            conn.close()


def search_state() -> dict:
    """供 /api/search 使用的索引状态。"""
    count = index_count()
    return {
        "indexAvailable": count > 0,
        "stale": bool(_STATE["stale"]),
        "syncError": _STATE["error"],
        "lastSyncedAt": _STATE["synced_at"],
        "indexedMessages": count,
    }


def sync_status() -> dict:
    src = part1_db_path()
    count = index_count()
    return {
        "part1Db": str(src),
        "part1DbExists": src.exists(),
        "lastSyncedAt": _STATE["synced_at"],
        "messages": _STATE["messages"],
        "indexedMessages": count,
        "indexAvailable": count > 0,
        "stale": bool(_STATE["stale"]),
        "error": _STATE["error"],
    }


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")
