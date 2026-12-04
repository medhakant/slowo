"""SQLite database layer for Słowo (single-user, WAL mode, Docker volume friendly)."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from .vocab_data import ALL_WORDS

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "vocab.db"


def get_db_path() -> Path:
    env_path = os.environ.get("DB_PATH")
    path = Path(env_path) if env_path else DEFAULT_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def today_date_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn


@contextmanager
def db_session(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS words (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    polish TEXT NOT NULL UNIQUE,
    english TEXT NOT NULL,
    level TEXT NOT NULL CHECK (level IN ('A1', 'A2', 'B1', 'B2')),
    pos TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'Everyday',
    grammar_note TEXT NOT NULL DEFAULT '',
    example_pl TEXT NOT NULL DEFAULT '',
    example_blank TEXT NOT NULL DEFAULT '',
    example_en TEXT NOT NULL DEFAULT '',
    synonyms_json TEXT NOT NULL DEFAULT '[]',
    is_custom INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_words_level ON words(level);
CREATE INDEX IF NOT EXISTS idx_words_pos ON words(pos);

CREATE TABLE IF NOT EXISTS user_progress (
    word_id INTEGER PRIMARY KEY REFERENCES words(id) ON DELETE CASCADE,
    mastery INTEGER NOT NULL DEFAULT 0,
    ease_factor REAL NOT NULL DEFAULT 2.5,
    interval_days REAL NOT NULL DEFAULT 0.0,
    repetitions INTEGER NOT NULL DEFAULT 0,
    correct_count INTEGER NOT NULL DEFAULT 0,
    wrong_count INTEGER NOT NULL DEFAULT 0,
    struggle_score REAL NOT NULL DEFAULT 0.0,
    last_quiz_type TEXT NOT NULL DEFAULT '',
    last_reviewed_at TEXT,
    next_review_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_progress_next_review ON user_progress(next_review_at);
CREATE INDEX IF NOT EXISTS idx_progress_struggle ON user_progress(struggle_score DESC);

CREATE TABLE IF NOT EXISTS quiz_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mode TEXT NOT NULL,
    level_filter TEXT NOT NULL,
    total_questions INTEGER NOT NULL,
    correct_answers INTEGER NOT NULL,
    score INTEGER NOT NULL,
    xp_earned INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_stats (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    total_xp INTEGER NOT NULL DEFAULT 0,
    current_streak INTEGER NOT NULL DEFAULT 0,
    longest_streak INTEGER NOT NULL DEFAULT 0,
    last_practice_date TEXT,
    daily_goal INTEGER NOT NULL DEFAULT 15,
    today_count INTEGER NOT NULL DEFAULT 0,
    today_date TEXT
);
"""


def init_db(db_path: Path | None = None) -> None:
    """Create tables, singleton stats row, and idempotently seed A1-B2 vocabulary."""
    with db_session(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.execute(
            """
            INSERT OR IGNORE INTO user_stats
                (id, total_xp, current_streak, longest_streak, daily_goal, today_count, today_date)
            VALUES (1, 0, 0, 0, 15, 0, ?)
            """,
            (today_date_str(),),
        )
        now = utc_now_iso()
        conn.executemany(
            """
            INSERT OR IGNORE INTO words (
                polish, english, level, pos, category, grammar_note,
                example_pl, example_blank, example_en, synonyms_json, is_custom, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            [
                (
                    w["polish"],
                    w["english"],
                    w["level"],
                    w["pos"],
                    w["category"],
                    w["grammar_note"],
                    w["example_pl"],
                    w["example_blank"],
                    w["example_en"],
                    json.dumps(w["synonyms"], ensure_ascii=False),
                    now,
                )
                for w in ALL_WORDS
            ],
        )


def row_to_word(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["synonyms"] = json.loads(d.pop("synonyms_json", "[]") or "[]")
    return d
