from datetime import date
from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.auth import coach_is_logged_in
from app.services.foundations_cohort_service import (
    ensure_foundations_cohort_schema,
    get_cohort,
    get_weeks,
    get_week,
    get_actions,
    get_actions_through_week,
    add_action,
    save_week,
    get_sessions,
    add_session,
    get_member_engagement,
)

router = APIRouter()
templates: Jinja2Templates | None = None

def set_templates(template_engine: Jinja2Templates) -> None:
    global templates
    templates = template_engine

def _require_coach(request: Request):
    if not coach_is_logged_in(request):
        return RedirectResponse("/coach/login", status_code=303)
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
    current_week = week or 1
    current_week = max(1, min(16, current_week))
    week_data = get_week(cohort["id"], current_week)
    weeks = get_weeks(cohort["id"])
    actions = get_actions(cohort["id"], current_week)
    cumulative_actions = get_actions_through_week(cohort["id"], current_week)
    sessions = get_sessions(cohort["id"], current_week)
    engagement = get_member_engagement(cohort["id"], current_week)
    return templates.TemplateResponse(
        "coach/foundations_cohort.html",
        {
            "request": request,
            "active_nav": "foundations",
            "cohort": cohort,
            "weeks": weeks,
            "selected_week": current_week,
            "week_data": week_data,
            "actions": actions,
            "cumulative_actions": cumulative_actions,
            "sessions": sessions,
            "engagement": engagement,
        },
    )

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
