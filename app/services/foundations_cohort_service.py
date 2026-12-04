from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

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

            cursor.execute("ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS published_at TIMESTAMPTZ")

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
                    timezone TEXT NOT NULL DEFAULT 'Asia/Kolkata',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)

            cursor.execute("ALTER TABLE foundations_sessions ADD COLUMN IF NOT EXISTS timezone TEXT NOT NULL DEFAULT 'Asia/Kolkata'")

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


            _seed_foundations_curriculum(cohort_id)
            cursor.execute("UPDATE foundations_weeks SET published_at=COALESCE(published_at, NOW()) WHERE cohort_id=%s AND week_number=1", (cohort_id,))


FOUNDATIONS_CURRICULUM = {
    1: {
        "teaching": "Start with the basics. The goal this week is not to change everything at once. Notice how your usual meals, hunger, energy and routine fit together, then make two small changes you can repeat.",
        "reflection_prompt": "What felt easiest to repeat this week? What made it harder?",
    },
    2: {
        "teaching": "Keep the first actions going rather than adding more. Look for the meals and situations where your new habits already feel natural, and simplify the ones that still feel difficult.",
        "reflection_prompt": "Which action is starting to feel more natural? Where do you still need a simpler plan?",
    },
    3: {
        "teaching": "Add the next layer without dropping what you have already built. Think about how balanced meals and movement can fit around your real schedule, not an ideal one.",
        "reflection_prompt": "What changed when you tried the new actions alongside your earlier ones?",
    },
    4: {
        "teaching": "Make the Foundations practical. Use the actions across ordinary family meals, workdays and weekends. The aim is consistency, not perfection.",
        "reflection_prompt": "Where did the Foundations approach fit well into real life? Where did you have to adapt?",
    },
    5: {
        "teaching": "Consistency matters more than a perfect week. Keep the actions you have built and practise showing up even when motivation is low.",
        "reflection_prompt": "What helps you keep going on an ordinary or difficult day?",
    },
    6: {
        "teaching": "Before adding anything new, notice what is becoming automatic. If an action is too complicated, make it smaller or easier to repeat.",
        "reflection_prompt": "Which part of your routine now needs less thought? Which part still needs attention?",
    },
    7: {
        "teaching": "Bring the final Foundations actions into your routine. You now have a fuller set of tools; the goal is to learn how they work together rather than chase perfection.",
        "reflection_prompt": "Which combination of actions works best for your routine?",
    },
    8: {
        "teaching": "Pause and practise the full Foundations set. This is a consolidation week: notice what is working, what needs adjusting and what you want to carry forward.",
        "reflection_prompt": "Looking at all eight actions, which ones make the biggest difference for you?",
    },
    9: {
        "teaching": "Real life will interrupt routines. Learn to protect the basics during busy weeks instead of abandoning everything until life becomes calm again.",
        "reflection_prompt": "When your week gets busy, which Foundations actions are easiest to protect?",
    },
    10: {
        "teaching": "Eating out and social occasions are part of life. Practise making a reasonable choice, enjoying the occasion and returning to your normal routine at the next opportunity.",
        "reflection_prompt": "What helped you enjoy social food without feeling that you had gone off track?",
    },
    11: {
        "teaching": "Travel and changing routines need a fallback plan, not a perfect plan. Decide what your minimum version of the Foundations looks like when your normal routine is unavailable.",
        "reflection_prompt": "What is your simplest fallback when your normal routine changes?",
    },
    12: {
        "teaching": "Stress and poor sleep can make everything feel harder. Focus on the basics you can control and avoid turning one difficult day into a difficult week.",
        "reflection_prompt": "What helps you stay steady when energy, sleep or stress are not ideal?",
    },
    13: {
        "teaching": "Start owning the system. Identify the actions that matter most to you and understand why they work in your own life.",
        "reflection_prompt": "Which Foundations habits are now genuinely yours?",
    },
    14: {
        "teaching": "Messy weeks are normal. Create a simple reset plan for getting back to your routine without waiting for Monday or starting over from zero.",
        "reflection_prompt": "What will you do the next time you have a messy week?",
    },
    15: {
        "teaching": "Practise making decisions independently. Use what you have learned to decide what fits your goals, your body, your schedule and your life.",
        "reflection_prompt": "Where do you feel more confident making your own decisions now?",
    },
    16: {
        "teaching": "Look back at the system you have built. Choose the habits and strategies you want to carry forward, and define what staying on track means for you.",
        "reflection_prompt": "What will you keep doing after Foundations ends?",
    },
}

FOUNDATIONS_ACTIONS = [
    (1, "Build a balanced first meal around a protein source", 5, "days"),
    (1, "Include a fruit or vegetable with at least one main meal", 5, "days"),
    (3, "Use a simple balanced-plate approach for your main meals", 5, "days"),
    (3, "Make time for intentional movement that fits your routine", 5, "days"),
    (5, "Include two planned strength or movement sessions each week", 2, "sessions"),
    (5, "Notice hunger and fullness before deciding what and how much to eat", 5, "days"),
    (7, "Plan ahead for one busy day, outing or weekend situation", 1, "time"),
    (7, "Use your Foundations actions together for a normal week", 5, "days"),
]

def _seed_foundations_curriculum(cohort_id):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            for week_number, content in FOUNDATIONS_CURRICULUM.items():
                cursor.execute(
                    """
                    UPDATE foundations_weeks
                    SET teaching = COALESCE(teaching, %s),
                        reflection_prompt = COALESCE(reflection_prompt, %s),
                        updated_at = NOW()
                    WHERE cohort_id=%s AND week_number=%s
                    """,
                    (content["teaching"], content["reflection_prompt"], cohort_id, week_number),
                )
            for week_number, action_name, target_count, target_unit in FOUNDATIONS_ACTIONS:
                cursor.execute(
                    """
                    INSERT INTO foundations_actions
                        (cohort_id, week_number, action_name, target_count, target_unit)
                    VALUES (%s,%s,%s,%s,%s)
                    ON CONFLICT (cohort_id, week_number, action_name) DO NOTHING
                    """,
                    (cohort_id, week_number, action_name, target_count, target_unit),
                )

FOUNDATIONS_COMMUNITY_SCHEMA = """
CREATE TABLE IF NOT EXISTS foundations_posts (
    id BIGSERIAL PRIMARY KEY,
    cohort_id BIGINT NOT NULL REFERENCES foundations_cohorts(id) ON DELETE CASCADE,
    author_client_id INTEGER REFERENCES clients(id) ON DELETE SET NULL,
    author_role TEXT NOT NULL DEFAULT 'member',
    body TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS foundations_private_threads (
    id BIGSERIAL PRIMARY KEY,
    enrollment_id BIGINT NOT NULL REFERENCES foundations_enrollments(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(enrollment_id)
);
CREATE TABLE IF NOT EXISTS foundations_private_messages (
    id BIGSERIAL PRIMARY KEY,
    thread_id BIGINT NOT NULL REFERENCES foundations_private_threads(id) ON DELETE CASCADE,
    sender_role TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    read_at TIMESTAMPTZ
);
"""

def ensure_foundations_community_schema():
    with get_connection() as connection:
        with connection.cursor() as cursor:
            for statement in FOUNDATIONS_COMMUNITY_SCHEMA.strip().split(";"):
                if statement.strip():
                    cursor.execute(statement)

def get_client_portal_by_token(access_token):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT c.*, cpa.access_token, cpa.enabled
                FROM client_portal_access cpa
                JOIN clients c ON c.id=cpa.client_id
                WHERE cpa.access_token=%s AND cpa.enabled=TRUE
                LIMIT 1
                """,
                (access_token,),
            )
            return cursor.fetchone()

def get_foundations_home_data(enrollment_id, cohort_id, client_id, week_number):
    ensure_foundations_community_schema()
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT * FROM foundations_posts
                WHERE cohort_id=%s
                ORDER BY created_at DESC
                LIMIT 20
                """,
                (cohort_id,),
            )
            posts = cursor.fetchall()
            cursor.execute(
                """
                SELECT p.*, c.name AS author_name
                FROM foundations_posts p
                LEFT JOIN clients c ON c.id=p.author_client_id
                WHERE p.cohort_id=%s
                ORDER BY p.created_at DESC
                LIMIT 20
                """,
                (cohort_id,),
            )
            posts = cursor.fetchall()
            cursor.execute(
                """
                SELECT s.* FROM foundations_sessions s
                WHERE s.cohort_id=%s AND s.week_number=%s AND s.active=TRUE
                ORDER BY s.session_date NULLS LAST, s.session_time NULLS LAST, s.id
                """,
                (cohort_id, week_number),
            )
            sessions = cursor.fetchall()
            cursor.execute(
                """
                SELECT * FROM foundations_private_threads
                WHERE enrollment_id=%s
                LIMIT 1
                """,
                (enrollment_id,),
            )
            thread = cursor.fetchone()
            messages = []
            if thread:
                cursor.execute(
                    """
                    SELECT * FROM foundations_private_messages
                    WHERE thread_id=%s
                    ORDER BY created_at ASC
                    """,
                    (thread["id"],),
                )
                messages = cursor.fetchall()
            return posts, sessions, thread, messages

def create_foundations_post(cohort_id, client_id, body, author_role="member"):
    ensure_foundations_community_schema()
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO foundations_posts
                    (cohort_id, author_client_id, author_role, body)
                VALUES (%s,%s,%s,%s)
                """,
                (cohort_id, client_id, author_role, body.strip()),
            )

def get_or_create_private_thread(enrollment_id):
    ensure_foundations_community_schema()
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO foundations_private_threads (enrollment_id)
                VALUES (%s)
                ON CONFLICT (enrollment_id) DO NOTHING
                """,
                (enrollment_id,),
            )
            cursor.execute(
                "SELECT * FROM foundations_private_threads WHERE enrollment_id=%s LIMIT 1",
                (enrollment_id,),
            )
            return cursor.fetchone()

def add_private_message(thread_id, sender_role, body):
    ensure_foundations_community_schema()
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO foundations_private_messages
                    (thread_id, sender_role, body)
                VALUES (%s,%s,%s)
                """,
                (thread_id, sender_role, body.strip()),
            )
            cursor.execute(
                "UPDATE foundations_private_threads SET updated_at=NOW() WHERE id=%s",
                (thread_id,),
            )


def get_cohort_posts(cohort_id, limit=50):
    ensure_foundations_community_schema()
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT p.*, c.name AS author_name
                FROM foundations_posts p
                LEFT JOIN clients c ON c.id=p.author_client_id
                WHERE p.cohort_id=%s
                ORDER BY p.created_at DESC
                LIMIT %s
                """,
                (cohort_id, limit),
            )
            return cursor.fetchall()

def get_private_threads(cohort_id):
    ensure_foundations_community_schema()
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT t.*, e.client_id, c.name AS client_name,
                       MAX(m.created_at) AS last_message_at
                FROM foundations_private_threads t
                JOIN foundations_enrollments e ON e.id=t.enrollment_id
                JOIN clients c ON c.id=e.client_id
                LEFT JOIN foundations_private_messages m ON m.thread_id=t.id
                WHERE e.cohort_id=%s AND e.status='enrolled'
                GROUP BY t.id, e.client_id, c.name
                ORDER BY COALESCE(MAX(m.created_at), t.updated_at) DESC
                """,
                (cohort_id,),
            )
            return cursor.fetchall()

def get_private_messages(thread_id):
    ensure_foundations_community_schema()
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT * FROM foundations_private_messages
                WHERE thread_id=%s
                ORDER BY created_at ASC
                """,
                (thread_id,),
            )
            return cursor.fetchall()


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


def publish_week(cohort_id, week_number):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE foundations_weeks SET published_at=NOW(), updated_at=NOW() WHERE cohort_id=%s AND week_number=%s",
                (cohort_id, week_number),
            )

def unpublish_week(cohort_id, week_number):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE foundations_weeks SET published_at=NULL, updated_at=NOW() WHERE cohort_id=%s AND week_number=%s",
                (cohort_id, week_number),
            )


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


def get_member_timezone(client):
    tz_name = (client.get("timezone") if client else None) or "Asia/Kolkata"
    try:
        ZoneInfo(tz_name)
        return tz_name
    except Exception:
        return "Asia/Kolkata"


def get_local_today(client):
    return datetime.now(ZoneInfo(get_member_timezone(client))).date()


def format_session_for_timezone(session, target_timezone="Asia/Kolkata"):
    if not session.get("session_date") or not session.get("session_time"):
        return session
    source_tz = session.get("timezone") or "Asia/Kolkata"
    try:
        source = ZoneInfo(source_tz)
        target = ZoneInfo(target_timezone or "Asia/Kolkata")
    except Exception:
        source, target = ZoneInfo("Asia/Kolkata"), ZoneInfo("Asia/Kolkata")
    local_dt = datetime.combine(session["session_date"], session["session_time"]).replace(tzinfo=source).astimezone(target)
    row = dict(session)
    row["display_date"] = local_dt.date()
    row["display_time"] = local_dt.time().replace(second=0, microsecond=0)
    row["display_timezone"] = target_timezone or "Asia/Kolkata"
    return row


def get_member_history(enrollment_id, cohort_id):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT * FROM foundations_weeks WHERE cohort_id=%s ORDER BY week_number",
                (cohort_id,),
            )
            weeks = cursor.fetchall()
            cursor.execute(
                "SELECT week_number, submitted_at, wins, challenges, support_needed FROM foundations_reflections WHERE enrollment_id=%s ORDER BY week_number DESC",
                (enrollment_id,),
            )
            reflections = {row["week_number"]: row for row in cursor.fetchall()}
            return [(w, reflections.get(w["week_number"])) for w in weeks]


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
    timezone="Asia/Kolkata",
):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO foundations_sessions
                    (cohort_id, week_number, session_type, title, session_date,
                     session_time, meeting_url, notes, timezone)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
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
                    timezone or "Asia/Kolkata",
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
                           JOIN foundations_enrollments e ON e.id=l.enrollment_id
                           JOIN foundations_cohorts c ON c.id=e.cohort_id
                           WHERE l.action_id=a.id
                             AND l.enrollment_id=%s
                             AND l.tracked_on = (c.start_date + ((%s-1)*7))
                             AND l.completed=TRUE
                       ) AS completed_for_week
                FROM foundations_actions a
                WHERE a.cohort_id=%s
                  AND a.week_number=%s
                  AND a.active=TRUE
                ORDER BY a.id
                """,
                (enrollment_id, week_number, cohort_id, week_number),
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
                   AND a.week_number = %s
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
