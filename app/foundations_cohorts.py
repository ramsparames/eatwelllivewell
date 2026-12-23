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


def validate_new_cohort(name, start, capacity, actual_today):
    """New cohorts may overlap; only the real calendar date limits backdating."""
    name = name.strip()
    if not name or len(name) > 120:
        raise ValueError("Enter a cohort name (1–120 characters).")
    try:
        start = date.fromisoformat(start)
    except (ValueError, TypeError) as exc:
        raise ValueError("Choose a valid start date.") from exc
    if start < actual_today:
        raise ValueError("Choose a start date on or after today’s actual calendar date.")
    if not 1 <= capacity <= 100:
        raise ValueError("Capacity must be between 1 and 100.")
    return name, start, capacity



def is_foundations_application(data):
    """Single eligibility rule for the CRM UI and transactional enrolment."""
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except (ValueError, TypeError):
            return False
    return isinstance(data, dict) and (
        data.get("form_type") == "foundations_application"
        or str(data.get("program") or "").strip().lower() == "foundations"
    )


def enrolment_cohort_options(cohorts, today):
    """Include active/upcoming cohorts; show full ones but never offer their seats."""
    options = []
    for cohort in cohorts:
        lifecycle = cohort_status(cohort["start_date"], today)
        if lifecycle == "Completed":
            continue
        capacity, enrolled = cohort["capacity"], cohort["enrolled_count"]
        remaining = None if capacity is None else max(0, capacity - enrolled)
        options.append(dict(cohort, lifecycle=lifecycle, seats_remaining=remaining,
                            can_enrol=remaining is None or remaining > 0))
    return options

def graduation_summary(progress):
    days = [d for _, summary, _ in progress for d in summary["days"] if not d["future"]]
    return dict(weeks_opened=len(progress), days_logged=sum(d["updates"] > 0 for d in days),
                actions_completed=sum(d["done"] for d in days),
                reflections=sum(bool(ref and ref.get("reflection", "").strip()) for _, _, ref in progress))



def graduation_habits(progress):
    """Aggregate only assigned, elapsed days. Keep instruction changes visible."""
    daily, weekly, once = {}, {}, {}
    for week, summary, _ in sorted(progress, key=lambda x: x[0]["week_number"]):
        number = week["week_number"]
        for frequency, groups in (("daily", daily), ("weekly", weekly), ("once", once)):
            for item in summary.get(frequency, []):
                states = item["day_states"]
                elapsed = [state for state in states if state != "future"]
                if not elapsed:
                    continue
                # Separate revised personal instructions rather than attributing
                # old completions to a new goal. One-time actions remain unique.
                key = item["id"] if frequency == "once" else (item["id"], item["body"])
                row = groups.setdefault(key, dict(body=item["body"], weeks=[], done=0,
                    not_done=0, no_log=0, last_done=None, target=0, weeks_met=0,
                    finished_weeks=0, ongoing=[], completed=False))
                row["weeks"].append(number)
                if frequency == "once" and (not row["completed"] or "done" in elapsed):
                    row["body"] = item["body"]
                row["done"] += elapsed.count("done")
                row["not_done"] += elapsed.count("not done")
                row["no_log"] += elapsed.count("no log")
                for day, state in zip(summary["days"], states):
                    if state == "done":
                        row["last_done"] = day["date"]
                if frequency == "once":
                    row["completed"] = row["done"] > 0
                elif frequency == "weekly":
                    count, target = elapsed.count("done"), item["target"]
                    if "future" in states:
                        row["ongoing"].append(dict(week=number, done=count, target=target))
                    else:
                        row["finished_weeks"] += 1
                        row["target"] += target
                        row["weeks_met"] += int(count >= target)
    for groups in (daily, weekly, once):
        for row in groups.values():
            # Compact contiguous week ranges while keeping gaps explicit.
            ranges = []
            for number in row["weeks"]:
                if ranges and number == ranges[-1][-1] + 1:
                    ranges[-1].append(number)
                else:
                    ranges.append([number])
            row["week_label"] = ", ".join(
                str(r[0]) if len(r) == 1 else f"{r[0]}–{r[-1]}" for r in ranges
            )
    return dict(daily=list(daily.values()), weekly=list(weekly.values()), once=list(once.values()))


def graduation_review_status(graduation):
    """A previously shared note stays visible, but flag newer submissions."""
    if not graduation.get("coach_message"):
        return "Review pending"
    submitted = graduation.get("submitted_at")
    reviewed = graduation.get("reviewed_at")
    if submitted and (not reviewed or reviewed < submitted):
        return "Review update needed"
    if not submitted and graduation.get("reflection"):
        return "Review sent · draft"
    return "Review sent"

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


def save_graduation_reflection(enrollment_id, answers, submit, revision):
    """Atomic optimistic lock: stale forms cannot overwrite submitted or reopened answers."""
    from app.database import get_connection
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO foundations_graduations AS g
            (enrollment_id,reflection,reflected_at,submitted_at,reflection_revision)
            SELECT %s,%s::jsonb,NOW(),CASE WHEN %s THEN NOW() ELSE NULL END,1
            WHERE %s=0 OR EXISTS (SELECT 1 FROM foundations_graduations WHERE enrollment_id=%s)
            ON CONFLICT(enrollment_id) DO UPDATE SET
                reflection=EXCLUDED.reflection,reflected_at=EXCLUDED.reflected_at,
                submitted_at=EXCLUDED.submitted_at,reflection_revision=g.reflection_revision+1
            WHERE g.submitted_at IS NULL AND g.reflection_revision=%s
            RETURNING enrollment_id""",(enrollment_id,json.dumps(answers),submit,revision,enrollment_id,revision))
        return cur.fetchone() is not None


def reopen_graduation_reflection(enrollment_id, revision):
    from app.database import get_connection
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""UPDATE foundations_graduations SET submitted_at=NULL,
            reflection_revision=reflection_revision+1
            WHERE enrollment_id=%s AND submitted_at IS NOT NULL AND reflection_revision=%s
            RETURNING enrollment_id""",(enrollment_id,revision))
        return cur.fetchone() is not None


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
        cur.execute("""SELECT c.id,c.name,c.start_date,e.client_id,e.id AS enrollment_id,
                e.payment_status,e.payment_confirmed_at,e.welcome_pending,
                w.id AS email_attempt_id,w.status AS email_status,w.started_at AS email_attempted_at,
                COALESCE(p.enabled,FALSE) AS portal_enabled, p.client_id IS NOT NULL AS portal_exists
            FROM foundations_enrollments e JOIN foundations_cohorts c ON c.id=e.cohort_id
            LEFT JOIN client_portal_access p ON p.client_id=e.client_id
            LEFT JOIN LATERAL (SELECT id,status,started_at FROM foundations_welcome_attempts
                               WHERE enrollment_id=e.id ORDER BY id DESC LIMIT 1) w ON TRUE
            WHERE e.application_id=%s AND e.status='enrolled' AND c.program='foundations'
            ORDER BY e.id LIMIT 1""",(application_id,))
        return cur.fetchone()
