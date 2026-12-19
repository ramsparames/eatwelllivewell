"""Three fixed weekly session slots for the Foundations cohort."""
from datetime import date, time
from urllib.parse import urlsplit

SESSION_SLOTS = (
    ("group", "Group coaching"),
    ("strength", "Strength session 1"),
    ("strength2", "Strength session 2"),
)
FIELDS = ("title", "date", "time", "url")


def safe_meeting_url(value):
    if not value or len(value) > 2048 or any(c.isspace() for c in value):
        return False
    try:
        url = urlsplit(value)
        return url.scheme == "https" and bool(url.hostname) and not url.username and not url.password
    except ValueError:
        return False


def validate_sessions(form, start, end):
    result = {}
    for prefix, label in SESSION_SLOTS:
        fields = {key: str(form.get(f"{prefix}_session_{key}", "")).strip() for key in FIELDS}
        if len(fields["title"]) > 200:
            raise ValueError(f"{label}: session name is too long.")
        try:
            day = date.fromisoformat(fields["date"]) if fields["date"] else None
            when = time.fromisoformat(fields["time"]) if fields["time"] else None
        except ValueError as error:
            raise ValueError(f"{label}: enter a valid date and time.") from error
        if day and not start <= day <= end:
            raise ValueError(f"{label}: date must fall within the programme week.")
        if when and when.tzinfo is not None:
            raise ValueError(f"{label}: enter a local IST time.")
        if fields["url"] and not safe_meeting_url(fields["url"]):
            raise ValueError(f"{label}: enter a valid HTTPS meeting link.")
        result.update({f"{prefix}_session_{key}": value for key, value in zip(FIELDS, (fields["title"] or None, day, when, fields["url"] or None))})
    return result


def save_sessions(cohort_id, week, sessions):
    from app.database import get_connection
    # Only touch scheduling columns: never accidentally overwrite published
    # state, learning resources or member tracking during a session edit.
    keys = [f"{prefix}_session_{key}" for prefix, _ in SESSION_SLOTS for key in FIELDS]
    assignments = ", ".join(f"{key}=%s" for key in keys)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            f"UPDATE foundations_weeks SET {assignments}, updated_at=NOW() WHERE cohort_id=%s AND week_number=%s",
            [sessions[key] for key in keys] + [cohort_id, week],
        )
        return cur.rowcount == 1


def member_sessions(week):
    sessions = []
    for prefix, label in SESSION_SLOTS:
        row = {key: week.get(f"{prefix}_session_{key}") for key in FIELDS}
        row["title"] = row["title"] or label
        row["url"] = row["url"] if safe_meeting_url(row["url"]) else None
        sessions.append(row)
    return sessions
