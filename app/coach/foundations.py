from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.auth import coach_is_logged_in
from app.foundations_habits import today_ist, active_week, action_specs, logs, summarize, open_next_week
from app.client.client_portal_service import ensure_portal_access
from app.database import (
    get_foundations_cohort,
    get_foundations_cohort_members,
    get_foundations_weeks,
    get_foundations_week,
    update_foundations_week,
    get_foundations_reflections_for_week,
    set_foundations_reflection_comment,
    get_foundations_curriculum,
)

router = APIRouter()
templates: Jinja2Templates | None = None


def set_templates(template_engine: Jinja2Templates) -> None:
    global templates
    templates = template_engine


@router.get("/dashboard/foundations", response_class=HTMLResponse)
def foundations_cohort(request: Request, week: int | None = None, member_id: int | None = None):
    if not coach_is_logged_in(request):
        return RedirectResponse("/coach/login", status_code=303)

    if templates is None:
        raise RuntimeError("Templates are not configured")

    cohort = get_foundations_cohort(
        "NourisHer Foundations — January 2027"
    )

    members = (
        get_foundations_cohort_members(cohort["id"])
        if cohort
        else []
    )
    for member in members:
        member["portal_url"] = None
        if member.get("client_id"):
            portal = ensure_portal_access(member["client_id"])
            if portal:
                member["portal_url"] = f"/foundations/member/{portal['access_token']}"

    weeks = get_foundations_weeks(cohort["id"]) if cohort else []
    today = today_ist()
    current = active_week(weeks, today)
    selected = next((w for w in weeks if w["week_number"] == week and w["published"]), None) if week else current
    records = logs(cohort["id"]) if cohort else []
    specs = action_specs(cohort["id"], selected["week_number"]) if selected else []
    for member in members:
        member["activity"] = summarize(specs, selected, [x for x in records if x["client_id"] == member["client_id"]], today) if selected else None
    focused = next((m for m in members if m["client_id"] == member_id), None) if member_id else None
    return templates.TemplateResponse(
        "coach/foundations_cohort.html",
        {
            "request": request,
            "active_nav": "foundations",
            "cohort": cohort,
            "members": members,
            "weeks": weeks, "today": today, "selected": selected, "current": current, "focused": focused,
            "next_week": next((w for w in weeks if w["week_number"] == max([x["week_number"] for x in weeks if x["published"]] or [0])+1), None),
        },
    )


def _get_cohort():
    return get_foundations_cohort("NourisHer Foundations — January 2027")


@router.get("/dashboard/foundations/workspace", response_class=HTMLResponse)
def foundations_workspace(request: Request, tab: str = "current", week: int | None = None):
    if not coach_is_logged_in(request):
        return RedirectResponse("/coach/login", status_code=303)
    if templates is None:
        raise RuntimeError("Templates are not configured")

    cohort = _get_cohort()
    if not cohort:
        return RedirectResponse("/dashboard/foundations", status_code=303)

    weeks = get_foundations_weeks(cohort["id"])
    if week is None:
        today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
        current = next((w for w in weeks if w["start_date"] <= today <= w["end_date"]), None)
        week = current["week_number"] if current else (weeks[-1]["week_number"] if weeks and today > weeks[-1]["end_date"] else 1)
    week = max(1, min(16, week))
    selected = get_foundations_week(cohort["id"], week)
    reflections = get_foundations_reflections_for_week(cohort["id"], week)
    curriculum = get_foundations_curriculum(cohort["id"], week)

    return templates.TemplateResponse(
        "coach/foundations_workspace.html",
        {
            "request": request,
            "active_nav": "foundations",
            "cohort": cohort,
            "weeks": weeks,
            "selected_week": selected,
            "tab": tab if tab in {"current", "history", "manage"} else "current",
            "reflections": reflections,
            "curriculum": curriculum,
            "next_week": next((w for w in weeks if w["week_number"] == max([x["week_number"] for x in weeks if x["published"]] or [0])+1), None),
        },
    )


@router.post("/dashboard/foundations/workspace/manage")
def foundations_manage_week(
    request: Request,
    week: int = Form(...),
    content_enabled: bool = Form(False),
    actions_enabled: bool = Form(False),
    group_session_enabled: bool = Form(False),
    strength_session_enabled: bool = Form(False),
    community_enabled: bool = Form(False),
    reflection_enabled: bool = Form(False),
    published: bool = Form(False),
    group_session_title: str = Form(""),
    group_session_date: str = Form(""),
    group_session_time: str = Form(""),
    group_session_url: str = Form(""),
    strength_session_title: str = Form(""),
    strength_session_date: str = Form(""),
    strength_session_time: str = Form(""),
    strength_session_url: str = Form(""),
    member_content: str = Form(""),
):
    if not coach_is_logged_in(request):
        return RedirectResponse("/coach/login", status_code=303)

    cohort = _get_cohort()
    if cohort:
        existing = get_foundations_week(cohort["id"], week)
        if not existing:
            return RedirectResponse("/dashboard/foundations", status_code=303)
        update_foundations_week(
            cohort["id"],
            week,
            True, True, True, True, True, True, existing["published"],
            group_session_title,
            group_session_date,
            group_session_time,
            group_session_url,
            strength_session_title,
            strength_session_date,
            strength_session_time,
            strength_session_url,
            member_content,
        )
    return RedirectResponse(
        f"/dashboard/foundations/workspace?tab=manage&week={week}",
        status_code=303,
    )


@router.post("/dashboard/foundations/workspace/reflection-comment")
def foundations_reflection_comment(request: Request, reflection_id: int = Form(...), week: int = Form(...), coach_comment: str = Form(...)):
    if not coach_is_logged_in(request):
        return RedirectResponse("/coach/login", status_code=303)
    set_foundations_reflection_comment(reflection_id, coach_comment)
    return RedirectResponse(f"/dashboard/foundations/workspace?tab=current&week={week}", status_code=303)

@router.post("/dashboard/foundations/open-next")
def foundations_open_next(request: Request):
    if not coach_is_logged_in(request):
        return RedirectResponse("/coach/login", status_code=303)
    cohort = _get_cohort()
    if cohort:
        open_next_week(cohort["id"])
    return RedirectResponse("/dashboard/foundations", status_code=303)
