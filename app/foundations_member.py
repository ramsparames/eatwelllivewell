from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.foundations_sessions import member_sessions
from app.foundations_progress import progress_overview
from app.foundations_onboarding import get_onboarding, show_onboarding_home, save_onboarding_step, save_onboarding_profile
from app.foundations_test_clock import clock_state
from app.foundations_habits import today_ist, active_week, action_specs, logs, save_log, dashboard
from app.database import (
    add_foundations_community_post,
    add_foundations_private_message,
    get_foundations_action_state,
    get_foundations_community_posts,
    get_foundations_curriculum,
    get_foundations_member_by_client_token,
    get_foundations_private_messages,
    get_foundations_reflection,
    get_foundations_weeks,
    get_foundations_week,
    save_foundations_reflection,
    set_foundations_action_completion,
)

router = APIRouter()

def _member_or_404(access_token: str):
    member = get_foundations_member_by_client_token(access_token)
    if not member:
        raise HTTPException(status_code=404, detail="Foundations member access link not found")
    return member

templates = Jinja2Templates(directory="templates")


@router.get("/foundations/member/{access_token}", response_class=HTMLResponse)
def foundations_member_portal(request: Request, access_token: str):
    member = get_foundations_member_by_client_token(access_token)
    if not member:
        raise HTTPException(status_code=404, detail="Foundations member access link not found")

    weeks = get_foundations_weeks(member["cohort_id"])
    published_weeks = [w for w in weeks if w["published"]]
    first_week = next((w for w in weeks if w["week_number"] == 1), None)
    onboarding = get_onboarding(member["enrollment_id"], member["client_id"])
    clock = clock_state()
    today = clock.today
    current = active_week(weeks, today)
    if current is None:
        current = published_weeks[0] if published_weeks else (weeks[0] if weeks else None)
    requested_week = request.query_params.get("week")
    selected_week = current
    if requested_week:
        try:
            candidate = next((w for w in weeks if int(w["week_number"]) == int(requested_week)), None)
            if candidate:
                selected_week = candidate
        except (TypeError, ValueError):
            pass
    tab = request.query_params.get("tab", "this-week")
    curriculum = {"group": [], "strength": [], "coaching": [], "action": [], "milestone": [], "active_actions": []}
    activity, action_state, reflection = None, {}, None
    if tab != "history" and selected_week:
        curriculum = get_foundations_curriculum(member["cohort_id"], int(selected_week["week_number"]))
        if selected_week["published"]:
            activity = dashboard(member["cohort_id"], selected_week, logs(member["cohort_id"], member["client_id"]), today, member["client_id"])
        action_state = get_foundations_action_state(member["client_id"], member["cohort_id"], int(selected_week["week_number"]))
        reflection = get_foundations_reflection(member["client_id"], member["cohort_id"], int(selected_week["week_number"]))
    progress = []
    if tab == "history":
        member_logs = logs(member["cohort_id"], member["client_id"])
        for w in published_weeks:
            if w["start_date"] <= today:
                progress.append((
                    w,
                    dashboard(member["cohort_id"], w, member_logs, today, member["client_id"]),
                    get_foundations_reflection(member["client_id"], member["cohort_id"], w["week_number"]),
                ))
    history = progress_overview(progress, requested_week, weeks)
    community_posts = get_foundations_community_posts(member["cohort_id"]) if tab == "community" else []
    private_messages = get_foundations_private_messages(member["client_id"], member["cohort_id"]) if tab == "private" else []

    return templates.TemplateResponse(
        "foundations/member_portal.html",
        {
            "request": request,
            "member": member,
            "test_clock": clock,
            "onboarding": onboarding,
            "onboarding_start": member["cohort_start_date"],
            "onboarding_home": show_onboarding_home(today, member["cohort_start_date"], bool(first_week and first_week["published"])),
            "onboarding_sessions": member_sessions(first_week) if first_week else [],
            "weeks": weeks,
            "current_week": current,
            "selected_week": selected_week,
            "curriculum": curriculum,
            "action_state": action_state,
            "activity": activity, "today": today, "history": history,
            "sessions": sorted(member_sessions(selected_week), key=lambda s: (s["date"] or date.max, s["time"] or time.max)) if tab != "history" and selected_week and selected_week["published"] else [],
            "reflection": reflection,
            "community_posts": community_posts,
            "private_messages": private_messages,
            "tab": request.query_params.get("tab", "this-week"),
            "tz_label": "IST",
        },
    )


@router.post("/foundations/member/{access_token}/onboarding")
def foundations_member_onboarding(request: Request, access_token: str, step: str = Form(...),
        completed: bool = Form(True), goal: str = Form(""), routine: str = Form(""), support: str = Form("")):
    member = _member_or_404(access_token)
    try:
        if step == "profile":
            save_onboarding_profile(member["enrollment_id"], member["client_id"], goal, routine, support)
        else:
            save_onboarding_step(member["enrollment_id"], member["client_id"], step, completed)
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc
    return RedirectResponse(f"/foundations/member/{access_token}?tab=onboarding&saved=1", status_code=303)


@router.post("/foundations/member/{access_token}/action")
def foundations_member_action(request: Request, access_token: str, curriculum_id: int = Form(...), week: int = Form(...), completed: bool = Form(False), action_date: str = Form("")):
    member = _member_or_404(access_token)
    selected = get_foundations_week(member["cohort_id"], week)
    clock = clock_state()
    today = clock.today
    if (clock.enabled or action_date) and action_date != today.isoformat():
        raise HTTPException(409, detail="Today's programme date changed. Refresh the member portal and try again.")
    if not selected or not selected["published"] or not selected["start_date"] <= today <= selected["end_date"]:
        raise HTTPException(status_code=403, detail="This week's actions are not open for today's date")
    allowed = action_specs(member["cohort_id"], week, member["client_id"])
    spec = next((item for item in allowed if item["id"] == curriculum_id), None)
    if not spec:
        raise HTTPException(status_code=404, detail="Action not found for this week")
    state=dashboard(member["cohort_id"],selected,logs(member["cohort_id"],member["client_id"]),today,member["client_id"])
    item=next(x for x in state[spec["frequency"]] if x["id"]==curriculum_id)
    if completed and spec["frequency"]!="daily" and item["count"]>=item["target"] and not item["today_done"]:
        raise HTTPException(400,detail="Target already completed")
    save_log(member["cohort_id"], member["client_id"], curriculum_id, today, completed)
    return RedirectResponse(f"/foundations/member/{access_token}?tab=this-week", status_code=303)


@router.post("/foundations/member/{access_token}/community")
def foundations_member_community(request: Request, access_token: str, body: str = Form(...), week: int = Form(1)):
    member = _member_or_404(access_token)
    if body.strip():
        add_foundations_community_post(member["client_id"], member["cohort_id"], week, body)
    return RedirectResponse(f"/foundations/member/{access_token}?tab=community", status_code=303)


@router.post("/foundations/member/{access_token}/private")
def foundations_member_private(request: Request, access_token: str, body: str = Form(...)):
    member = _member_or_404(access_token)
    if body.strip():
        add_foundations_private_message(member["client_id"], member["cohort_id"], "member", body)
    return RedirectResponse(f"/foundations/member/{access_token}?tab=private", status_code=303)


@router.post("/foundations/member/{access_token}/reflection")
def foundations_member_reflection(request: Request, access_token: str, week: int = Form(...), reflection: str = Form(...), return_tab: str = Form("week")):
    member = _member_or_404(access_token)
    selected = get_foundations_week(member["cohort_id"], week)
    today = today_ist()
    if not selected or not selected["published"] or today < selected["start_date"]:
        raise HTTPException(status_code=403, detail="Reflection is not available for this week")
    reflection = reflection.strip()
    if not reflection or len(reflection) > 10000:
        raise HTTPException(status_code=400, detail="Please enter a reflection of 1–10000 characters")
    save_foundations_reflection(member["client_id"], member["cohort_id"], week, reflection)
    tab = "this-week" if return_tab == "this-week" and selected["start_date"] <= today <= selected["end_date"] else "week"
    return RedirectResponse(f"/foundations/member/{access_token}?tab={tab}&week={week}&reflected=1#weekly-reflection", status_code=303)
