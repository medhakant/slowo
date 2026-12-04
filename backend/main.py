"""FastAPI backend for Słowo — mobile-first Polish vocabulary trainer."""

from __future__ import annotations

import io
import json
import sqlite3
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .database import db_session, init_db, row_to_word, today_date_str, utc_now_iso
from .srs import (
    MASTERY_LABELS,
    build_quiz_session,
    check_typed_polish,
    format_interval_label,
    normalize_answer,
    record_answer,
)

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Słowo — Polish Vocabulary Trainer", lifespan=lifespan)


# --- Pydantic Schemas ---


class QuizStartRequest(BaseModel):
    level: Literal["ALL", "A1", "A2", "B1", "B2"] = "ALL"
    mode: Literal["smart", "meaning", "fill_blank", "synonym", "type_pl"] = "smart"
    count: int = Field(default=10, ge=3, le=25)
    focus: Literal["balanced", "weak", "new"] = "balanced"


class QuizAnswerRequest(BaseModel):
    word_id: int
    quiz_type: str
    user_answer: str
    expected_answer: str
    hint_used: bool = False


class QuizCompleteRequest(BaseModel):
    mode: str
    level_filter: str
    total_questions: int = Field(ge=1)
    correct_answers: int = Field(ge=0)
    score: int = Field(ge=0)
    xp_earned: int = Field(ge=0)


class CustomWordRequest(BaseModel):
    polish: str = Field(min_length=1, max_length=120)
    english: str = Field(min_length=1, max_length=200)
    level: Literal["A1", "A2", "B1", "B2"] = "B1"
    pos: str = Field(default="noun", max_length=40)
    category: str = Field(default="Custom", max_length=60)
    grammar_note: str = Field(default="", max_length=200)
    example_pl: str = Field(default="", max_length=300)
    example_blank: str = Field(default="", max_length=120)
    example_en: str = Field(default="", max_length=300)
    synonyms: list[str] = Field(default_factory=list)


class SettingsUpdateRequest(BaseModel):
    daily_goal: int = Field(ge=5, le=100)


# --- API Endpoints ---


@app.get("/api/health")
def health():
    with db_session() as conn:
        count = conn.execute("SELECT COUNT(*) FROM words").fetchone()[0]
    return {"status": "ok", "words": count}


@app.get("/api/overview")
def get_overview():
    now_iso = utc_now_iso()
    today = today_date_str()
    with db_session() as conn:
        stats_row = conn.execute("SELECT * FROM user_stats WHERE id = 1").fetchone()
        stats = dict(stats_row)
        stats["today_count"] = (
            stats["today_count"] if stats.get("today_date") == today else 0
        )

        # Overall counts
        total_words = conn.execute("SELECT COUNT(*) FROM words").fetchone()[0]
        due_count = conn.execute(
            "SELECT COUNT(*) FROM user_progress WHERE next_review_at <= ?",
            (now_iso,),
        ).fetchone()[0]
        struggling_count = conn.execute(
            "SELECT COUNT(*) FROM user_progress WHERE struggle_score >= 1.5",
        ).fetchone()[0]
        mastered_count = conn.execute(
            "SELECT COUNT(*) FROM user_progress WHERE mastery >= 4",
        ).fetchone()[0]
        seen_count = conn.execute("SELECT COUNT(*) FROM user_progress").fetchone()[0]
        learning_count = max(0, seen_count - mastered_count)
        new_count = max(0, total_words - seen_count)

        totals_row = conn.execute(
            "SELECT COALESCE(SUM(correct_count), 0) AS c, COALESCE(SUM(wrong_count), 0) AS w FROM user_progress"
        ).fetchone()
        total_answers = totals_row["c"] + totals_row["w"]
        accuracy = round((totals_row["c"] / total_answers) * 100) if total_answers else 0

        # Per-CEFR breakdown
        level_rows = conn.execute(
            """
            SELECT
                w.level,
                COUNT(*) AS total,
                SUM(CASE WHEN p.word_id IS NOT NULL AND p.mastery >= 4 THEN 1 ELSE 0 END) AS mastered,
                SUM(CASE WHEN p.word_id IS NOT NULL AND p.mastery < 4 THEN 1 ELSE 0 END) AS learning,
                SUM(CASE WHEN p.next_review_at IS NOT NULL AND p.next_review_at <= ? THEN 1 ELSE 0 END) AS due
            FROM words w
            LEFT JOIN user_progress p ON p.word_id = w.id
            GROUP BY w.level
            """,
            (now_iso,),
        ).fetchall()
        levels_map = {r["level"]: dict(r) for r in level_rows}
        levels = [
            levels_map.get(
                lvl,
                {"level": lvl, "total": 0, "mastered": 0, "learning": 0, "due": 0},
            )
            for lvl in ("A1", "A2", "B1", "B2")
        ]

        # Top struggling words
        weak_rows = conn.execute(
            """
            SELECT w.id, w.polish, w.english, w.level, w.pos,
                   p.mastery, p.wrong_count, p.correct_count, p.struggle_score, p.interval_days
            FROM user_progress p
            JOIN words w ON w.id = p.word_id
            WHERE p.struggle_score > 0 OR p.wrong_count > 0
            ORDER BY p.struggle_score DESC, p.wrong_count DESC
            LIMIT 8
            """
        ).fetchall()
        weak_words = [
            {
                **dict(r),
                "mastery_label": MASTERY_LABELS.get(r["mastery"], "Learning"),
                "next_review_label": format_interval_label(r["interval_days"]),
            }
            for r in weak_rows
        ]

        # Recent quiz history
        session_rows = conn.execute(
            """
            SELECT * FROM quiz_sessions
            ORDER BY id DESC
            LIMIT 10
            """
        ).fetchall()
        recent_sessions = [dict(r) for r in session_rows]

    return {
        "stats": stats,
        "summary": {
            "total_words": total_words,
            "due_count": due_count,
            "struggling_count": struggling_count,
            "mastered_count": mastered_count,
            "learning_count": learning_count,
            "new_count": new_count,
            "accuracy": accuracy,
            "total_answers": total_answers,
        },
        "levels": levels,
        "weak_words": weak_words,
        "recent_sessions": recent_sessions,
    }


@app.post("/api/quiz/start")
def start_quiz(req: QuizStartRequest):
    with db_session() as conn:
        questions = build_quiz_session(
            conn,
            level=req.level,
            mode=req.mode,
            count=req.count,
            focus=req.focus,
        )
    if not questions:
        raise HTTPException(status_code=404, detail="No words available for this filter.")
    return {"questions": questions, "mode": req.mode, "level": req.level}


@app.post("/api/quiz/answer")
def submit_answer(req: QuizAnswerRequest):
    diacritic_warning = False
    if req.quiz_type == "type_pl":
        result = check_typed_polish(req.user_answer, req.expected_answer)
        is_correct = result["is_correct"]
        diacritic_warning = result["diacritic_warning"]
    else:
        is_correct = normalize_answer(req.user_answer) == normalize_answer(
            req.expected_answer
        )

    with db_session() as conn:
        word_row = conn.execute(
            "SELECT * FROM words WHERE id = ?", (req.word_id,)
        ).fetchone()
        if not word_row:
            raise HTTPException(status_code=404, detail="Word not found.")
        srs = record_answer(
            conn,
            word_id=req.word_id,
            is_correct=is_correct,
            quiz_type=req.quiz_type,
            hint_used=req.hint_used,
            diacritic_warning=diacritic_warning,
        )
        word = row_to_word(word_row)

    return {
        "is_correct": is_correct,
        "diacritic_warning": diacritic_warning,
        "srs": srs,
        "word": word,
    }


@app.post("/api/quiz/complete")
def complete_quiz(req: QuizCompleteRequest):
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO quiz_sessions (
                mode, level_filter, total_questions, correct_answers, score, xp_earned, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                req.mode,
                req.level_filter,
                req.total_questions,
                req.correct_answers,
                req.score,
                req.xp_earned,
                utc_now_iso(),
            ),
        )
    return {"saved": True}


@app.get("/api/words")
def list_words(
    level: str = Query(default="ALL"),
    status: str = Query(default="all"),
    search: str = Query(default=""),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    conditions: list[str] = []
    params: list[object] = []

    if level in ("A1", "A2", "B1", "B2"):
        conditions.append("w.level = ?")
        params.append(level)

    if status == "new":
        conditions.append("p.word_id IS NULL")
    elif status == "learning":
        conditions.append("p.word_id IS NOT NULL AND p.mastery < 4")
    elif status == "mastered":
        conditions.append("p.word_id IS NOT NULL AND p.mastery >= 4")
    elif status == "struggling":
        conditions.append("p.struggle_score >= 1.5")
    elif status == "custom":
        conditions.append("w.is_custom = 1")

    if search.strip():
        q = f"%{search.strip()}%"
        conditions.append(
            "(w.polish LIKE ? OR w.english LIKE ? OR w.category LIKE ? OR w.synonyms_json LIKE ?)"
        )
        params.extend([q, q, q, q])

    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    with db_session() as conn:
        total = conn.execute(
            f"""
            SELECT COUNT(*)
            FROM words w
            LEFT JOIN user_progress p ON p.word_id = w.id
            {where_sql}
            """,
            params,
        ).fetchone()[0]

        rows = conn.execute(
            f"""
            SELECT w.*,
                   COALESCE(p.mastery, 0) AS mastery,
                   COALESCE(p.correct_count, 0) AS correct_count,
                   COALESCE(p.wrong_count, 0) AS wrong_count,
                   COALESCE(p.struggle_score, 0.0) AS struggle_score,
                   COALESCE(p.interval_days, 0.0) AS interval_days,
                   p.next_review_at
            FROM words w
            LEFT JOIN user_progress p ON p.word_id = w.id
            {where_sql}
            ORDER BY
                CASE w.level WHEN 'A1' THEN 1 WHEN 'A2' THEN 2 WHEN 'B1' THEN 3 ELSE 4 END,
                w.polish COLLATE NOCASE ASC
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        ).fetchall()

    items = []
    for r in rows:
        d = dict(r)
        d["synonyms"] = json.loads(d.pop("synonyms_json", "[]") or "[]")
        d["mastery_label"] = MASTERY_LABELS.get(d["mastery"], "New")
        d["next_review_label"] = (
            format_interval_label(d["interval_days"])
            if d["next_review_at"]
            else "Not studied"
        )
        items.append(d)

    return {"total": total, "words": items}


@app.post("/api/words", status_code=201)
def create_custom_word(req: CustomWordRequest):
    polish = req.polish.strip()
    english = req.english.strip()
    example_pl = req.example_pl.strip()
    example_blank = req.example_blank.strip()
    if example_pl and not example_blank and polish.lower() in example_pl.lower():
        idx = example_pl.lower().index(polish.lower())
        example_blank = example_pl[idx : idx + len(polish)]
    synonyms = [s.strip() for s in req.synonyms if s.strip()]

    try:
        with db_session() as conn:
            cur = conn.execute(
                """
                INSERT INTO words (
                    polish, english, level, pos, category, grammar_note,
                    example_pl, example_blank, example_en, synonyms_json, is_custom, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    polish,
                    english,
                    req.level,
                    req.pos.strip() or "noun",
                    req.category.strip() or "Custom",
                    req.grammar_note.strip(),
                    example_pl,
                    example_blank,
                    req.example_en.strip(),
                    json.dumps(synonyms, ensure_ascii=False),
                    utc_now_iso(),
                ),
            )
            word_row = conn.execute(
                "SELECT * FROM words WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
    except sqlite3.IntegrityError:
        raise HTTPException(
            status_code=409,
            detail=f"The word '{polish}' already exists in your lexicon.",
        )

    return {"word": row_to_word(word_row)}


@app.post("/api/words/import", status_code=201)
def import_words(words: list[CustomWordRequest]):
    """Bulk-import custom Polish words, skipping duplicates cleanly."""
    inserted = 0
    skipped = 0
    now = utc_now_iso()
    with db_session() as conn:
        for req in words:
            polish = req.polish.strip()
            english = req.english.strip()
            if not polish or not english:
                skipped += 1
                continue
            example_pl = req.example_pl.strip()
            example_blank = req.example_blank.strip()
            if example_pl and not example_blank and polish.lower() in example_pl.lower():
                idx = example_pl.lower().index(polish.lower())
                example_blank = example_pl[idx : idx + len(polish)]
            synonyms = [s.strip() for s in req.synonyms if s.strip()]
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO words (
                    polish, english, level, pos, category, grammar_note,
                    example_pl, example_blank, example_en, synonyms_json, is_custom, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    polish,
                    english,
                    req.level,
                    req.pos.strip() or "noun",
                    req.category.strip() or "Custom",
                    req.grammar_note.strip(),
                    example_pl,
                    example_blank,
                    req.example_en.strip(),
                    json.dumps(synonyms, ensure_ascii=False),
                    now,
                ),
            )
            if cur.rowcount > 0:
                inserted += 1
            else:
                skipped += 1
    return {"inserted": inserted, "skipped": skipped}


@app.post("/api/words/{word_id}/reset")
def reset_word_progress(word_id: int):
    with db_session() as conn:
        conn.execute("DELETE FROM user_progress WHERE word_id = ?", (word_id,))
    return {"reset": True, "word_id": word_id}


@app.delete("/api/words/{word_id}")
def delete_custom_word(word_id: int):
    with db_session() as conn:
        row = conn.execute(
            "SELECT is_custom FROM words WHERE id = ?", (word_id,)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Word not found.")
        if not row["is_custom"]:
            raise HTTPException(
                status_code=400, detail="Built-in A1–B2 words cannot be deleted."
            )
        conn.execute("DELETE FROM words WHERE id = ?", (word_id,))
    return {"deleted": True, "word_id": word_id}


@app.patch("/api/settings")
def update_settings(req: SettingsUpdateRequest):
    with db_session() as conn:
        conn.execute(
            "UPDATE user_stats SET daily_goal = ? WHERE id = 1", (req.daily_goal,)
        )
    return {"daily_goal": req.daily_goal}


@app.get("/api/export")
def export_backup():
    with db_session() as conn:
        stats = dict(conn.execute("SELECT * FROM user_stats WHERE id = 1").fetchone())
        progress = [
            dict(r)
            for r in conn.execute(
                """
                SELECT w.polish, p.*
                FROM user_progress p
                JOIN words w ON w.id = p.word_id
                """
            ).fetchall()
        ]
        custom_words = [
            row_to_word(r)
            for r in conn.execute("SELECT * FROM words WHERE is_custom = 1").fetchall()
        ]
        sessions = [
            dict(r) for r in conn.execute("SELECT * FROM quiz_sessions").fetchall()
        ]
    return JSONResponse(
        content={
            "exported_at": utc_now_iso(),
            "stats": stats,
            "progress": progress,
            "custom_words": custom_words,
            "sessions": sessions,
        },
        headers={
            "Content-Disposition": 'attachment; filename="slowo-backup.json"'
        },
    )


@app.get("/api/download-source")
def download_source_zip():
    """Download a clean ZIP of the Słowo project (ready for Mac / Raspberry Pi Docker)."""
    project_root = Path(__file__).resolve().parent.parent
    skip_dirs = {".venv", "__pycache__", "data", ".git"}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(project_root.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(project_root)
            if any(part in skip_dirs for part in rel.parts):
                continue
            if path.suffix in {".pyc", ".db", ".db-wal", ".db-shm"}:
                continue
            zf.write(path, arcname=f"slowo/{rel.as_posix()}")
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="slowo.zip"'},
    )


# --- Frontend Static Serving ---


if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/", include_in_schema=False)
def serve_index():
    index_file = FRONTEND_DIR / "index.html"
    if not index_file.exists():
        return {"message": "Słowo API is running. Frontend not built yet."}
    return FileResponse(index_file)


@app.get("/manifest.json", include_in_schema=False)
def serve_manifest():
    return FileResponse(FRONTEND_DIR / "manifest.json", media_type="application/manifest+json")


@app.get("/icon.svg", include_in_schema=False)
def serve_icon():
    return FileResponse(FRONTEND_DIR / "icon.svg", media_type="image/svg+xml")
