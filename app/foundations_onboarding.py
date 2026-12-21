"""Private member onboarding, scoped to the enrolled member and cohort."""
STEP_COLUMNS = {
    "welcome": "welcome_done",
    "routine": "routine_done",
    "community": "community_done",
    "support": "support_done",
}
STEP_LABELS = {
    "welcome": "Welcome from Sushma",
    "profile": "Tell us about yourself",
    "routine": "Know your weekly routine",
    "community": "Meet your community",
    "support": "Know where to ask for help",
}


def onboarding_state(row):
    row = row or {}
    steps = {key: bool(row.get(col)) for key, col in STEP_COLUMNS.items()}
    steps["profile"] = bool((row.get("profile_goal") or "").strip())
    count = sum(steps.values())
    return {
        "steps": steps,
        "count": count,
        "total": len(STEP_LABELS),
        "status": "Ready" if count == len(STEP_LABELS) else "In progress" if count else "Not started",
        "profile_goal": row.get("profile_goal") or "",
        "profile_routine": row.get("profile_routine") or "",
        "profile_support": row.get("profile_support") or "",
        "updated_at": row.get("updated_at"),
        "labels": STEP_LABELS,
    }


def show_onboarding_home(today, start, first_week_published):
    return today < start or not first_week_published


def validate_profile(goal, routine, support):
    values = tuple(value.strip() for value in (goal, routine, support))
    if not values[0] or any(len(value) > 2000 for value in values):
        raise ValueError("Please enter your goal; each answer must be at most 2000 characters.")
    return values


def get_onboarding(enrollment_id, client_id):
    from app.database import get_connection
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""SELECT o.* FROM foundations_onboarding o
            JOIN foundations_enrollments e ON e.id=o.enrollment_id AND e.client_id=o.client_id
            WHERE e.id=%s AND e.client_id=%s AND e.status='enrolled'""", (enrollment_id, client_id))
        return onboarding_state(cur.fetchone())


def get_cohort_onboarding(cohort_id):
    from app.database import get_connection
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""SELECT o.* FROM foundations_onboarding o
            JOIN foundations_enrollments e ON e.id=o.enrollment_id AND e.client_id=o.client_id
            WHERE e.cohort_id=%s AND e.status='enrolled'""", (cohort_id,))
        return {row["enrollment_id"]: onboarding_state(row) for row in cur.fetchall()}


def save_onboarding_step(enrollment_id, client_id, step, completed):
    column = STEP_COLUMNS.get(step)
    if not column:
        raise ValueError("Invalid onboarding step.")
    from app.database import get_connection
    with get_connection() as conn, conn.cursor() as cur:
        # column is from a fixed allowlist, never supplied SQL.
        cur.execute(f"""INSERT INTO foundations_onboarding (enrollment_id, client_id, {column})
            SELECT id, client_id, %s FROM foundations_enrollments
            WHERE id=%s AND client_id=%s AND status='enrolled'
            ON CONFLICT (enrollment_id, client_id) DO UPDATE
            SET {column}=EXCLUDED.{column}, updated_at=NOW()""", (completed, enrollment_id, client_id))
        if cur.rowcount != 1:
            raise ValueError("Enrolment is no longer active.")


def save_onboarding_profile(enrollment_id, client_id, goal, routine, support):
    goal, routine, support = validate_profile(goal, routine, support)
    from app.database import get_connection
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO foundations_onboarding
            (enrollment_id, client_id, profile_goal, profile_routine, profile_support)
            SELECT id, client_id, %s, %s, %s FROM foundations_enrollments
            WHERE id=%s AND client_id=%s AND status='enrolled'
            ON CONFLICT (enrollment_id, client_id) DO UPDATE SET
            profile_goal=EXCLUDED.profile_goal, profile_routine=EXCLUDED.profile_routine,
            profile_support=EXCLUDED.profile_support, updated_at=NOW()""",
            (goal, routine, support, enrollment_id, client_id))
        if cur.rowcount != 1:
            raise ValueError("Enrolment is no longer active.")
