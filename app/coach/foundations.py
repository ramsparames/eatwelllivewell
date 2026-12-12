from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.auth import coach_is_logged_in
from app.foundations_habits import today_ist, active_week, action_specs, logs, summarize, open_next_week, add_curriculum_action, retire_curriculum_action, programme_content, save_programme_content, edit_planned_action, save_setting, member_note, save_note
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
    get_foundations_private_messages, add_foundations_private_message,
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
    members = [m for m in members if m["enrollment_status"] == "enrolled"]
    for member in members:
        cid=member["client_id"]
        member["activity"] = summarize(action_specs(cohort["id"],selected["week_number"],cid),selected,[x for x in records if x["client_id"]==cid],today) if selected and cid else None
        member["messages"] = get_foundations_private_messages(cid,cohort["id"]) if cid else []
        member["needs_reply"] = bool(member["messages"] and member["messages"][-1]["sender_type"]=="member")
        day=next((x for x in member["activity"]["days"] if x["date"]==today),None) if member["activity"] else None
        member["updated_today"]=bool(day and day["updates"])
        past=[x for x in member["activity"]["days"] if x["date"]<today and x["due"]] if member["activity"] else []
        member["needs_check"]=len(past)>=3 and not any(x["updates"] for x in past[-3:])
    focused = next((m for m in members if m["client_id"] == member_id), None) if member_id else None
    reflections = get_foundations_reflections_for_week(cohort["id"],selected["week_number"]) if selected else []
    for member in members:
        member["reflection"] = next((x for x in reflections if member["client_id"] and x["client_id"] == member["client_id"]),None)
    if focused:
        focused["note"]=member_note(cohort["id"],focused["client_id"])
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


@router.get("/dashboard/foundations/curriculum", response_class=HTMLResponse)
@router.get("/dashboard/foundations/planning", response_class=HTMLResponse)
@router.get("/dashboard/foundations/workspace", response_class=HTMLResponse)
def foundations_workspace(request: Request, tab: str = "manage", week: int | None = None, section: str = "Teaching"):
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
    curriculum, resource = programme_content(cohort["id"],week)
    planning = request.url.path.endswith("/planning") or section in {"Actions","Sessions"}

    return templates.TemplateResponse(
        "coach/foundations_workspace.html",
        {
            "request": request,
            "active_nav": "foundations",
            "cohort": cohort,
            "weeks": weeks,
            "selected_week": selected,
            "tab": "manage",
            "planning": planning,
            "resource": resource,
            "section": section if section in ({"Actions","Sessions"} if planning else {"Teaching","Resources"}) else ("Actions" if planning else "Teaching"),
            "specs": action_specs(cohort["id"],week),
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
            existing["member_content"],
        )
    return RedirectResponse(
        f"/dashboard/foundations/planning?week={week}&section=Sessions",
        status_code=303,
    )


@router.post("/dashboard/foundations/workspace/reflection-comment")
def foundations_reflection_comment(request: Request, reflection_id: int = Form(...), week: int = Form(...), coach_comment: str = Form(...)):
    if not coach_is_logged_in(request):
        return RedirectResponse("/coach/login", status_code=303)
    cohort = _get_cohort()
    reflection = next((x for x in get_foundations_reflections_for_week(cohort["id"],week) if x["id"] == reflection_id),None) if cohort else None
    if not reflection:
        raise HTTPException(404)
    set_foundations_reflection_comment(reflection_id, coach_comment)
    return RedirectResponse(f"/dashboard/foundations?week={week}&member_id={reflection['client_id']}", status_code=303)

@router.post("/dashboard/foundations/open-next")
def foundations_open_next(request: Request, week: int = Form(...)):
    if not coach_is_logged_in(request):
        return RedirectResponse("/coach/login", status_code=303)
    cohort = _get_cohort()
    if cohort:
        open_next_week(cohort["id"], week)
    return RedirectResponse(f"/dashboard/foundations/planning?week={week}", status_code=303)

@router.post("/dashboard/foundations/curriculum/action/add")
def curriculum_add_action(request: Request, week: int=Form(...), body: str=Form(...), frequency: str=Form(...), target: int=Form(1)):
    if not coach_is_logged_in(request):
        raise HTTPException(403)
    cohort=_get_cohort()
    selected=get_foundations_week(cohort["id"],week) if cohort else None
    if not selected or not body.strip() or len(body)>2000 or frequency not in {"daily","weekly","once"} or not 1<=target<=7:
        raise HTTPException(400)
    if selected["published"]:
        raise HTTPException(409,detail="Add actions in an upcoming unopened week to preserve existing tracking")
    add_curriculum_action(cohort["id"],week,body.strip(),frequency,target if frequency=="weekly" else 1)
    return RedirectResponse(f"/dashboard/foundations/planning?week={week}&section=Actions",303)

@router.post("/dashboard/foundations/curriculum/action/remove")
def curriculum_remove_action(request: Request,week: int=Form(...),action_id: int=Form(...)):
    if not coach_is_logged_in(request):
        raise HTTPException(403)
    cohort=_get_cohort()
    selected=get_foundations_week(cohort["id"],week) if cohort else None
    if not selected or selected["published"]:
        raise HTTPException(409,detail="Remove actions from an upcoming unopened week to preserve existing tracking")
    if not any(x["id"]==action_id for x in action_specs(cohort["id"],week)):
        raise HTTPException(404)
    retire_curriculum_action(cohort["id"],week,action_id)
    return RedirectResponse(f"/dashboard/foundations/planning?week={week}&section=Actions",303)

@router.post("/dashboard/foundations/curriculum/save")
async def foundations_save_curriculum(request: Request):
    if not coach_is_logged_in(request):
        raise HTTPException(403)
    form=await request.form()
    try:
        week=int(form.get("week",0))
    except (ValueError,TypeError):
        raise HTTPException(400)
    cohort=_get_cohort()
    if not cohort or not get_foundations_week(cohort["id"],week):
        raise HTTPException(404)
    curriculum,_=programme_content(cohort["id"],week)
    teaching=[]
    for key in ("group","coaching","strength","milestone"):
        for item in curriculum[key]:
            teaching.append(dict(section=key,title=item["title"],body=str(form.get("teaching_"+str(item["id"]),item["body"]))))
    save_programme_content(cohort["id"],week,str(form.get("member_content","")),teaching)
    return RedirectResponse(f"/dashboard/foundations/curriculum?week={week}&section=Resources",303)

@router.post("/dashboard/foundations/planning/action/edit")
def planning_edit_action(request: Request, week: int=Form(...), action_id: int=Form(...), body: str=Form(...), frequency: str=Form(...), target: int=Form(1)):
    if not coach_is_logged_in(request):
        raise HTTPException(403)
    cohort=_get_cohort()
    selected=get_foundations_week(cohort["id"],week) if cohort else None
    if not selected or selected["published"]:
        raise HTTPException(409,detail="Edit actions in an unopened week")
    if not body.strip() or len(body)>2000 or frequency not in {"daily","weekly","once"} or not 1<=target<=7:
        raise HTTPException(400)
    if not any(x["id"]==action_id for x in action_specs(cohort["id"],week)):
        raise HTTPException(404)
    if not edit_planned_action(cohort["id"],week,action_id,body.strip(),frequency,target if frequency=="weekly" else 1):
        raise HTTPException(404)
    return RedirectResponse(f"/dashboard/foundations/planning?week={week}&section=Actions",303)

def checked_member(request,client_id):
    if not coach_is_logged_in(request):
        raise HTTPException(403)
    cohort=_get_cohort()
    if not cohort or not any(m["client_id"]==client_id and m["enrollment_status"]=="enrolled" for m in get_foundations_cohort_members(cohort["id"])):
        raise HTTPException(404)
    return cohort

@router.post("/dashboard/foundations/member/{client_id}/setting")
def foundations_setting(request: Request,client_id: int,week: int=Form(...),action_id: int=Form(...),instruction: str=Form(""),target: int=Form(1)):
    cohort=checked_member(request,client_id)
    selected=get_foundations_week(cohort["id"],week)
    spec=next((s for s in action_specs(cohort["id"],week) if s["id"]==action_id),None)
    if not selected or selected["end_date"]<today_ist() or not spec or not 1<=target<=7:
        raise HTTPException(400)
    save_setting(cohort["id"],client_id,action_id,week,instruction.strip(),target if spec["frequency"]=="weekly" else None)
    return RedirectResponse(f"/dashboard/foundations?week={week}&member_id={client_id}",303)

@router.post("/dashboard/foundations/member/{client_id}/note")
def foundations_note(request: Request,client_id: int,week: int=Form(1),note: str=Form("")):
    cohort=checked_member(request,client_id)
    save_note(cohort["id"],client_id,note)
    return RedirectResponse(f"/dashboard/foundations?week={week}&member_id={client_id}",303)

@router.post("/dashboard/foundations/member/{client_id}/reply")
def foundations_reply(request: Request,client_id: int,week: int=Form(1),body: str=Form(...)):
    cohort=checked_member(request,client_id)
    if body.strip():
        add_foundations_private_message(client_id,cohort["id"],"coach",body)
    return RedirectResponse(f"/dashboard/foundations?week={week}&member_id={client_id}",303)
