from datetime import date

from app.database import get_connection

COHORT_NAME = "NourisHer Foundations — January 2027"

PHASES = {
    "Build": range(1, 5),
    "Practise": range(5, 9),
    "Adapt": range(9, 13),
    "Own": range(13, 17),
}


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


def get_cohort():
    ensure_foundations_cohort_schema()
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT c.*,
                       COUNT(e.id) FILTER (WHERE e.status = 'enrolled') AS enrolled_count
                FROM foundations_cohorts c
                LEFT JOIN foundations_enrollments e ON e.cohort_id = c.id
                WHERE c.name = %s
                GROUP BY c.id
                """,
                (COHORT_NAME,),
            )
            return cursor.fetchone()


def current_week_number(cohort_start: date, on_date: date | None = None) -> int:
    days = ((on_date or date.today()) - cohort_start).days
    return 1 if days < 0 else min(16, days // 7 + 1)


def get_week(cohort_id, week_number):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT * FROM foundations_weeks WHERE cohort_id=%s AND week_number=%s",
                (cohort_id, week_number),
            )
            return cursor.fetchone()


def get_weeks(cohort_id):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT * FROM foundations_weeks WHERE cohort_id=%s ORDER BY week_number",
                (cohort_id,),
            )
            return cursor.fetchall()


def save_week(cohort_id, week_number, title, description, teaching, reflection_prompt):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            phase = next(
                (p for p, weeks in PHASES.items() if week_number in weeks),
                "Build",
            )
            cursor.execute(
                """
                INSERT INTO foundations_weeks
                    (cohort_id, week_number, phase, title, description, teaching, reflection_prompt)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT(cohort_id, week_number)
                DO UPDATE SET
                    title=EXCLUDED.title,
                    description=EXCLUDED.description,
                    teaching=EXCLUDED.teaching,
                    reflection_prompt=EXCLUDED.reflection_prompt,
                    updated_at=NOW()
                """,
                (
                    cohort_id,
                    week_number,
                    phase,
                    title.strip(),
                    description.strip(),
                    teaching.strip() or None,
                    reflection_prompt.strip() or None,
                ),
            )


def get_actions(cohort_id, week_number):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT * FROM foundations_actions
                WHERE cohort_id=%s AND week_number=%s AND active=TRUE
                ORDER BY id
                """,
                (cohort_id, week_number),
            )
            return cursor.fetchall()


def get_actions_through_week(cohort_id, week_number):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT * FROM foundations_actions
                WHERE cohort_id=%s AND week_number<=%s AND active=TRUE
                ORDER BY week_number, id
                """,
                (cohort_id, week_number),
            )
            return cursor.fetchall()


def add_action(cohort_id, week_number, name, target_count, target_unit):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO foundations_actions
                    (cohort_id, week_number, action_name, target_count, target_unit)
                VALUES (%s,%s,%s,%s,%s)
                ON CONFLICT(cohort_id, week_number, action_name)
                DO UPDATE SET
                    target_count=EXCLUDED.target_count,
                    target_unit=EXCLUDED.target_unit,
                    active=TRUE
                """,
                (
                    cohort_id,
                    week_number,
                    name.strip(),
                    target_count,
                    target_unit.strip() or None,
                ),
            )


def get_sessions(cohort_id, week_number):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT * FROM foundations_sessions
                WHERE cohort_id=%s AND week_number=%s AND active=TRUE
                ORDER BY session_date NULLS LAST, session_time NULLS LAST, id
                """,
                (cohort_id, week_number),
            )
            return cursor.fetchall()


def add_session(
    cohort_id,
    week_number,
    session_type,
    title,
    session_date,
    session_time,
    meeting_url,
    notes,
):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO foundations_sessions
                    (cohort_id, week_number, session_type, title, session_date,
                     session_time, meeting_url, notes)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    cohort_id,
                    week_number,
                    session_type.strip(),
                    title.strip(),
                    session_date,
                    session_time or None,
                    meeting_url.strip() or None,
                    notes.strip() or None,
                ),
            )


def get_member_enrollment(client_id):
    ensure_foundations_cohort_schema()
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT e.*,
                       fc.name AS cohort_name,
                       fc.start_date,
                       fc.id AS cohort_id
                FROM foundations_enrollments e
                JOIN foundations_cohorts fc ON fc.id=e.cohort_id
                WHERE e.client_id=%s AND e.status='enrolled'
                ORDER BY e.id DESC
                LIMIT 1
                """,
                (client_id,),
            )
            return cursor.fetchone()


def get_member_actions(enrollment_id, cohort_id, week_number):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT a.*,
                       EXISTS(
                           SELECT 1
                           FROM foundations_action_logs l
                           WHERE l.action_id=a.id
                             AND l.enrollment_id=%s
                             AND l.tracked_on=CURRENT_DATE
                             AND l.completed=TRUE
                       ) AS completed_today
                FROM foundations_actions a
                WHERE a.cohort_id=%s
                  AND a.week_number <= %s
                  AND a.active=TRUE
                ORDER BY a.week_number, a.id
                """,
                (enrollment_id, cohort_id, week_number),
            )
            return cursor.fetchall()


def save_action_log(enrollment_id, action_id, tracked_on, completed):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO foundations_action_logs
                    (enrollment_id, action_id, tracked_on, completed)
                VALUES (%s,%s,%s,%s)
                ON CONFLICT(enrollment_id, action_id, tracked_on)
                DO UPDATE SET
                    completed=EXCLUDED.completed,
                    updated_at=NOW()
                """,
                (enrollment_id, action_id, tracked_on, completed),
            )


def get_member_reflection(enrollment_id, week_number):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT * FROM foundations_reflections
                WHERE enrollment_id=%s AND week_number=%s
                """,
                (enrollment_id, week_number),
            )
            return cursor.fetchone()


def save_reflection(
    enrollment_id,
    week_number,
    wins,
    challenges,
    support_needed,
):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO foundations_reflections
                    (enrollment_id, week_number, wins, challenges, support_needed)
                VALUES (%s,%s,%s,%s,%s)
                ON CONFLICT(enrollment_id, week_number)
                DO UPDATE SET
                    wins=EXCLUDED.wins,
                    challenges=EXCLUDED.challenges,
                    support_needed=EXCLUDED.support_needed,
                    updated_at=NOW(),
                    submitted_at=NOW()
                """,
                (
                    enrollment_id,
                    week_number,
                    wins.strip() or None,
                    challenges.strip() or None,
                    support_needed.strip() or None,
                ),
            )


def get_member_engagement(cohort_id, week_number):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    e.id AS enrollment_id,
                    c.id AS client_id,
                    c.name,
                    c.email,
                    cpa.access_token,
                    COUNT(DISTINCT l.action_id) FILTER (WHERE l.completed)
                        AS actions_completed,
                    COUNT(DISTINCT a.id) AS actions_available,
                    MAX(l.updated_at) AS last_action_activity,
                    EXISTS(
                        SELECT 1
                        FROM foundations_reflections r
                        WHERE r.enrollment_id=e.id
                          AND r.week_number=%s
                    ) AS reflection_submitted
                FROM foundations_enrollments e
                JOIN clients c ON c.id=e.client_id
                LEFT JOIN client_portal_access cpa ON cpa.client_id=c.id AND cpa.enabled=TRUE
                LEFT JOIN foundations_actions a
                    ON a.cohort_id=e.cohort_id
                   AND a.week_number <= %s
                   AND a.active=TRUE
                LEFT JOIN foundations_action_logs l
                    ON l.enrollment_id=e.id
                   AND l.action_id=a.id
                   AND l.tracked_on BETWEEN
                       (
                           (SELECT start_date FROM foundations_cohorts WHERE id=e.cohort_id)
                           + ((%s-1)*7)
                       )
                       AND
                       (
                           (SELECT start_date FROM foundations_cohorts WHERE id=e.cohort_id)
                           + ((%s-1)*7) + 6
                       )
                WHERE e.cohort_id=%s
                  AND e.status='enrolled'
                GROUP BY e.id, c.id, c.name, c.email, cpa.access_token
                ORDER BY c.name
                """,
                (
                    week_number,
                    week_number,
                    week_number,
                    week_number,
                    cohort_id,
                ),
            )
            return cursor.fetchall()
