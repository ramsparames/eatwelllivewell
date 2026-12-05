from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.services.client_portal_service import get_client_by_token
from app.services.foundations_cohort_service import (
    ensure_foundations_cohort_schema,
    current_week_number,
    get_cohort,
    get_member_enrollment,
    get_week,
    get_weeks,
    get_member_actions,
    get_sessions,
    save_action_log,
    get_member_reflection,
    save_reflection,
    get_foundations_home_data,
    create_foundations_post,
    get_or_create_private_thread,
    add_private_message,
    get_local_today,
    get_member_timezone,
    format_session_for_timezone,
    get_member_history,
)

router = APIRouter()
BASE_DIR = Path(__file__).resolve().parents[2]
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


def _member(access_token: str):
    ensure_foundations_cohort_schema()
    client = get_client_by_token(access_token)
    if not client or str(client.get("program") or "").strip().lower() != "foundations":
        raise HTTPException(status_code=404, detail="Foundations member not found")
    enrollment = get_member_enrollment(client["id"])
    if not enrollment:
        raise HTTPException(status_code=404, detail="Foundations enrolment not found")
    return client, enrollment


def _week_dates(start_date, week_number):
    week_start = start_date + timedelta(days=(week_number - 1) * 7)
    return week_start, week_start + timedelta(days=6)

def _display_local(dt, timezone_name):
    if not dt:
        return None
    try:
        return dt.astimezone(ZoneInfo(timezone_name)).strftime("%d %b · %I:%M %p")
    except (AttributeError, ValueError):
        return dt.strftime("%d %b · %I:%M %p")

@router.get("/client/{access_token}/foundations", response_class=HTMLResponse)
def foundations_member_home(request: Request, access_token: str, week: int | None = None, tab: str = "overview"):
    client, enrollment = _member(access_token)
    today = get_local_today(client)
    current_week = current_week_number(enrollment["start_date"], today)
    selected_week = current_week
    week_start, week_end = _week_dates(enrollment["start_date"], selected_week)
    tab = tab if tab in {"overview", "actions", "community", "sessions", "reflect", "private"} else "overview"
    cohort = get_cohort()
    week_data = get_week(enrollment["cohort_id"], selected_week)
    weeks = get_weeks(enrollment["cohort_id"])
    actions = get_member_actions(enrollment["id"], enrollment["cohort_id"], selected_week)
    sessions = get_sessions(enrollment["cohort_id"], selected_week)
    reflection = get_member_reflection(enrollment["id"], selected_week)
    posts, sessions, private_thread, private_messages = get_foundations_home_data(enrollment["id"], enrollment["cohort_id"], client["id"], selected_week)
    member_timezone = get_member_timezone(client)
    sessions = [format_session_for_timezone(s, member_timezone) for s in sessions]
    for post in posts:
        post["display_created_at"] = _display_local(post.get("created_at"), member_timezone)
    for message in private_messages:
        message["display_created_at"] = _display_local(message.get("created_at"), member_timezone)

    return templates.TemplateResponse(
        "client/foundations_home.html",
        {
            "request": request,
            "client": client,
            "access_token": access_token,
            "active_tab": "foundations",
            "cohort": cohort,
            "enrollment": enrollment,
            "current_week": current_week,
            "selected_week": selected_week,
            "week_data": week_data,
            "weeks": weeks,
            "actions": actions,
            "sessions": sessions,
            "reflection": reflection,
            "posts": posts,
            "private_thread": private_thread,
            "private_messages": private_messages,
            "today": today,
            "week_start": week_start,
            "week_end": week_end,
            "tab": tab,
            "is_current_week": True,
            "member_timezone": get_member_timezone(client),
        },
    )

@router.post("/client/{access_token}/foundations/action")
def foundations_mark_action(
    access_token: str,
    action_id: int = Form(...),
    completed: bool = Form(False),
    week: int = Form(...),
):
    client, enrollment = _member(access_token)
    selected_week = max(1, min(16, week))
    week_start, _ = _week_dates(enrollment["start_date"], selected_week)
    save_action_log(enrollment["id"], action_id, week_start, completed)
    if selected_week == current_week_number(enrollment["start_date"], get_local_today(client)):
        return RedirectResponse(f"/client/{access_token}/foundations?tab=actions", status_code=303)
    return RedirectResponse(f"/client/{access_token}/foundations/history?week={selected_week}&tab=actions", status_code=303)

@router.post("/client/{access_token}/foundations/reflection")
def foundations_save_reflection(
    access_token: str,
    week_number: int = Form(...),
    wins: str = Form(""),
    challenges: str = Form(""),
    support_needed: str = Form(""),
):
    client, enrollment = _member(access_token)
    save_reflection(enrollment["id"], week_number, wins, challenges, support_needed)
    return RedirectResponse(f"/client/{access_token}/foundations?tab=reflect", status_code=303)


@router.post("/client/{access_token}/foundations/community")
def foundations_post_to_community(access_token: str, body: str = Form(...)):
    client, enrollment = _member(access_token)
    if body.strip():
        create_foundations_post(enrollment["cohort_id"], client["id"], body, "member")
    return RedirectResponse(f"/client/{access_token}/foundations?tab=community", status_code=303)

@router.post("/client/{access_token}/foundations/private")
def foundations_private_message(access_token: str, body: str = Form(...)):
    _, enrollment = _member(access_token)
    if body.strip():
        thread = get_or_create_private_thread(enrollment["id"])
        add_private_message(thread["id"], "member", body)
    return RedirectResponse(f"/client/{access_token}/foundations?tab=private", status_code=303)


@router.get("/client/{access_token}/foundations/history", response_class=HTMLResponse)
def foundations_history(request: Request, access_token: str, week: int | None = None, tab: str = "overview"):
    client, enrollment = _member(access_token)
    history = get_member_history(enrollment["id"], enrollment["cohort_id"])
    today = get_local_today(client)
    current_week = current_week_number(enrollment["start_date"], today)
    if week:
        selected_week = max(1, min(16, week))
        week_start, week_end = _week_dates(enrollment["start_date"], selected_week)
        week_data = get_week(enrollment["cohort_id"], selected_week)
        if not week_data or not week_data.get("published_at") or selected_week > current_week:
            return RedirectResponse(f"/client/{access_token}/foundations/history", status_code=303)
        actions = get_member_actions(enrollment["id"], enrollment["cohort_id"], selected_week)
        reflection = get_member_reflection(enrollment["id"], selected_week)
        posts, sessions, private_thread, private_messages = get_foundations_home_data(enrollment["id"], enrollment["cohort_id"], client["id"], selected_week)
        member_timezone = get_member_timezone(client)
        sessions = [format_session_for_timezone(s, member_timezone) for s in sessions]
        for post in posts:
            post["display_created_at"] = _display_local(post.get("created_at"), member_timezone)
        for message in private_messages:
            message["display_created_at"] = _display_local(message.get("created_at"), member_timezone)
        return templates.TemplateResponse("client/foundations_home.html", {"request": request, "client": client, "access_token": access_token, "active_tab": "foundations", "cohort": get_cohort(), "enrollment": enrollment, "current_week": current_week, "selected_week": selected_week, "week_data": week_data, "weeks": get_weeks(enrollment["cohort_id"]), "actions": actions, "sessions": sessions, "reflection": reflection, "posts": posts, "private_thread": private_thread, "private_messages": private_messages, "today": today, "week_start": week_start, "week_end": week_end, "member_timezone": member_timezone, "week_published": True, "tab": tab if tab in {"overview", "actions", "community", "sessions", "reflect", "private"} else "overview", "is_current_week": selected_week == current_week, "history_mode": True})
    history_rows = []
    for week_row, reflection_row in history:
        week_start, week_end = _week_dates(enrollment["start_date"], week_row["week_number"])
        history_rows.append((week_row, reflection_row, week_start, week_end))
    return templates.TemplateResponse("client/foundations_history.html", {"request": request, "client": client, "access_token": access_token, "active_tab": "foundations", "history_rows": history_rows, "current_week": current_week, "member_timezone": get_member_timezone(client)})
@router.post("/client/{access_token}/foundations/timezone")
def foundations_set_timezone(access_token: str, timezone: str = Form(...)):
    client, _ = _member(access_token)
    allowed = {"Asia/Kolkata", "Asia/Dubai", "Asia/Singapore", "Europe/London", "America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles", "Australia/Sydney"}
    if timezone not in allowed:
        timezone = "Asia/Kolkata"
    from app.database import get_connection
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE clients SET timezone=%s WHERE id=%s", (timezone, client["id"]))
    return RedirectResponse(f"/client/{access_token}/foundations", status_code=303)
