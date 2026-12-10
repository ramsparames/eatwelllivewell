from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.database import get_foundations_curriculum, get_foundations_member_by_client_token, get_foundations_weeks, get_foundations_week

router = APIRouter()
templates = Jinja2Templates(directory="templates")


@router.get("/foundations/member/{access_token}", response_class=HTMLResponse)
def foundations_member_portal(request: Request, access_token: str):
    member = get_foundations_member_by_client_token(access_token)
    if not member:
        raise HTTPException(status_code=404, detail="Foundations member access link not found")

    weeks = get_foundations_weeks(member["cohort_id"])
    published_weeks = [w for w in weeks if w["published"]]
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

    return templates.TemplateResponse(
        "foundations/member_portal.html",
        {
            "request": request,
            "member": member,
            "weeks": weeks,
            "current_week": current,
            "selected_week": selected_week,
            "curriculum": curriculum,
            "tab": request.query_params.get("tab", "this-week"),
            "tz_label": "IST",
        },
    )
