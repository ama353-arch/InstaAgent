"""SQLite database layer for InstaAgent."""

import json
import sqlite3
import threading
from datetime import datetime
from typing import Any, Optional

# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

_DDL = """
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT,
    source_url TEXT NOT NULL UNIQUE,
    folder TEXT NOT NULL,
    username TEXT,
    media_type TEXT,
    extracted_data TEXT DEFAULT '{}',
    tags TEXT DEFAULT '[]',
    thumbnail_path TEXT,
    status TEXT DEFAULT 'active',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    processed_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS folders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    display_name TEXT NOT NULL,
    description TEXT DEFAULT '',
    icon TEXT DEFAULT '📁',
    item_count INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS processing_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER REFERENCES items(id) ON DELETE CASCADE,
    stage TEXT NOT NULL,
    status TEXT NOT NULL,
    message TEXT DEFAULT '',
    duration_ms INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS patterns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    folder TEXT NOT NULL,
    keywords TEXT DEFAULT '[]',
    confidence REAL DEFAULT 0.8,
    hit_count INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS agent_definitions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    slug        TEXT UNIQUE NOT NULL,
    icon_emoji  TEXT DEFAULT '📁',
    description TEXT NOT NULL DEFAULT '',
    extraction_schema  TEXT DEFAULT '{}',
    output_template    TEXT DEFAULT '',
    is_builtin  INTEGER DEFAULT 0,
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    item_count  INTEGER DEFAULT 0
);
"""

_DEFAULT_FOLDERS = [
    ("ai_tools", "AI & Claude Tools", "For AI tools, GitHub repos, MCP servers", "🤖"),
    ("wishlist",  "Wishlist",          "Products and items to buy",               "🛒"),
    ("quotes",    "Quotes",            "Inspiring quotes and wisdom",             "💬"),
    ("food",      "Food & Restaurants","Restaurants, recipes, food content",      "🍽️"),
    ("travel",    "Travel",            "Destinations, tips, travel content",      "✈️"),
    ("custom",    "Custom",            "Uncategorized content",                   "📦"),
]


# ---------------------------------------------------------------------------
# Helper utilities
# ---------------------------------------------------------------------------

def _parse_json_field(value: Any, fallback: Any) -> Any:
    """Return parsed JSON from *value*, or *fallback* on failure / None."""
    if value is None:
        return fallback
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return fallback


def _row_to_dict(row: sqlite3.Row) -> dict:
    """Convert a sqlite3.Row to a plain dict."""
    return dict(row)


def _serialize(value: Any) -> Any:
    """Serialize dicts and lists to JSON strings for storage."""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return value


# ---------------------------------------------------------------------------
# Database class
# ---------------------------------------------------------------------------

class Database:
    """Thread-safe SQLite database wrapper for InstaAgent."""

    def __init__(self, db_path: str) -> None:
        """Initialize the database, create tables, and seed default folders."""
        self._db_path = db_path
        self._local = threading.local()

        # Create all tables in the primary thread connection
        conn = self._get_conn()
        conn.executescript(_DDL)
        conn.commit()

        self._seed_default_folders()

    # ------------------------------------------------------------------
    # Connection management
    # ------------------------------------------------------------------

    def _get_conn(self) -> sqlite3.Connection:
        """Return a thread-local connection with row_factory set."""
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(
                self._db_path,
                check_same_thread=False,
                detect_types=sqlite3.PARSE_DECLTYPES | sqlite3.PARSE_COLNAMES,
            )
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            self._local.conn = conn
        return conn

    # ------------------------------------------------------------------
    # Item operations
    # ------------------------------------------------------------------

    def add_item(
        self,
        title: str,
        description: str,
        source_url: str,
        folder: str,
        username: str = None,
        media_type: str = None,
        extracted_data: dict = None,
        tags: list = None,
        thumbnail_path: str = None,
    ) -> int:
        """Insert a new item and return its id.

        Raises ValueError if the URL already exists in the database.
        """
        if self.item_exists(source_url):
            raise ValueError(f"URL already exists in database: {source_url}")

        conn = self._get_conn()
        cur = conn.execute(
            """
            INSERT INTO items
                (title, description, source_url, folder, username, media_type,
                 extracted_data, tags, thumbnail_path, processed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                title,
                description,
                source_url,
                folder,
                username,
                media_type,
                json.dumps(extracted_data or {}, ensure_ascii=False),
                json.dumps(tags or [], ensure_ascii=False),
                thumbnail_path,
                datetime.utcnow().isoformat(),
            ),
        )
        conn.commit()

        # Keep folder item_count in sync
        conn.execute(
            "UPDATE folders SET item_count = item_count + 1 WHERE name = ?",
            (folder,),
        )
        conn.commit()

        return cur.lastrowid

    def get_item(self, item_id: int) -> Optional[dict]:
        """Return a single item dict with JSON fields parsed, or None."""
        conn = self._get_conn()
        row = conn.execute(
            "SELECT * FROM items WHERE id = ?", (item_id,)
        ).fetchone()
        if row is None:
            return None
        item = _row_to_dict(row)
        item["extracted_data"] = _parse_json_field(item.get("extracted_data"), {})
        item["tags"] = _parse_json_field(item.get("tags"), [])
        return item

    def get_items(
        self,
        folder: str = None,
        status: str = "active",
        limit: int = 100,
        offset: int = 0,
        search: str = None,
    ) -> list:
        """Return a list of item dicts matching the given filters.

        *search* is matched (case-insensitively) against title, description,
        and the tags JSON blob.
        """
        conn = self._get_conn()

        conditions = []
        params: list = []

        if status is not None:
            conditions.append("status = ?")
            params.append(status)

        if folder is not None:
            conditions.append("folder = ?")
            params.append(folder)

        if search:
            pattern = f"%{search}%"
            conditions.append(
                "(title LIKE ? OR description LIKE ? OR tags LIKE ?)"
            )
            params.extend([pattern, pattern, pattern])

        where_clause = ("WHERE " + " AND ".join(conditions)) if conditions else ""
        params.extend([limit, offset])

        rows = conn.execute(
            f"""
            SELECT * FROM items
            {where_clause}
            ORDER BY created_at DESC
            LIMIT ? OFFSET ?
            """,
            params,
        ).fetchall()

        result = []
        for row in rows:
            item = _row_to_dict(row)
            item["extracted_data"] = _parse_json_field(item.get("extracted_data"), {})
            item["tags"] = _parse_json_field(item.get("tags"), [])
            result.append(item)

        return result

    def update_item(self, item_id: int, **kwargs) -> bool:
        """Update item fields.

        Dicts and lists are serialized to JSON automatically.
        The *updated_at* field is always refreshed.
        Returns True if a row was modified.
        """
        if not kwargs:
            return False

        # Serialize complex types
        serialized = {k: _serialize(v) for k, v in kwargs.items()}
        serialized["updated_at"] = datetime.utcnow().isoformat()

        set_clause = ", ".join(f"{col} = ?" for col in serialized)
        values = list(serialized.values()) + [item_id]

        conn = self._get_conn()
        cur = conn.execute(
            f"UPDATE items SET {set_clause} WHERE id = ?",
            values,
        )
        conn.commit()
        return cur.rowcount > 0

    def delete_item(self, item_id: int) -> bool:
        """Soft-delete an item by setting status to 'deleted'.

        Returns True if a row was affected.
        """
        conn = self._get_conn()
        cur = conn.execute(
            "UPDATE items SET status = 'deleted', updated_at = ? WHERE id = ?",
            (datetime.utcnow().isoformat(), item_id),
        )
        conn.commit()
        return cur.rowcount > 0

    def item_exists(self, source_url: str) -> bool:
        """Return True if *source_url* is already stored (any status)."""
        conn = self._get_conn()
        row = conn.execute(
            "SELECT 1 FROM items WHERE source_url = ? LIMIT 1",
            (source_url,),
        ).fetchone()
        return row is not None

    # ------------------------------------------------------------------
    # Folder operations
    # ------------------------------------------------------------------

    def get_folders(self) -> list:
        """Return all folders with live item counts recomputed from the items table."""
        conn = self._get_conn()
        rows = conn.execute(
            """
            SELECT f.id, f.name, f.display_name, f.description, f.icon,
                   f.created_at,
                   COUNT(i.id) AS item_count
            FROM folders f
            LEFT JOIN items i ON i.folder = f.name AND i.status = 'active'
            GROUP BY f.id
            ORDER BY f.name
            """
        ).fetchall()
        return [_row_to_dict(r) for r in rows]

    def ensure_folder(
        self,
        name: str,
        display_name: str,
        description: str = "",
        icon: str = "📁",
    ) -> None:
        """Insert the folder if it does not exist; update display fields if it does."""
        conn = self._get_conn()
        conn.execute(
            """
            INSERT INTO folders (name, display_name, description, icon)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(name) DO UPDATE SET
                display_name = excluded.display_name,
                description  = excluded.description,
                icon         = excluded.icon
            """,
            (name, display_name, description, icon),
        )
        conn.commit()

    # ------------------------------------------------------------------
    # Processing log
    # ------------------------------------------------------------------

    def log_processing(
        self,
        item_id: int,
        stage: str,
        status: str,
        message: str = "",
        duration_ms: int = 0,
    ) -> None:
        """Append an entry to the processing_log table."""
        conn = self._get_conn()
        conn.execute(
            """
            INSERT INTO processing_log (item_id, stage, status, message, duration_ms)
            VALUES (?, ?, ?, ?, ?)
            """,
            (item_id, stage, status, message, duration_ms),
        )
        conn.commit()

    def get_processing_log(self, item_id: int) -> list:
        """Return the processing history for *item_id*, oldest first."""
        conn = self._get_conn()
        rows = conn.execute(
            "SELECT * FROM processing_log WHERE item_id = ? ORDER BY created_at ASC",
            (item_id,),
        ).fetchall()
        return [_row_to_dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Statistics
    # ------------------------------------------------------------------

    def get_stats(self) -> dict:
        """Return aggregate statistics.

        Returns a dict with keys:
          total        – total active item count
          by_folder    – {folder_name: count}
          recent       – last 5 active items (full dicts)
          total_tags   – number of unique tags across all active items
        """
        conn = self._get_conn()

        total_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM items WHERE status = 'active'"
        ).fetchone()
        total = total_row["cnt"] if total_row else 0

        folder_rows = conn.execute(
            """
            SELECT folder, COUNT(*) AS cnt
            FROM items
            WHERE status = 'active'
            GROUP BY folder
            """
        ).fetchall()
        by_folder = {r["folder"]: r["cnt"] for r in folder_rows}

        recent_rows = conn.execute(
            """
            SELECT * FROM items
            WHERE status = 'active'
            ORDER BY created_at DESC
            LIMIT 5
            """
        ).fetchall()
        recent = []
        for row in recent_rows:
            item = _row_to_dict(row)
            item["extracted_data"] = _parse_json_field(item.get("extracted_data"), {})
            item["tags"] = _parse_json_field(item.get("tags"), [])
            recent.append(item)

        # Count unique tags by deserializing every tags field
        tag_rows = conn.execute(
            "SELECT tags FROM items WHERE status = 'active'"
        ).fetchall()
        unique_tags: set = set()
        for row in tag_rows:
            for tag in _parse_json_field(row["tags"], []):
                if tag:
                    unique_tags.add(tag)

        return {
            "total": total,
            "by_folder": by_folder,
            "recent": recent,
            "total_tags": len(unique_tags),
        }

    # ------------------------------------------------------------------
    # Tag operations
    # ------------------------------------------------------------------

    def add_tags(self, item_id: int, tags: list) -> None:
        """Merge *tags* into the item's existing tags, deduplicated."""
        conn = self._get_conn()
        row = conn.execute(
            "SELECT tags FROM items WHERE id = ?", (item_id,)
        ).fetchone()
        if row is None:
            return

        existing: list = _parse_json_field(row["tags"], [])
        merged = list(dict.fromkeys(existing + [str(t) for t in tags if t]))

        conn.execute(
            "UPDATE items SET tags = ?, updated_at = ? WHERE id = ?",
            (
                json.dumps(merged, ensure_ascii=False),
                datetime.utcnow().isoformat(),
                item_id,
            ),
        )
        conn.commit()

    def get_all_tags(self) -> list:
        """Return all unique tags across active items with their occurrence counts.

        Each entry is a dict: {'tag': str, 'count': int}, sorted by count desc.
        """
        conn = self._get_conn()
        rows = conn.execute(
            "SELECT tags FROM items WHERE status = 'active'"
        ).fetchall()

        tag_counts: dict = {}
        for row in rows:
            for tag in _parse_json_field(row["tags"], []):
                tag = str(tag).strip()
                if tag:
                    tag_counts[tag] = tag_counts.get(tag, 0) + 1

        return sorted(
            [{"tag": t, "count": c} for t, c in tag_counts.items()],
            key=lambda x: x["count"],
            reverse=True,
        )

    # ------------------------------------------------------------------
    # Pattern operations
    # ------------------------------------------------------------------

    def save_pattern(self, folder: str, keywords: list, confidence: float) -> None:
        """Persist a learned categorization pattern for *folder*."""
        conn = self._get_conn()
        conn.execute(
            """
            INSERT INTO patterns (folder, keywords, confidence)
            VALUES (?, ?, ?)
            """,
            (folder, json.dumps(keywords, ensure_ascii=False), confidence),
        )
        conn.commit()

    def get_patterns(self) -> list:
        """Return all patterns with the keywords field parsed from JSON."""
        conn = self._get_conn()
        rows = conn.execute(
            "SELECT * FROM patterns ORDER BY confidence DESC"
        ).fetchall()
        result = []
        for row in rows:
            p = _row_to_dict(row)
            p["keywords"] = _parse_json_field(p.get("keywords"), [])
            result.append(p)
        return result

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _seed_default_folders(self) -> None:
        """Ensure all built-in folders exist in the database."""
        for name, display_name, description, icon in _DEFAULT_FOLDERS:
            self.ensure_folder(name, display_name, description, icon)

    # ------------------------------------------------------------------
    # Agent definition operations
    # ------------------------------------------------------------------

    def get_agent_definitions(self) -> list:
        """Return all agent definitions ordered by is_builtin desc, then name."""
        conn = self._get_conn()
        rows = conn.execute(
            "SELECT * FROM agent_definitions ORDER BY is_builtin DESC, name ASC"
        ).fetchall()
        result = []
        for row in rows:
            d = _row_to_dict(row)
            d["extraction_schema"] = _parse_json_field(d.get("extraction_schema"), {})
            result.append(d)
        return result

    def get_agent_definition_by_slug(self, slug: str) -> Optional[dict]:
        """Return a single agent definition by slug, or None."""
        conn = self._get_conn()
        row = conn.execute(
            "SELECT * FROM agent_definitions WHERE slug = ?", (slug,)
        ).fetchone()
        if row is None:
            return None
        d = _row_to_dict(row)
        d["extraction_schema"] = _parse_json_field(d.get("extraction_schema"), {})
        return d

    def upsert_agent_definition(
        self,
        slug: str,
        name: str,
        icon_emoji: str = "📁",
        description: str = "",
        extraction_schema: Any = None,
        output_template: str = "",
        is_builtin: int = 0,
    ) -> int:
        """Insert or update an agent definition. Returns the row id."""
        schema_str = _serialize(extraction_schema or {})
        conn = self._get_conn()
        cur = conn.execute(
            """
            INSERT INTO agent_definitions
                (slug, name, icon_emoji, description, extraction_schema, output_template, is_builtin)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(slug) DO UPDATE SET
                name              = excluded.name,
                icon_emoji        = excluded.icon_emoji,
                description       = excluded.description,
                extraction_schema = excluded.extraction_schema,
                output_template   = excluded.output_template,
                is_builtin        = excluded.is_builtin
            """,
            (slug, name, icon_emoji, description, schema_str, output_template, is_builtin),
        )
        conn.commit()
        # Fetch id (INSERT returns lastrowid; UPDATE doesn't — look it up)
        if cur.lastrowid:
            return cur.lastrowid
        row = conn.execute(
            "SELECT id FROM agent_definitions WHERE slug = ?", (slug,)
        ).fetchone()
        return row["id"] if row else -1

    def update_agent_definition(self, agent_id: int, **kwargs) -> bool:
        """Update agent definition fields. Returns True if a row was modified."""
        if not kwargs:
            return False
        serialized = {k: _serialize(v) for k, v in kwargs.items()}
        set_clause = ", ".join(f"{col} = ?" for col in serialized)
        values = list(serialized.values()) + [agent_id]
        conn = self._get_conn()
        cur = conn.execute(
            f"UPDATE agent_definitions SET {set_clause} WHERE id = ?",
            values,
        )
        conn.commit()
        return cur.rowcount > 0

    def delete_agent_definition(self, agent_id: int) -> bool:
        """Delete an agent definition (only non-builtins). Returns True if deleted."""
        conn = self._get_conn()
        cur = conn.execute(
            "DELETE FROM agent_definitions WHERE id = ? AND is_builtin = 0",
            (agent_id,),
        )
        conn.commit()
        return cur.rowcount > 0

    def increment_agent_item_count(self, slug: str) -> None:
        """Increment item_count for the given agent slug."""
        conn = self._get_conn()
        conn.execute(
            "UPDATE agent_definitions SET item_count = item_count + 1 WHERE slug = ?",
            (slug,),
        )
        conn.commit()
