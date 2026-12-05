from datetime import date, timedelta
from typing import Any

from app.database import get_connection

FOUNDATIONS_WEEKS = [
    (1, "Build", "Start here", "Understand the NourisHer approach and make the first small changes feel easy to repeat."),
    (2, "Build", "Build the basics", "Practise your first two Foundations actions and notice what makes them easier or harder in your real week."),
    (3, "Build", "Add the next layer", "Keep the first actions going while the next pair of habits is introduced."),
    (4, "Build", "Make it practical", "Move from knowing the principles to using them across normal meals, work and family life."),
    (5, "Practise", "Keep showing up", "Build the next pair of Foundations actions without trying to be perfect."),
    (6, "Practise", "Repeat before adding", "Look at what is becoming automatic and where you still need a simpler plan."),
    (7, "Practise", "Build the full set", "Bring the final pair of Foundations actions into your routine."),
    (8, "Practise", "Your eight actions", "Pause and practise the complete Foundations set before we start adapting it to real life."),
    (9, "Adapt", "Busy weeks", "Learn how to keep the important habits going when your normal routine is disrupted."),
    (10, "Adapt", "Eating out and social life", "Practise making flexible choices without turning one meal into an all-or-nothing week."),
    (11, "Adapt", "Travel and changing routines", "Build a simple fallback plan for days when your usual food, movement or sleep routine changes."),
    (12, "Adapt", "Stress and poor sleep", "Protect the basics when energy, stress or recovery are not ideal."),
    (13, "Own", "Your personal system", "Identify which habits matter most to you and how you will keep them going."),
    (14, "Own", "Plan for the messy weeks", "Create your own reset and recovery plan instead of waiting for a perfect Monday."),
    (15, "Own", "Independence", "Practise making decisions without needing someone else to tell you exactly what to do."),
    (16, "Own", "Carry it forward", "Review what you learned and leave with a NourisHer system you can continue using independently."),
]

def ensure_foundations_program_tables() -> None:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS foundations_week_content (
                    week_number INTEGER PRIMARY KEY,
                    phase TEXT NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            for week_number, phase, title, description in FOUNDATIONS_WEEKS:
                cursor.execute("""
                    INSERT INTO foundations_week_content
                        (week_number, phase, title, description)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (week_number) DO UPDATE SET
                        phase = EXCLUDED.phase,
                        title = EXCLUDED.title,
                        description = EXCLUDED.description,
                        updated_at = NOW()
                """, (week_number, phase, title, description))


def foundations_week_for_date(start_date: date | None, on_date: date) -> int:
    if not start_date:
        return 1
    if hasattr(start_date, "date"):
        start_date = start_date.date()
    days = (on_date - start_date).days
    if days < 0:
        return 1
    return min(16, (days // 7) + 1)


def get_foundations_program_view(start_date: date | None, on_date: date) -> dict[str, Any]:
    ensure_foundations_program_tables()
    current_week = foundations_week_for_date(start_date, on_date)

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT week_number, phase, title, description
                FROM foundations_week_content
                ORDER BY week_number
            """)
            rows = cursor.fetchall() or []

    weeks = []
    for row in rows:
        week_number = int(row["week_number"])
        weeks.append({
            **row,
            "week_number": week_number,
            "status": (
                "current" if week_number == current_week
                else "completed" if week_number < current_week
                else "upcoming"
            ),
        })

    current = next((w for w in weeks if w["week_number"] == current_week), weeks[0] if weeks else None)
    phase_ranges = {
        "Build": (1, 4),
        "Practise": (5, 8),
        "Adapt": (9, 12),
        "Own": (13, 16),
    }
    phase_start, phase_end = phase_ranges.get(
        current["phase"] if current else "Build", (1, 4)
    )

    return {
        "current_week": current_week,
        "current": current,
        "weeks": weeks,
        "phase_start": phase_start,
        "phase_end": phase_end,
        "phase_progress": current_week - phase_start + 1,
        "phase_total": phase_end - phase_start + 1,
        "start_date": start_date,
    }
