"""Storage abstraction (SQLite + optional remote snapshot sync) and timezone helpers."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Sequence
from zoneinfo import ZoneInfo

from core.migrations import run_migrations

DEFAULT_DB_PATH = os.environ.get("PLACEMENTPRO_DB", "placementpro.db")
DEFAULT_TIMEZONE = "Asia/Kolkata"


def get_zoneinfo(tz_name: str | None = None) -> ZoneInfo:
    """Return a ZoneInfo object, falling back to Asia/Kolkata if invalid."""
    try:
        return ZoneInfo(tz_name or DEFAULT_TIMEZONE)
    except Exception:
        return ZoneInfo(DEFAULT_TIMEZONE)


def now_tz(tz_name: str | None = None) -> datetime:
    """Return current server-side datetime in the configured timezone."""
    return datetime.now(timezone.utc).astimezone(get_zoneinfo(tz_name))


def today_str(tz_name: str | None = None) -> str:
    """Return YYYY-MM-DD for today in the configured timezone."""
    return now_tz(tz_name).strftime("%Y-%m-%d")


def now_utc_iso() -> str:
    """Return current server UTC ISO-8601 string."""
    return datetime.now(timezone.utc).isoformat()


class Storage:
    """Thread-safe SQLite storage wrapper with schema migrations."""

    def __init__(self, db_path: str | Path = DEFAULT_DB_PATH) -> None:
        self.db_path = str(db_path)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON;")
        try:
            self._conn.execute("PRAGMA journal_mode = WAL;")
        except sqlite3.OperationalError:
            pass
        run_migrations(self._conn)

    @property
    def conn(self) -> sqlite3.Connection:
        return self._conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Run statements inside an atomic SQLite transaction."""
        try:
            self._conn.execute("BEGIN")
            yield self._conn
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    def query_all(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        """Execute a SELECT and return all rows as dicts."""
        cur = self._conn.execute(sql, params)
        return [dict(row) for row in cur.fetchall()]

    def query_one(self, sql: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
        """Execute a SELECT and return the first row as a dict or None."""
        cur = self._conn.execute(sql, params)
        row = cur.fetchone()
        return dict(row) if row is not None else None

    def execute(
        self, sql: str, params: Sequence[Any] = (), commit: bool = True
    ) -> sqlite3.Cursor:
        """Execute an INSERT/UPDATE/DELETE statement."""
        cur = self._conn.execute(sql, params)
        if commit:
            self._conn.commit()
        return cur

    def executemany(
        self, sql: str, seq_of_params: Sequence[Sequence[Any]], commit: bool = True
    ) -> sqlite3.Cursor:
        """Execute a parameterized statement for many rows."""
        cur = self._conn.executemany(sql, seq_of_params)
        if commit:
            self._conn.commit()
        return cur

    def close(self) -> None:
        self._conn.close()


def get_remote_status() -> dict[str, Any]:
    """Check if optional remote storage (Supabase or GitHub Gist) is configured in st.secrets."""
    status = {"configured": False, "provider": "Local SQLite", "details": "Using local SQLite only"}
    try:
        import streamlit as st

        secrets = getattr(st, "secrets", {})
        if "supabase" in secrets and secrets["supabase"].get("url") and secrets["supabase"].get("key"):
            return {
                "configured": True,
                "provider": "Supabase",
                "details": "Supabase credentials detected in st.secrets",
            }
        if "github_gist" in secrets and secrets["github_gist"].get("token") and secrets["github_gist"].get("gist_id"):
            return {
                "configured": True,
                "provider": "GitHub Gist",
                "details": "Private GitHub Gist credentials detected in st.secrets",
            }
    except Exception:
        pass
    return status


def sync_backup_to_remote(backup_json: str, username: str) -> tuple[bool, str]:
    """Push JSON backup snapshot to configured remote provider if credentials exist."""
    try:
        import requests
        import streamlit as st

        secrets = getattr(st, "secrets", {})
        if "github_gist" in secrets:
            token = secrets["github_gist"].get("token")
            gist_id = secrets["github_gist"].get("gist_id")
            if token and gist_id:
                resp = requests.patch(
                    f"https://api.github.com/gists/{gist_id}",
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Accept": "application/vnd.github+json",
                    },
                    json={
                        "files": {
                            f"placementpro_{username}_backup.json": {"content": backup_json}
                        }
                    },
                    timeout=10,
                )
                if resp.status_code in (200, 201):
                    return True, "Synced snapshot to private GitHub Gist."
                return False, f"GitHub Gist sync failed ({resp.status_code})."

        if "supabase" in secrets:
            url = secrets["supabase"].get("url", "").rstrip("/")
            key = secrets["supabase"].get("key", "")
            table = secrets["supabase"].get("table", "placementpro_backups")
            if url and key:
                resp = requests.post(
                    f"{url}/rest/v1/{table}",
                    headers={
                        "apikey": key,
                        "Authorization": f"Bearer {key}",
                        "Content-Type": "application/json",
                        "Prefer": "resolution=merge-duplicates",
                    },
                    json={"username": username, "payload": backup_json, "updated_at": now_utc_iso()},
                    timeout=10,
                )
                if resp.status_code in (200, 201, 204):
                    return True, "Synced snapshot to Supabase."
                return False, f"Supabase sync failed ({resp.status_code})."
    except Exception as exc:
        return False, f"Remote sync skipped: {exc}"
    return False, "No remote storage configured."
