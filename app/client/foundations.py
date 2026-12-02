from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.services.client_portal_service import (
    get_actions_for_date,
    get_client_by_token,
    get_week_completion,
)
from app.services.coaching_workflow_service import (
    get_coach_weekly_feedback,
    get_weekly_reflection,
)
from app.services.foundations_program_service import (
    ensure_foundations_program_tables,
    get_foundations_program_view,
)
from app.services.workout_service import get_client_workouts

router = APIRouter()
BASE_DIR = Path(__file__).resolve().parents[2]
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

ensure_foundations_program_tables()


@router.get("/client/{access_token}/foundations", response_class=HTMLResponse)
def foundations_member_home(request: Request, access_token: str):
    client = get_client_by_token(access_token)
    if not client:
        raise HTTPException(status_code=404, detail="Client access link not found")

    if str(client.get("program") or "").strip().lower() != "foundations":
        raise HTTPException(status_code=404, detail="Foundations programme not available")

    try:
        client_tz = ZoneInfo(client.get("timezone") or "Asia/Kolkata")
    except Exception:
        client_tz = ZoneInfo("Asia/Kolkata")

    today = datetime.now(client_tz).date()
    week_completion = get_week_completion(client["id"], on_date=today)
    programme = get_foundations_program_view(client.get("start_date"), today)

    actions = get_actions_for_date(client["id"], today)
    workouts = get_client_workouts(client["id"])
    reflection = get_weekly_reflection(
        client["id"], week_completion["week_start"]
    )
    feedback = get_coach_weekly_feedback(
        client["id"], week_completion["week_start"]
    )

    return templates.TemplateResponse(
        "client/foundations_home.html",
        {
            "request": request,
            "client": client,
            "access_token": access_token,
            "active_tab": "foundations",
            "portal_week_number": programme["current_week"],
            "today": today,
            "week_completion": week_completion,
            "programme": programme,
            "actions": actions,
            "workouts": workouts,
            "active_workouts": workouts,
            "weekly_reflection": reflection,
            "coach_weekly_feedback": feedback,
        },
    )
