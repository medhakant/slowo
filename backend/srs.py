"""Enki-style Spaced Repetition (SRS) engine and adaptive quiz generator."""

from __future__ import annotations

import json
import random
import sqlite3
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any

from .database import row_to_word, today_date_str, utc_now_iso

LEVEL_ORDER = {"A1": 1, "A2": 2, "B1": 3, "B2": 4}
MASTERY_LABELS = {
    0: "New",
    1: "Learning",
    2: "Familiar",
    3: "Practicing",
    4: "Strong",
    5: "Mastered",
}

POLISH_DIACRITICS_MAP = str.maketrans(
    "ąćęłńóśźżĄĆĘŁŃÓŚŹŻ",
    "acelnoszzACELNOSZZ",
)


def strip_polish_diacritics(text: str) -> str:
    return text.translate(POLISH_DIACRITICS_MAP)


def normalize_answer(text: str) -> str:
    cleaned = " ".join(text.strip().lower().split())
    return unicodedata.normalize("NFC", cleaned)


def format_interval_label(interval_days: float) -> str:
    if interval_days < 0.05:
        return "in ~15 min"
    if interval_days < 1.0:
        hours = max(1, round(interval_days * 24))
        return f"in {hours}h"
    days = round(interval_days)
    if days == 1:
        return "in 1 day"
    return f"in {days} days"


def check_typed_polish(user_input: str, expected: str) -> dict[str, Any]:
    """Compare typed Polish answer against expected, detecting diacritic-only typos."""
    norm_in = normalize_answer(user_input)
    norm_exp = normalize_answer(expected)
    if not norm_in:
        return {"is_correct": False, "diacritic_warning": False}
    if norm_in == norm_exp:
        return {"is_correct": True, "diacritic_warning": False}
    # Check if only Polish diacritics were missed (e.g. 'zolty' vs 'żółty')
    if strip_polish_diacritics(norm_in) == strip_polish_diacritics(norm_exp):
        return {"is_correct": True, "diacritic_warning": True}
    return {"is_correct": False, "diacritic_warning": False}


def record_answer(
    conn: sqlite3.Connection,
    word_id: int,
    is_correct: bool,
    quiz_type: str,
    hint_used: bool = False,
    diacritic_warning: bool = False,
) -> dict[str, Any]:
    """Update SRS state for a word and user daily stats after an answer."""
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat(timespec="seconds")

    row = conn.execute(
        "SELECT * FROM user_progress WHERE word_id = ?", (word_id,)
    ).fetchone()

    if row is None:
        mastery = 0
        ease = 2.5
        interval = 0.0
        reps = 0
        correct_count = 0
        wrong_count = 0
        struggle = 0.0
    else:
        mastery = row["mastery"]
        ease = row["ease_factor"]
        interval = row["interval_days"]
        reps = row["repetitions"]
        correct_count = row["correct_count"]
        wrong_count = row["wrong_count"]
        struggle = row["struggle_score"]

    if is_correct:
        reps += 1
        correct_count += 1
        struggle = max(0.0, round(struggle - (0.5 if hint_used else 0.85), 2))
        if reps == 1:
            interval = 1.0
        elif reps == 2:
            interval = 3.0
        elif reps == 3:
            interval = 7.0
        else:
            interval = min(120.0, round(max(interval, 7.0) * ease, 1))

        if hint_used or diacritic_warning:
            interval = max(0.5, round(interval * 0.7, 1))
        else:
            ease = min(3.0, round(ease + 0.1, 2))

        mastery = min(5, max(mastery, min(5, reps)))
    else:
        reps = 0
        wrong_count += 1
        struggle = min(10.0, round(struggle + 2.0, 2))
        ease = max(1.3, round(ease - 0.25, 2))
        interval = 0.01  # ~15 minutes -> resurfaces very quickly!
        mastery = max(1, mastery - 1) if mastery > 0 else 1

    next_review_dt = now_dt + timedelta(days=interval)
    next_review_iso = next_review_dt.isoformat(timespec="seconds")

    conn.execute(
        """
        INSERT INTO user_progress (
            word_id, mastery, ease_factor, interval_days, repetitions,
            correct_count, wrong_count, struggle_score, last_quiz_type,
            last_reviewed_at, next_review_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(word_id) DO UPDATE SET
            mastery = excluded.mastery,
            ease_factor = excluded.ease_factor,
            interval_days = excluded.interval_days,
            repetitions = excluded.repetitions,
            correct_count = excluded.correct_count,
            wrong_count = excluded.wrong_count,
            struggle_score = excluded.struggle_score,
            last_quiz_type = excluded.last_quiz_type,
            last_reviewed_at = excluded.last_reviewed_at,
            next_review_at = excluded.next_review_at
        """,
        (
            word_id,
            mastery,
            ease,
            interval,
            reps,
            correct_count,
            wrong_count,
            struggle,
            quiz_type,
            now_iso,
            next_review_iso,
        ),
    )

    # Update daily activity counter & streak
    today = today_date_str()
    stats = conn.execute("SELECT * FROM user_stats WHERE id = 1").fetchone()
    today_count = (stats["today_count"] if stats["today_date"] == today else 0) + 1
    current_streak = stats["current_streak"]
    longest_streak = stats["longest_streak"]
    last_date = stats["last_practice_date"]

    if last_date != today:
        yesterday = (now_dt - timedelta(days=1)).strftime("%Y-%m-%d")
        if last_date == yesterday:
            current_streak += 1
        else:
            current_streak = 1
        longest_streak = max(longest_streak, current_streak)

    xp_gain = 0
    if is_correct:
        base_xp = 15 if quiz_type in ("fill_blank", "synonym", "type_pl") else 10
        xp_gain = max(5, base_xp - (4 if hint_used else 0))
    else:
        xp_gain = 2  # Small effort XP for practicing

    conn.execute(
        """
        UPDATE user_stats
        SET total_xp = total_xp + ?,
            current_streak = ?,
            longest_streak = ?,
            last_practice_date = ?,
            today_count = ?,
            today_date = ?
        WHERE id = 1
        """,
        (xp_gain, current_streak, longest_streak, today, today_count, today),
    )

    return {
        "word_id": word_id,
        "mastery": mastery,
        "mastery_label": MASTERY_LABELS[mastery],
        "ease_factor": ease,
        "interval_days": interval,
        "next_review_label": format_interval_label(interval),
        "struggle_score": struggle,
        "xp_gain": xp_gain,
        "current_streak": current_streak,
        "today_count": today_count,
    }


def _pick_quiz_type(
    word: dict[str, Any],
    mode: str,
    mastery: int,
    last_quiz_type: str,
) -> str:
    has_blank = bool(word["example_blank"] and word["example_blank"] in word["example_pl"])
    has_synonyms = len(word["synonyms"]) > 0

    if mode == "meaning":
        return "meaning_en_pl" if last_quiz_type == "meaning_pl_en" else "meaning_pl_en"
    if mode == "fill_blank":
        return "fill_blank" if has_blank else "meaning_pl_en"
    if mode == "synonym":
        return "synonym" if has_synonyms else "meaning_pl_en"
    if mode == "type_pl":
        return "type_pl"

    # Enki-style "smart" mix: adapts difficulty to mastery & avoids repeating last type
    if mastery == 0:
        candidates = ["meaning_pl_en", "meaning_en_pl"]
    elif mastery == 1:
        candidates = ["meaning_en_pl", "fill_blank", "meaning_pl_en"]
    elif mastery in (2, 3):
        candidates = ["fill_blank", "synonym", "meaning_en_pl"]
    else:
        candidates = ["fill_blank", "synonym", "type_pl"]

    filtered = [
        c
        for c in candidates
        if (c != "fill_blank" or has_blank)
        and (c != "synonym" or has_synonyms)
    ]
    if not filtered:
        filtered = ["meaning_pl_en"]

    non_repeating = [c for c in filtered if c != last_quiz_type]
    pool = non_repeating if non_repeating else filtered
    return random.choice(pool)


def _sample_distractors(
    target: dict[str, Any],
    all_words: list[dict[str, Any]],
    field: str,
    exclude_values: set[str],
    n: int = 3,
) -> list[str]:
    """Pick smart distractors: prefer same POS and same/adjacent CEFR level."""
    target_lvl = LEVEL_ORDER.get(target["level"], 1)

    same_pos_near = []
    same_pos_any = []
    other_any = []

    for w in all_words:
        if w["id"] == target["id"]:
            continue
        val = w[field]
        if not val or val.lower() in exclude_values:
            continue
        if w["pos"] == target["pos"]:
            if abs(LEVEL_ORDER.get(w["level"], 1) - target_lvl) <= 1:
                same_pos_near.append(val)
            else:
                same_pos_any.append(val)
        else:
            other_any.append(val)

    random.shuffle(same_pos_near)
    random.shuffle(same_pos_any)
    random.shuffle(other_any)

    chosen: list[str] = []
    seen = set(exclude_values)
    for bucket in (same_pos_near, same_pos_any, other_any):
        for val in bucket:
            if val.lower() not in seen:
                seen.add(val.lower())
                chosen.append(val)
                if len(chosen) == n:
                    return chosen
    return chosen


def _build_question(
    word: dict[str, Any],
    progress: dict[str, Any],
    all_words: list[dict[str, Any]],
    mode: str,
) -> dict[str, Any]:
    mastery = progress.get("mastery", 0)
    last_type = progress.get("last_quiz_type", "")
    qtype = _pick_quiz_type(word, mode, mastery, last_type)

    base = {
        "word_id": word["id"],
        "quiz_type": qtype,
        "level": word["level"],
        "pos": word["pos"],
        "category": word["category"],
        "polish": word["polish"],
        "english": word["english"],
        "grammar_note": word["grammar_note"],
        "example_pl": word["example_pl"],
        "example_en": word["example_en"],
        "synonyms": word["synonyms"],
        "mastery": mastery,
        "mastery_label": MASTERY_LABELS[mastery],
        "is_struggling": progress.get("struggle_score", 0.0) >= 1.5,
    }

    if qtype == "meaning_pl_en":
        distractors = _sample_distractors(
            word, all_words, "english", {word["english"].lower()}, 3
        )
        options = [word["english"], *distractors]
        random.shuffle(options)
        return {
            **base,
            "prompt_label": "Pick the English meaning",
            "prompt_main": word["polish"],
            "prompt_sub": f"{word['pos']} · {word['level']}",
            "speak_text": word["polish"],
            "options": options,
            "correct_answer": word["english"],
        }

    if qtype == "meaning_en_pl":
        distractors = _sample_distractors(
            word, all_words, "polish", {word["polish"].lower()}, 3
        )
        options = [word["polish"], *distractors]
        random.shuffle(options)
        return {
            **base,
            "prompt_label": "Pick the Polish word",
            "prompt_main": word["english"],
            "prompt_sub": f"{word['pos']} · {word['level']}",
            "speak_text": None,
            "options": options,
            "correct_answer": word["polish"],
        }

    if qtype == "fill_blank":
        blank = word["example_blank"]
        sentence_blanked = word["example_pl"].replace(blank, "_____", 1)
        exclude = {blank.lower(), word["polish"].lower()}
        # Prefer example_blank forms from other words of same POS so inflections look natural
        distractors = _sample_distractors(word, all_words, "example_blank", exclude, 3)
        if len(distractors) < 3:
            extra = _sample_distractors(
                word, all_words, "polish", exclude | {d.lower() for d in distractors}, 3 - len(distractors)
            )
            distractors.extend(extra)
        options = [blank, *distractors]
        random.shuffle(options)
        return {
            **base,
            "prompt_label": "Fill in the blank",
            "prompt_main": sentence_blanked,
            "prompt_sub": word["example_en"],
            "speak_text": None,
            "options": options,
            "correct_answer": blank,
        }

    if qtype == "synonym":
        correct_syn = random.choice(word["synonyms"])
        exclude = {word["polish"].lower(), *(s.lower() for s in word["synonyms"])}
        distractors = _sample_distractors(word, all_words, "polish", exclude, 3)
        options = [correct_syn, *distractors]
        random.shuffle(options)
        return {
            **base,
            "prompt_label": "Pick the closest Polish synonym",
            "prompt_main": word["polish"],
            "prompt_sub": f"Hint: {word['english']}",
            "speak_text": word["polish"],
            "options": options,
            "correct_answer": correct_syn,
        }

    # type_pl
    return {
        **base,
        "prompt_label": "Type the Polish word",
        "prompt_main": word["english"],
        "prompt_sub": f"{word['pos']} · {word['level']}",
        "hint_text": word["example_pl"].replace(word["example_blank"], "_____", 1)
        if word["example_blank"] in word["example_pl"]
        else "",
        "speak_text": None,
        "options": [],
        "correct_answer": word["polish"],
    }


def build_quiz_session(
    conn: sqlite3.Connection,
    level: str = "ALL",
    mode: str = "smart",
    count: int = 10,
    focus: str = "balanced",
) -> list[dict[str, Any]]:
    """Select words using Enki-style SRS priority and build quiz questions."""
    count = max(3, min(count, 25))
    now_iso = utc_now_iso()

    all_rows = conn.execute("SELECT * FROM words").fetchall()
    all_words = [row_to_word(r) for r in all_rows]

    params: list[Any] = []
    where_clause = ""
    if level in ("A1", "A2", "B1", "B2"):
        where_clause = "WHERE w.level = ?"
        params.append(level)

    rows = conn.execute(
        f"""
        SELECT w.*,
               COALESCE(p.mastery, 0) AS mastery,
               COALESCE(p.ease_factor, 2.5) AS ease_factor,
               COALESCE(p.interval_days, 0.0) AS interval_days,
               COALESCE(p.repetitions, 0) AS repetitions,
               COALESCE(p.correct_count, 0) AS correct_count,
               COALESCE(p.wrong_count, 0) AS wrong_count,
               COALESCE(p.struggle_score, 0.0) AS struggle_score,
               COALESCE(p.last_quiz_type, '') AS last_quiz_type,
               p.next_review_at
        FROM words w
        LEFT JOIN user_progress p ON p.word_id = w.id
        {where_clause}
        """,
        params,
    ).fetchall()

    due_words = []
    new_words = []
    upcoming_words = []

    for r in rows:
        d = dict(r)
        word = {
            "id": d["id"],
            "polish": d["polish"],
            "english": d["english"],
            "level": d["level"],
            "pos": d["pos"],
            "category": d["category"],
            "grammar_note": d["grammar_note"],
            "example_pl": d["example_pl"],
            "example_blank": d["example_blank"],
            "example_en": d["example_en"],
            "synonyms": json.loads(d["synonyms_json"] or "[]"),
        }
        prog = {
            "mastery": d["mastery"],
            "struggle_score": d["struggle_score"],
            "last_quiz_type": d["last_quiz_type"],
            "next_review_at": d["next_review_at"],
            "wrong_count": d["wrong_count"],
        }
        if d["next_review_at"] is None:
            new_words.append((word, prog))
        elif d["next_review_at"] <= now_iso:
            due_words.append((word, prog))
        else:
            upcoming_words.append((word, prog))

    # Prioritize struggling & most overdue words first
    due_words.sort(
        key=lambda x: (-x[1]["struggle_score"], x[1]["next_review_at"] or "")
    )
    # Order new words gently A1 -> B2 with slight shuffle inside each level
    random.shuffle(new_words)
    new_words.sort(key=lambda x: LEVEL_ORDER.get(x[0]["level"], 1))
    # Upcoming words sorted by struggle then soonest review
    upcoming_words.sort(
        key=lambda x: (-x[1]["struggle_score"], x[1]["next_review_at"] or "")
    )

    selected: list[tuple[dict[str, Any], dict[str, Any]]] = []
    selected_ids: set[int] = set()

    def take(bucket: list[tuple[dict[str, Any], dict[str, Any]]], limit: int) -> None:
        taken = 0
        for item in bucket:
            if item[0]["id"] in selected_ids:
                continue
            selected.append(item)
            selected_ids.add(item[0]["id"])
            taken += 1
            if taken >= limit or len(selected) >= count:
                break

    if focus == "weak":
        weak_pool = [
            x
            for x in (*due_words, *upcoming_words)
            if x[1]["struggle_score"] > 0 or x[1]["wrong_count"] > 0
        ]
        weak_pool.sort(key=lambda x: (-x[1]["struggle_score"], -x[1]["wrong_count"]))
        take(weak_pool, count)
        take(due_words, count)
        take(new_words, count)
    elif focus == "new":
        take(new_words, count)
        take(due_words, count)
        take(upcoming_words, count)
    else:
        # Balanced Enki workout: ~60% due/struggling, ~40% new, fallback to upcoming
        due_quota = max(1, round(count * 0.6))
        take(due_words, due_quota)
        take(new_words, count - len(selected))
        take(due_words, count - len(selected))
        take(upcoming_words, count - len(selected))

    # Shuffle slightly so due and new words interleave naturally
    random.shuffle(selected)

    return [_build_question(word, prog, all_words, mode) for word, prog in selected]
