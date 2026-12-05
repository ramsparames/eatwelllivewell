from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.auth import coach_is_logged_in
from app.services.foundations_cohort_service import (
    ensure_foundations_cohort_schema,
    current_week_number,
    get_cohort,
    get_weeks,
    get_week,
    get_actions,
    get_actions_through_week,
    add_action,
    save_week,
    publish_week,
    unpublish_week,
    get_sessions,
    add_session,
    get_member_engagement,
    get_cohort_posts,
    create_foundations_post,
    get_private_threads,
    get_private_messages,
    add_private_message,
    format_session_for_timezone,
)

router = APIRouter()
templates: Jinja2Templates | None = None

def set_templates(template_engine: Jinja2Templates) -> None:
    global templates
    templates = template_engine

def _week_dates(start_date, week_number):
    start = start_date + timedelta(days=(week_number - 1) * 7)
    return start, start + timedelta(days=6)

def _display_ist(dt):
    if not dt:
        return None
    try:
        return dt.astimezone(ZoneInfo("Asia/Kolkata")).strftime("%d %b · %I:%M %p")
    except (AttributeError, ValueError):
        return dt.strftime("%d %b · %I:%M %p")

def _require_coach(request: Request):
    authenticated = coach_is_logged_in(request)
    if not authenticated:
        print(
            "[Foundations auth] session_authenticated=False "
            f"path={request.url.path} "
            f"session={dict(request.session)} "
            f"cookie_present={bool(request.headers.get('cookie'))}"
        )
        return RedirectResponse(f"/coach/login?next={request.url.path}", status_code=303)
    return None

@router.get("/dashboard/foundations", response_class=HTMLResponse)
def foundations_cohort(request: Request, week: int | None = None):
    redirect = _require_coach(request)
    if redirect:
        return redirect
    ensure_foundations_cohort_schema()
    cohort = get_cohort()
    if not cohort:
        raise HTTPException(status_code=404, detail="Foundations cohort not found")
    today_ist = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    current_week = current_week_number(cohort["start_date"], today_ist)
    current_week = max(1, min(16, current_week))
    week_data = get_week(cohort["id"], current_week)
    week_start, week_end = _week_dates(cohort["start_date"], current_week)
    weeks = get_weeks(cohort["id"])
    for w in weeks:
        w["week_start"], w["week_end"] = _week_dates(cohort["start_date"], w["week_number"])
    actions = get_actions(cohort["id"], current_week)
    sessions = get_sessions(cohort["id"], current_week)
    sessions = [format_session_for_timezone(s, "Asia/Kolkata") for s in sessions]
    engagement = get_member_engagement(cohort["id"], current_week)
    posts = get_cohort_posts(cohort["id"])
    private_threads = get_private_threads(cohort["id"])
    for post in posts:
        post["display_created_at"] = _display_ist(post.get("created_at"))
    for thread in private_threads:
        thread["display_last_message_at"] = _display_ist(thread.get("last_message_at"))
    for member in engagement:
        member["display_last_action_activity"] = _display_ist(member.get("last_action_activity"))
    return templates.TemplateResponse(
        "coach/foundations_cohort.html",
        {
            "request": request,
            "active_nav": "foundations",
            "cohort": cohort,
            "weeks": weeks,
            "selected_week": current_week,
            "week_data": week_data,
            "week_start": week_start,
            "week_end": week_end,
            "actions": actions,
            "sessions": sessions,
            "engagement": engagement,
            "posts": posts,
            "private_threads": private_threads,
        },
    )

@router.post("/dashboard/foundations/publish")
def foundations_publish_week(request: Request, week_number: int = Form(...), action: str = Form("publish")):
    redirect = _require_coach(request)
    if redirect:
        return redirect
    cohort = get_cohort()
    if not cohort:
        raise HTTPException(status_code=404, detail="Foundations cohort not found")
    if action == "unpublish":
        unpublish_week(cohort["id"], week_number)
    else:
        publish_week(cohort["id"], week_number)
    return RedirectResponse(f"/dashboard/foundations/edit?week={week_number}", status_code=303)

@router.post("/dashboard/foundations/week")
def foundations_save_week(
    request: Request,
    week_number: int = Form(...),
    title: str = Form(...),
    description: str = Form(""),
    teaching: str = Form(""),
    reflection_prompt: str = Form(""),
):
    redirect = _require_coach(request)
    if redirect:
        return redirect
    cohort = get_cohort()
    if not cohort:
        raise HTTPException(status_code=404, detail="Foundations cohort not found")
    save_week(cohort["id"], week_number, title, description, teaching, reflection_prompt)
    return RedirectResponse(f"/dashboard/foundations?week={week_number}&saved=week", status_code=303)

@router.post("/dashboard/foundations/action")
def foundations_add_action(
    request: Request,
    week_number: int = Form(...),
    action_name: str = Form(...),
    target_count: str = Form(""),
    target_unit: str = Form(""),
):
    redirect = _require_coach(request)
    if redirect:
        return redirect
    cohort = get_cohort()
    if not cohort:
        raise HTTPException(status_code=404, detail="Foundations cohort not found")
    parsed_count = int(target_count) if target_count.strip() else None
    add_action(cohort["id"], week_number, action_name, parsed_count, target_unit)
    return RedirectResponse(f"/dashboard/foundations?week={week_number}&saved=action", status_code=303)

@router.post("/dashboard/foundations/session")
def foundations_add_session(
    request: Request,
    week_number: int = Form(...),
    session_type: str = Form(...),
    title: str = Form(...),
    session_date: str = Form(""),
    session_time: str = Form(""),
    meeting_url: str = Form(""),
    notes: str = Form(""),
):
    redirect = _require_coach(request)
    if redirect:
        return redirect
    cohort = get_cohort()
    if not cohort:
        raise HTTPException(status_code=404, detail="Foundations cohort not found")
    parsed_date = date.fromisoformat(session_date) if session_date.strip() else None
    add_session(cohort["id"], week_number, session_type, title, parsed_date, session_time, meeting_url, notes)
    return RedirectResponse(f"/dashboard/foundations?week={week_number}&saved=session", status_code=303)

@router.post("/dashboard/foundations/community")
def foundations_coach_post(request: Request, body: str = Form(...)):
    redirect = _require_coach(request)
    if redirect:
        return redirect
    cohort = get_cohort()
    if not cohort:
        raise HTTPException(status_code=404, detail="Foundations cohort not found")
    if body.strip():
        create_foundations_post(cohort["id"], None, body, "coach")
    return RedirectResponse("/dashboard/foundations", status_code=303)

@router.get("/dashboard/foundations/private/{thread_id}", response_class=HTMLResponse)
def foundations_private_thread(request: Request, thread_id: int):
    redirect = _require_coach(request)
    if redirect:
        return redirect
    cohort = get_cohort()
    threads = get_private_threads(cohort["id"]) if cohort else []
    thread = next((t for t in threads if t["id"] == thread_id), None)
    if not thread:
        raise HTTPException(status_code=404, detail="Private conversation not found")
    messages = get_private_messages(thread_id)
    return templates.TemplateResponse(
        "coach/foundations_private.html",
        {"request": request, "active_nav": "foundations", "cohort": cohort, "thread": thread, "messages": messages},
    )

@router.post("/dashboard/foundations/private/{thread_id}")
def foundations_private_reply(request: Request, thread_id: int, body: str = Form(...)):
    redirect = _require_coach(request)
    if redirect:
        return redirect
    if body.strip():
        add_private_message(thread_id, "coach", body)
    return RedirectResponse(f"/dashboard/foundations/private/{thread_id}", status_code=303)


@router.get("/dashboard/foundations/history", response_class=HTMLResponse)
def foundations_history(request: Request):
    redirect = _require_coach(request)
    if redirect:
        return redirect
    ensure_foundations_cohort_schema()
    cohort = get_cohort()
    if not cohort:
        raise HTTPException(status_code=404, detail="Foundations cohort not found")
    weeks = get_weeks(cohort["id"])
    return templates.TemplateResponse("coach/foundations_history.html", {"request": request, "active_nav": "foundations", "cohort": cohort, "weeks": weeks})

@router.get("/dashboard/foundations/edit", response_class=HTMLResponse)
def foundations_edit_week(request: Request, week: int = 1):
    redirect = _require_coach(request)
    if redirect:
        return redirect
    ensure_foundations_cohort_schema()
    cohort = get_cohort()
    if not cohort:
        raise HTTPException(status_code=404, detail="Foundations cohort not found")
    selected_week = max(1, min(16, week))
    week_data = get_week(cohort["id"], selected_week)
    week_start, week_end = _week_dates(cohort["start_date"], selected_week)
    weeks = get_weeks(cohort["id"])
    for w in weeks:
        w["week_start"], w["week_end"] = _week_dates(cohort["start_date"], w["week_number"])
    actions = get_actions(cohort["id"], selected_week)
    cumulative_actions = get_actions_through_week(cohort["id"], selected_week)
    sessions = [format_session_for_timezone(s, "Asia/Kolkata") for s in get_sessions(cohort["id"], selected_week)]
    return templates.TemplateResponse("coach/foundations_week_editor.html", {"request": request, "active_nav": "foundations", "cohort": cohort, "weeks": weeks, "selected_week": selected_week, "week_data": week_data, "week_start": week_start, "week_end": week_end, "actions": actions, "cumulative_actions": cumulative_actions, "sessions": sessions})
