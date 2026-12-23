"""Three fixed weekly session slots for the Foundations cohort."""
from datetime import date, time
from hashlib import sha256
import json
from urllib.parse import urlsplit

SESSION_SLOTS = (
    ("group", "Group coaching"),
    ("strength", "Strength session 1"),
    ("strength2", "Strength session 2"),
)
FIELDS = ("title", "date", "time", "url")
SESSION_KEYS = tuple(f"{prefix}_session_{key}" for prefix, _ in SESSION_SLOTS for key in FIELDS)


def has_session_schedule(week):
    return any(week.get(key) for key in SESSION_KEYS)


def session_copy_options(weeks, target):
    """Only configured, earlier weeks from the selected cohort."""
    return sorted(
        (w for w in weeks if w["cohort_id"] == target["cohort_id"]
         and w["week_number"] < target["week_number"] and has_session_schedule(w)),
        key=lambda w: w["week_number"], reverse=True,
    )


def copied_sessions(source, target):
    if source not in session_copy_options([source], target):
        raise ValueError("Choose a scheduled earlier week in this cohort.")
    offset = target["start_date"] - source["start_date"]
    result = {}
    for prefix, _ in SESSION_SLOTS:
        for key in FIELDS:
            field = f"{prefix}_session_{key}"
            value = source.get(field)
            if key == "date" and value:
                shifted = value + offset
                value = shifted if target["start_date"] <= shifted <= target["end_date"] else None
            if key == "url" and not safe_meeting_url(value):
                value = None
            result[field] = value
    return result


def session_copy_revision(source, target):
    # Detect a changed source or destination between preview and Save.
    values = [[w[k] for k in ("cohort_id", "week_number", "start_date", "end_date")]
              + [w.get(k) for k in SESSION_KEYS] for w in (source, target)]
    return sha256(json.dumps(values, default=str).encode()).hexdigest()


def validate_copied_sessions(form, source, target):
    copy = copied_sessions(source, target)
    # Never trust submitted titles; keep the original names and fixed session slots.
    fields = dict(form)
    for prefix, _ in SESSION_SLOTS:
        key = f"{prefix}_session_title"
        fields[key] = copy[key] or ""
    return validate_sessions(fields, target["start_date"], target["end_date"])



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


def save_sessions(cohort_id, week, sessions, expected=None):
    from app.database import get_connection
    # Only touch scheduling columns: never accidentally overwrite published
    # state, learning resources or member tracking during a session edit.
    keys = SESSION_KEYS
    assignments = ", ".join(f"{key}=%s" for key in keys)
    guard = ""
    params = [sessions[key] for key in keys] + [cohort_id, week]
    if expected is not None:
        guard = " AND " + " AND ".join(f"{key} IS NOT DISTINCT FROM %s" for key in keys)
        params += [expected.get(key) for key in keys]
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            f"UPDATE foundations_weeks SET {assignments}, updated_at=NOW() WHERE cohort_id=%s AND week_number=%s{guard}",
            params,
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
