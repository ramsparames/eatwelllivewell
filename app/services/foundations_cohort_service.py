from datetime import date
from typing import Any

from app.database import get_connection

COHORT_NAME = "NourisHer Foundations — January 2027"

PHASES = {"Build": range(1,5), "Practise": range(5,9), "Adapt": range(9,13), "Own": range(13,17)}
def ensure_foundations_cohort_schema() -> None:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "ALTER TABLE foundations_enrollments "
                "ADD COLUMN IF NOT EXISTS client_id INTEGER "
                "REFERENCES clients(id) ON DELETE CASCADE"
            )

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS foundations_weeks (
                    id BIGSERIAL PRIMARY KEY,
                    cohort_id BIGINT NOT NULL REFERENCES foundations_cohorts(id) ON DELETE CASCADE,
                    week_number INTEGER NOT NULL,
                    phase TEXT NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    teaching TEXT,
                    reflection_prompt TEXT,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    UNIQUE(cohort_id, week_number)
                )
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS foundations_actions (
                    id BIGSERIAL PRIMARY KEY,
                    cohort_id BIGINT NOT NULL REFERENCES foundations_cohorts(id) ON DELETE CASCADE,
                    week_number INTEGER NOT NULL,
                    action_name TEXT NOT NULL,
                    target_count INTEGER,
                    target_unit TEXT,
                    active BOOLEAN NOT NULL DEFAULT TRUE,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    UNIQUE(cohort_id, week_number, action_name)
                )
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS foundations_sessions (
                    id BIGSERIAL PRIMARY KEY,
                    cohort_id BIGINT NOT NULL REFERENCES foundations_cohorts(id) ON DELETE CASCADE,
                    week_number INTEGER NOT NULL,
                    session_type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    session_date DATE,
                    session_time TIME,
                    meeting_url TEXT,
                    notes TEXT,
                    active BOOLEAN NOT NULL DEFAULT TRUE,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS foundations_action_logs (
                    id BIGSERIAL PRIMARY KEY,
                    enrollment_id BIGINT NOT NULL REFERENCES foundations_enrollments(id) ON DELETE CASCADE,
                    action_id BIGINT NOT NULL REFERENCES foundations_actions(id) ON DELETE CASCADE,
                    tracked_on DATE NOT NULL,
                    completed BOOLEAN NOT NULL DEFAULT TRUE,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    UNIQUE(enrollment_id, action_id, tracked_on)
                )
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS foundations_reflections (
                    id BIGSERIAL PRIMARY KEY,
                    enrollment_id BIGINT NOT NULL REFERENCES foundations_enrollments(id) ON DELETE CASCADE,
                    week_number INTEGER NOT NULL,
                    wins TEXT,
                    challenges TEXT,
                    support_needed TEXT,
                    submitted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    UNIQUE(enrollment_id, week_number)
                )
            """)

            cursor.execute(
                "SELECT id FROM foundations_cohorts WHERE name = %s LIMIT 1",
                (COHORT_NAME,),
            )
            cohort = cursor.fetchone()
            if not cohort:
                return

            cohort_id = cohort["id"]
            weeks = [
                (1, "Build", "Start here", "Understand the NourisHer approach and make the first small changes feel easy to repeat."),
                (2, "Build", "Build the basics", "Practise your first Foundations actions and notice what makes them easier or harder in real life."),
                (3, "Build", "Add the next layer", "Keep the earlier actions going while the next part of the system is introduced."),
                (4, "Build", "Make it practical", "Move from knowing the principles to using them across normal meals, work and family life."),
                (5, "Practise", "Keep showing up", "Build consistency without trying to make every day perfect."),
                (6, "Practise", "Repeat before adding", "Notice what is becoming automatic and where you need a simpler plan."),
                (7, "Practise", "Build the full set", "Bring the final Foundations actions into your normal routine."),
                (8, "Practise", "Your eight actions", "Pause and practise the complete Foundations set before adapting it to real life."),
                (9, "Adapt", "Busy weeks", "Learn how to keep the important habits going when your routine is disrupted."),
                (10, "Adapt", "Eating out and social life", "Practise flexible choices without turning one meal into an all-or-nothing week."),
                (11, "Adapt", "Travel and changing routines", "Build a simple fallback plan for days when your usual routine changes."),
                (12, "Adapt", "Stress and poor sleep", "Protect the basics when energy, stress or recovery are not ideal."),
                (13, "Own", "Your personal system", "Identify which habits matter most to you and how you will keep them going."),
                (14, "Own", "Plan for messy weeks", "Create your own reset and recovery plan instead of waiting for a perfect Monday."),
                (15, "Own", "Independence", "Practise making decisions without needing someone else to tell you exactly what to do."),
                (16, "Own", "Carry it forward", "Review what you learned and leave with a system you can continue using independently."),
            ]
            for week_number, phase, title, description in weeks:
                cursor.execute(
                    """
                    INSERT INTO foundations_weeks
                        (cohort_id, week_number, phase, title, description)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (cohort_id, week_number) DO NOTHING
                    """,
                    (cohort_id, week_number, phase, title, description),
                )

