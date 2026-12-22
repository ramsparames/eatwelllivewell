"""Cohort lifecycle and private graduation records. No destructive migrations."""
from datetime import date, timedelta
import json

GRADUATION_QUESTIONS = (
    ("change", "What has changed in me over these 16 weeks?"),
    ("proud", "What am I most proud of?"),
    ("habits", "Which habits now feel natural to me?"),
    ("challenges", "What do I still find challenging?"),
    ("commitments", "What are my three commitments going forward?"),
)


def end_date(start):
    return start + timedelta(days=111)


def cohort_status(start, today):
    return "Upcoming" if today < start else "Completed" if today > end_date(start) else "Active"


def graduation_available(start, today, final_week_published):
    return today > end_date(start) or (final_week_published and today >= start + timedelta(weeks=15))


def choose_cohort(cohorts, requested):
    if requested is None or requested == "":
        return cohorts[0] if cohorts else None
    return next((c for c in cohorts if str(c["id"]) == str(requested)), None)


def validate_new_cohort(name, start, capacity, today):
    name = name.strip()
    if not name or len(name) > 120:
        raise ValueError("Enter a cohort name (1–120 characters).")
    try:
        start = date.fromisoformat(start)
    except (ValueError, TypeError) as exc:
        raise ValueError("Choose a valid start date.") from exc
    if start < today:
        raise ValueError("Choose a start date today or later.")
    if not 1 <= capacity <= 100:
        raise ValueError("Capacity must be between 1 and 100.")
    return name, start, capacity


def graduation_summary(progress):
    days = [d for _, summary, _ in progress for d in summary["days"] if not d["future"]]
    return dict(weeks_opened=len(progress), days_logged=sum(d["updates"] > 0 for d in days),
                actions_completed=sum(d["done"] for d in days),
                reflections=sum(bool(ref and ref.get("reflection", "").strip()) for _, _, ref in progress))


def list_cohorts():
    from app.database import get_connection
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""SELECT c.*, COUNT(e.id) AS enrolled_count FROM foundations_cohorts c
            LEFT JOIN foundations_enrollments e ON e.cohort_id=c.id AND e.status='enrolled'
            WHERE c.program='foundations' GROUP BY c.id ORDER BY c.start_date,c.id""")
        return cur.fetchall()


def create_cohort(name, start, capacity, source_id):
    """Copy only programme configuration; never copy personal data or session links."""
    from app.database import get_connection
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM foundations_cohorts WHERE id=%s AND program='foundations' FOR SHARE", (source_id,))
        if not cur.fetchone():
            raise ValueError("Choose an existing Foundations curriculum.")
        cur.execute("SELECT COUNT(*) AS n FROM foundations_weeks WHERE cohort_id=%s", (source_id,))
        if cur.fetchone()["n"] != 16:
            raise ValueError("The source cohort must have all 16 programme weeks.")
        cur.execute("""INSERT INTO foundations_cohorts(name, program, start_date, capacity)
            VALUES (%s,'foundations',%s,%s) ON CONFLICT(name) DO NOTHING RETURNING id""", (name,start,capacity))
        row=cur.fetchone()
        if not row:
            raise ValueError("A cohort with this name already exists.")
        cid=row["id"]
        cur.execute("""INSERT INTO foundations_weeks(cohort_id,week_number,phase,title,description,start_date,end_date,member_content)
            SELECT %s,week_number,phase,title,description,%s::date+(week_number-1)*7,
                %s::date+week_number*7-1,member_content
            FROM foundations_weeks WHERE cohort_id=%s""",(cid,start,start,source_id))
        cur.execute("""INSERT INTO foundations_curriculum(cohort_id,week_number,section,title,body,sort_order,frequency,target_count,retired_from_week)
            SELECT %s,week_number,section,title,body,sort_order,frequency,target_count,retired_from_week
            FROM foundations_curriculum WHERE cohort_id=%s""",(cid,source_id))
        cur.execute("""INSERT INTO foundations_cohort_resources(cohort_id,week_number,member_content)
            SELECT %s,week_number,member_content FROM foundations_cohort_resources WHERE cohort_id=%s""",(cid,source_id))
        cur.execute("""INSERT INTO foundations_cohort_teaching(cohort_id,week_number,section,title,body)
            SELECT %s,week_number,section,title,body FROM foundations_cohort_teaching WHERE cohort_id=%s""",(cid,source_id))
        return cid


def get_graduation(enrollment_id):
    from app.database import get_connection
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM foundations_graduations WHERE enrollment_id=%s",(enrollment_id,))
        return cur.fetchone() or {}


def cohort_graduations(cohort_id):
    from app.database import get_connection
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""SELECT g.* FROM foundations_graduations g JOIN foundations_enrollments e
            ON e.id=g.enrollment_id WHERE e.cohort_id=%s AND e.status='enrolled'""",(cohort_id,))
        return {g["enrollment_id"]:g for g in cur.fetchall()}


def save_graduation_reflection(enrollment_id, answers):
    from app.database import get_connection
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO foundations_graduations(enrollment_id,reflection,reflected_at)
            VALUES (%s,%s::jsonb,NOW()) ON CONFLICT(enrollment_id) DO UPDATE SET
            reflection=EXCLUDED.reflection,reflected_at=NOW()""",(enrollment_id,json.dumps(answers)))


def save_graduation_message(enrollment_id, message):
    from app.database import get_connection
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO foundations_graduations(enrollment_id,coach_message,reviewed_at)
            VALUES (%s,%s,NOW()) ON CONFLICT(enrollment_id) DO UPDATE SET
            coach_message=EXCLUDED.coach_message,reviewed_at=NOW()""",(enrollment_id,message))


def application_cohort(application_id):
    if not application_id:
        return None
    from app.database import get_connection
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""SELECT c.id,c.name FROM foundations_enrollments e JOIN foundations_cohorts c ON c.id=e.cohort_id
            WHERE e.application_id=%s AND e.status='enrolled' ORDER BY e.id LIMIT 1""",(application_id,))
        return cur.fetchone()
