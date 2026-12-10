from datetime import date, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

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
    today = datetime.now(ZoneInfo('Asia/Kolkata')).date()
    current = next((w for w in published_weeks if w["start_date"] <= today <= w["end_date"]), None)
    if current is None:
        current = next((w for w in published_weeks if w["start_date"] >= today), None)
    if current is None:
        current = published_weeks[-1] if published_weeks else (weeks[0] if weeks else None)
    requested_week = request.query_params.get("week")
    selected_week = current
    if requested_week:
        try:
            candidate = next((w for w in weeks if int(w["week_number"]) == int(requested_week)), None)
            if candidate:
                selected_week = candidate
        except (TypeError, ValueError):
            pass
    curriculum = get_foundations_curriculum(member["cohort_id"], int(selected_week["week_number"])) if selected_week else {"group": [], "strength": [], "coaching": [], "action": [], "milestone": [], "active_actions": []}
    action_state = get_foundations_action_state(member["client_id"], member["cohort_id"], int(selected_week["week_number"])) if selected_week else {}
    reflection = get_foundations_reflection(member["client_id"], member["cohort_id"], int(selected_week["week_number"])) if selected_week else None
    tab = request.query_params.get("tab", "this-week")
    community_posts = get_foundations_community_posts(member["cohort_id"]) if tab == "community" else []
    private_messages = get_foundations_private_messages(member["client_id"], member["cohort_id"]) if tab == "private" else []

    return templates.TemplateResponse(
        "foundations/member_portal.html",
        {
            "request": request,
            "member": member,
            "weeks": weeks,
            "current_week": current,
            "selected_week": selected_week,
            "curriculum": curriculum,
            "action_state": action_state,
            "reflection": reflection,
            "community_posts": community_posts,
            "private_messages": private_messages,
            "tab": request.query_params.get("tab", "this-week"),
            "tz_label": "IST",
        },
    )


@router.post("/foundations/member/{access_token}/action")
def foundations_member_action(request: Request, access_token: str, curriculum_id: int = Form(...), week: int = Form(...), completed: bool = Form(False)):
    member = _member_or_404(access_token)
    selected = get_foundations_week(member["cohort_id"], week)
    if not selected or not selected["published"] or not selected["actions_enabled"]:
        raise HTTPException(status_code=403, detail="Actions are not available for this week")
    allowed = get_foundations_curriculum(member["cohort_id"], week)["active_actions"]
    if not any(item["id"] == curriculum_id for item in allowed):
        raise HTTPException(status_code=404, detail="Action not found for this week")
    set_foundations_action_completion(member["client_id"], member["cohort_id"], week, curriculum_id, completed)
    return RedirectResponse(f"/foundations/member/{access_token}?tab=week&week={week}", status_code=303)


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
def foundations_member_reflection(request: Request, access_token: str, week: int = Form(...), reflection: str = Form(...)):
    member = _member_or_404(access_token)
    selected = get_foundations_week(member["cohort_id"], week)
    if not selected or not selected["published"] or not selected["reflection_enabled"]:
        raise HTTPException(status_code=403, detail="Reflection is not available for this week")
    save_foundations_reflection(member["client_id"], member["cohort_id"], week, reflection)
    return RedirectResponse(f"/foundations/member/{access_token}?tab=week&week={week}", status_code=303)
