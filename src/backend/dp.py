# src/backend/dp.py
"""

DP (data persistence) helper for CodeMorphX backend.

Provides:
 - init_db()
 - save_snippet(...)
 - list_snippets()
 - get_snippet(id)
 - update_snippet(...)
 - delete_snippet(id)
 - search_snippets(query)
 - log_conversion(source_id, target_id, from_lang, to_lang)
 - log_export(snippet_id, fmt)
 - log_search(query)

This module stores tags as JSON text. New schema columns:
 - snippets.source_code (TEXT, optional)
 - snippets.from_lang (TEXT, optional)

It performs simple schema migration (adds columns if missing).

"""



from pathlib import Path
import sqlite3
import json
from datetime import datetime
from typing import Optional, List, Dict, Any

DB_PATH = Path(__file__).parent / "snippets.db"
DB_DIR = DB_PATH.parent
DB_DIR.mkdir(parents=True, exist_ok=True)


# ---------- Low-level helpers ----------
def get_conn():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    # enable foreign keys (no harm if not used)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    if row is None:
        return None
    d = dict(row)
    # parse tags JSON (stored as TEXT)
    try:
        d["tags"] = json.loads(d.get("tags")) if d.get("tags") else []
    except Exception:
        d["tags"] = []
    # ensure created_at is string
    if "created_at" in d and d["created_at"] is None:
        d["created_at"] = ""
    # keep source_code/from_lang if present (may be absent on older DBs)
    d.setdefault("source_code", None)
    d.setdefault("from_lang", None)
    return d


def _table_has_column(conn: sqlite3.Connection, table: str, column: str) -> bool:
    cur = conn.execute(f"PRAGMA table_info({table})")
    cols = [r["name"] for r in cur.fetchall()]
    return column in cols


# ---------- Init / Migrations ----------
def init_db():
    """
    Create DB + tables if missing. If DB exists but missing new columns, try to ALTER TABLE to add them.
    """
    with get_conn() as conn:
        cur = conn.cursor()

        # Core snippets table (we'll create with the modern schema)
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS snippets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                lang TEXT NOT NULL,
                code TEXT NOT NULL,
                tags TEXT,
                source_code TEXT,
                from_lang TEXT,
                created_at TEXT NOT NULL
            )
            """
        )

        # conversions table
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS conversions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_snippet_id INTEGER NOT NULL,
                target_snippet_id INTEGER NOT NULL,
                from_lang TEXT NOT NULL,
                to_lang TEXT NOT NULL,
                converted_at TEXT NOT NULL,
                FOREIGN KEY (source_snippet_id) REFERENCES snippets(id),
                FOREIGN KEY (target_snippet_id) REFERENCES snippets(id)
            )
            """
        )

        # search_history
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS search_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                query TEXT NOT NULL,
                searched_at TEXT NOT NULL
            )
            """
        )

        # export_log
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS export_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                snippet_id INTEGER NOT NULL,
                format TEXT NOT NULL,
                exported_at TEXT NOT NULL,
                FOREIGN KEY (snippet_id) REFERENCES snippets(id)
            )
            """
        )

        # optional indexes for performance
        cur.execute("CREATE INDEX IF NOT EXISTS idx_snippets_title ON snippets(title)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_snippets_lang ON snippets(lang)")

        conn.commit()

        # Migration safety: if DB existed but missing source_code/from_lang columns, ensure they exist
        # (some older DBs may have been created without those columns)
        # Note: SQLite supports simple ALTER TABLE ADD COLUMN.
        if not _table_has_column(conn, "snippets", "source_code"):
            conn.execute("ALTER TABLE snippets ADD COLUMN source_code TEXT")
        if not _table_has_column(conn, "snippets", "from_lang"):
            conn.execute("ALTER TABLE snippets ADD COLUMN from_lang TEXT")

        conn.commit()


# ---------- CRUD operations ----------
def save_snippet(
    title: str,
    lang: str,
    code: str,
    tags: Optional[List[str]] = None,
    source_code: Optional[str] = None,
    from_lang: Optional[str] = None,
) -> int:
    """
    Insert a snippet and return its new id.
    Kept simple: tags are JSON-serialized.
    """
    tags_json = json.dumps(tags or [])
    created_at = datetime.utcnow().isoformat()
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO snippets (title, lang, code, tags, source_code, from_lang, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (title, lang, code, tags_json, source_code, from_lang, created_at),
        )
        conn.commit()
        return cur.lastrowid


def list_snippets() -> List[Dict[str, Any]]:
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM snippets ORDER BY id DESC")
        rows = [ _row_to_dict(r) for r in cur.fetchall() ]
        return rows


def get_snippet(snippet_id: int) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM snippets WHERE id = ?", (snippet_id,))
        row = cur.fetchone()
        return _row_to_dict(row) if row else None


def update_snippet(
    snippet_id: int,
    title: Optional[str] = None,
    lang: Optional[str] = None,
    code: Optional[str] = None,
    tags: Optional[List[str]] = None,
    source_code: Optional[str] = None,
    from_lang: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """
    Update fields for a snippet. Only non-None arguments are updated.
    Returns updated row dict or None if no row found.
    """
    fields = []
    params = []

    if title is not None:
        fields.append("title = ?")
        params.append(title)
    if lang is not None:
        fields.append("lang = ?")
        params.append(lang)
    if code is not None:
        fields.append("code = ?")
        params.append(code)
    if tags is not None:
        fields.append("tags = ?")
        params.append(json.dumps(tags))
    if source_code is not None:
        fields.append("source_code = ?")
        params.append(source_code)
    if from_lang is not None:
        fields.append("from_lang = ?")
        params.append(from_lang)

    if not fields:
        return get_snippet(snippet_id)

    params.append(snippet_id)
    sql = f"UPDATE snippets SET {', '.join(fields)} WHERE id = ?"

    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(sql, params)
        conn.commit()
        if cur.rowcount == 0:
            return None

    return get_snippet(snippet_id)


def delete_snippet(snippet_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM snippets WHERE id = ?", (snippet_id,))
        conn.commit()
        return cur.rowcount > 0


# ---------- Conversion logging ----------
def log_conversion(source_id: int, target_id: int, from_lang: str, to_lang: str) -> int:
    converted_at = datetime.utcnow().isoformat()
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO conversions (source_snippet_id, target_snippet_id, from_lang, to_lang, converted_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (source_id, target_id, from_lang, to_lang, converted_at),
        )
        conn.commit()
        return cur.lastrowid


# ---------- Search / history ----------
def log_search(query: str) -> int:
    searched_at = datetime.utcnow().isoformat()
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO search_history (query, searched_at) VALUES (?, ?)",
            (query, searched_at),
        )
        conn.commit()
        return cur.lastrowid


def search_snippets(query: str) -> List[Dict[str, Any]]:
    log_search(query)
    like = f"%{query}%"
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT * FROM snippets
            WHERE title LIKE ? OR code LIKE ?
            ORDER BY id DESC
            """,
            (like, like),
        )
        return [ _row_to_dict(r) for r in cur.fetchall() ]


# ---------- Export logging ----------
def log_export(snippet_id: int, fmt: str) -> int:
    exported_at = datetime.utcnow().isoformat()
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO export_log (snippet_id, format, exported_at) VALUES (?, ?, ?)",
            (snippet_id, fmt, exported_at),
        )
        conn.commit()
        return cur.lastrowid


# Export the public API
__all__ = [
    "init_db",
    "save_snippet",
    "list_snippets",
    "get_snippet",
    "update_snippet",
    "delete_snippet",
    "search_snippets",
    "log_conversion",
    "log_export",
    "log_search",
]
