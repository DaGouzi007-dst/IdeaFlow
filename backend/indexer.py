"""索引器：本地业务表 + FTS5。索引表可整体重建，删除不影响业务数据。"""
import sqlite3
import jieba
from contracts import MessageDTO

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(
  id TEXT PRIMARY KEY, title TEXT, project_id TEXT, tool TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS messages(
  id TEXT PRIMARY KEY, session_id TEXT, seq INT, role TEXT,
  content TEXT, created_at TEXT, content_hash TEXT);
CREATE TABLE IF NOT EXISTS search_doc(
  message_id TEXT PRIMARY KEY, session_id TEXT, session_title TEXT,
  project_id TEXT, seq INT, role TEXT, tool TEXT, created_at TEXT,
  content TEXT, tokens TEXT, content_hash TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS search_fts USING fts5(tokens);
CREATE INDEX IF NOT EXISTS idx_doc_proj ON search_doc(project_id);
CREATE INDEX IF NOT EXISTS idx_doc_sess ON search_doc(session_id);
"""


def tokenize(text: str) -> str:
    return " ".join(w for w in jieba.lcut(text) if w.strip())


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


class Indexer:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def _write(self, messages: list[MessageDTO]) -> None:
            """把消息写入业务表与索引表（调用方负责事务）。"""
            self.conn.executemany(
                "INSERT OR REPLACE INTO sessions VALUES(?,?,?,?,?)",
                list({(m.session_id, m.session_title, m.project_id, m.tool, m.created_at)
                    for m in messages}),
            )
            self.conn.executemany(
                "INSERT OR REPLACE INTO messages VALUES(?,?,?,?,?,?,?)",
                [(m.id, m.session_id, m.seq, m.role, m.content, m.created_at, m.content_hash)
                for m in messages],
            )
            for m in messages:
                self.conn.execute(
                    "INSERT INTO search_doc VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (m.id, m.session_id, m.session_title, m.project_id, m.seq,
                    m.role, m.tool, m.created_at, m.content,
                    tokenize(m.content), m.content_hash),
                )
                rowid = self.conn.execute("SELECT last_insert_rowid()").fetchone()[0]
                self.conn.execute(
                    "INSERT INTO search_fts(rowid, tokens) VALUES(?,?)",
                    (rowid, tokenize(m.content)),
                )

    def rebuild(self, messages: list[MessageDTO]) -> int:
        """按传入快照重建：业务表与索引表都先清空，不会保留旧副本。"""
        if not messages:
            raise ValueError("rebuild 需要非空消息列表；如需清空数据请显式调用 clear()")
        with self.conn:                     # 事务：失败自动回滚
            self.conn.execute("DELETE FROM search_doc")
            self.conn.execute("DELETE FROM search_fts")
            self.conn.execute("DELETE FROM messages")
            self.conn.execute("DELETE FROM sessions")
            self._write(messages)
        return len(messages)

    def replace_project(self, project_id: str, messages: list[MessageDTO]) -> int:
            """只替换指定项目：删除该项目原有会话、消息与索引，再写入新数据。

            允许 messages 为空，用于"该项目已被清空"的场景。
            """
            with self.conn:
                session_ids = {r[0] for r in self.conn.execute(
                    "SELECT id FROM sessions WHERE project_id = ?", (project_id,))}
                session_ids |= {r[0] for r in self.conn.execute(
                    "SELECT DISTINCT session_id FROM search_doc WHERE project_id = ?", (project_id,))}
                for sid in session_ids:
                    rowids = [r[0] for r in self.conn.execute(
                        "SELECT rowid FROM search_doc WHERE session_id = ?", (sid,))]
                    for rid in rowids:
                        self.conn.execute("DELETE FROM search_fts WHERE rowid = ?", (rid,))
                    self.conn.execute("DELETE FROM search_doc WHERE session_id = ?", (sid,))
                    self.conn.execute("DELETE FROM messages WHERE session_id = ?", (sid,))
                    self.conn.execute("DELETE FROM sessions WHERE id = ?", (sid,))
                if messages:
                    self._write(messages)
            return len(messages)

    def clear(self) -> None:
        """清空业务表与索引表。"""
        with self.conn:
            for table in ("search_doc", "search_fts", "messages", "sessions"):
                self.conn.execute(f"DELETE FROM {table}")

    def delete_by_session(self, session_id: str) -> int:
        """删除某会话及其消息、索引。返回删除的消息数。"""
        rowids = [r[0] for r in self.conn.execute(
            "SELECT rowid FROM search_doc WHERE session_id=?", (session_id,))]
        with self.conn:
            for rowid in rowids:
                self.conn.execute("DELETE FROM search_fts WHERE rowid=?", (rowid,))
            self.conn.execute("DELETE FROM search_doc WHERE session_id=?", (session_id,))
            self.conn.execute("DELETE FROM messages WHERE session_id=?", (session_id,))
            self.conn.execute("DELETE FROM sessions WHERE id=?", (session_id,))
        return len(rowids)

    def prune_stale(self) -> int:
        """删除索引中“业务表已不存在”的残留行，返回清理条数。"""
        rows = self.conn.execute(
            "SELECT rowid FROM search_doc WHERE message_id NOT IN (SELECT id FROM messages)"
        ).fetchall()
        with self.conn:
            for (rowid,) in rows:
                self.conn.execute("DELETE FROM search_fts WHERE rowid=?", (rowid,))
                self.conn.execute("DELETE FROM search_doc WHERE rowid=?", (rowid,))
        return len(rows)

    def upsert_one(self, m: MessageDTO) -> None:
        """单条新增/更新（先删旧 FTS 行，避免 rowid 错位）。"""
        old = self.conn.execute(
            "SELECT rowid FROM search_doc WHERE message_id=?", (m.id,)).fetchone()
        with self.conn:
            if old:
                self.conn.execute("DELETE FROM search_fts WHERE rowid=?", (old[0],))
            self.conn.execute("DELETE FROM search_doc WHERE message_id=?", (m.id,))
            self.conn.execute(
                "INSERT OR REPLACE INTO sessions VALUES(?,?,?,?,?)",
                (m.session_id, m.session_title, m.project_id, m.tool, m.created_at))
            self.conn.execute(
                "INSERT OR REPLACE INTO messages VALUES(?,?,?,?,?,?,?)",
                (m.id, m.session_id, m.seq, m.role, m.content, m.created_at, m.content_hash))
            self.conn.execute(
                "INSERT INTO search_doc VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (m.id, m.session_id, m.session_title, m.project_id, m.seq,
                 m.role, m.tool, m.created_at, m.content,
                 tokenize(m.content), m.content_hash))
            rowid = self.conn.execute("SELECT last_insert_rowid()").fetchone()[0]
            self.conn.execute("INSERT INTO search_fts(rowid, tokens) VALUES(?,?)",
                              (rowid, tokenize(m.content)))
