from datetime import timedelta
import hmac
import secrets

from fastapi import APIRouter, Request, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.auth import coach_is_logged_in
from app.foundations_cohorts import (list_cohorts, create_cohort, choose_cohort, cohort_status, end_date,
    graduation_available, graduation_summary, graduation_habits, graduation_review_status,
    validate_new_cohort, cohort_graduations, save_graduation_message, reopen_graduation_reflection,
    GRADUATION_QUESTIONS)
from app.foundations_test_clock import clock_state, real_today, date_range, save_test_date, test_mode_enabled, validate_test_date
from app.foundations_communications import whatsapp_messages, first_name
from app.services.client_nudge_service import whatsapp_prefilled_url
from app.foundations_onboarding import get_cohort_onboarding, onboarding_state
from app.foundations_sessions import (SESSION_SLOTS, validate_sessions, save_sessions,
    has_session_schedule, session_copy_options, copied_sessions, session_copy_revision,
    validate_copied_sessions)
from app.foundations_habits import today_ist, active_week, action_specs, logs, summarize, open_next_week, add_curriculum_action, retire_curriculum_action, programme_content, save_programme_content, edit_planned_action, save_setting, member_note, save_note
from app.client.client_portal_service import ensure_portal_access
from app.database import (
    get_foundations_cohort_members,
    get_foundations_weeks,
    get_foundations_week,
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


def _member_progress(activity, records, today):
    # Use only elapsed programme days: future days must not depress progress.
    days = [day for day in (activity or {}).get("days", []) if day["date"] <= today]
    commitments = (activity or {}).get("weekly", []) + (activity or {}).get("once", [])
    logged = [record["action_date"] for record in records if record["action_date"] <= today]
    return {
        "daily_done": sum(day["done"] for day in days),
        "daily_due": sum(day["due"] for day in days),
        "commitments_done": sum(item["count"] >= item["target"] for item in commitments),
        "commitments_total": len(commitments),
        "last_logged": max(logged) if logged else None,
    }


@router.get("/dashboard/foundations", response_class=HTMLResponse)
def foundations_cohort(request: Request, week: int | None = None, member_id: int | None = None,
                       view: str = "", attention: bool = False):
    if not coach_is_logged_in(request):
        return RedirectResponse("/coach/login", status_code=303)

    if templates is None:
        raise RuntimeError("Templates are not configured")

    cohorts = list_cohorts()
    cohort = _get_cohort(request, cohorts)

    members = (
        get_foundations_cohort_members(cohort["id"])
        if cohort
        else []
    )
    withdrawn = [m for m in members if m["enrollment_status"] == "withdrawn"]
    members = [m for m in members if m["enrollment_status"] == "enrolled"]
    onboarding_rows = get_cohort_onboarding(cohort["id"]) if cohort else {}
    for member in members:
        member["onboarding"] = onboarding_rows.get(member["enrollment_id"], onboarding_state(None))
        member["portal_url"] = None
        if member.get("client_id"):
            portal = ensure_portal_access(member["client_id"])
            if portal and portal.get("enabled"):
                member["portal_url"] = f"/foundations/member/{portal['access_token']}?cohort_id={cohort['id']}"

    weeks = get_foundations_weeks(cohort["id"]) if cohort else []
    clock = clock_state()
    today = clock.today
    current = active_week(weeks, today)
    completed = bool(cohort and today > end_date(cohort["start_date"]))
    final_week = next((w for w in weeks if w["week_number"] == 16), None)
    can_graduate = bool(cohort and graduation_available(cohort["start_date"], today, bool(final_week and final_week["published"])))
    reviews = cohort_graduations(cohort["id"]) if can_graduate else {}
    selected = next((w for w in weeks if w["week_number"] == week and w["published"]), None) if week else current
    records = logs(cohort["id"]) if cohort else []
    for member in members:
        cid = member["client_id"]
        member_records = [x for x in records if cid and x["client_id"] == cid]
        member["activity"] = summarize(action_specs(cohort["id"], selected["week_number"], cid), selected, member_records, today) if selected and cid else None
        member["progress_summary"] = _member_progress(member["activity"], member_records, today)
        member["messages"] = get_foundations_private_messages(cid, cohort["id"]) if cid else []
        member["needs_reply"] = not completed and bool(member["messages"] and member["messages"][-1]["sender_type"] == "member")
        member["updated_today"] = not completed and any(x["action_date"] == today for x in member_records)
        past = [x for x in member["activity"]["days"] if x["date"] < today and x["due"]] if member["activity"] else []
        in_current_week = bool(selected and selected["start_date"] <= today <= selected["end_date"])
        member["needs_check"] = in_current_week and len(past) >= 3 and not any(x["updates"] for x in past[-3:])
    focused = next((m for m in members if m["client_id"] == member_id), None) if member_id else None
    reflections = get_foundations_reflections_for_week(cohort["id"],selected["week_number"]) if selected else []
    for member in members:
        member["reflection"] = next((x for x in reflections if member["client_id"] and x["client_id"] == member["client_id"]),None)
        member["needs_reflection"] = not completed and bool(member["reflection"] and not member["reflection"]["coach_comment"])
        member["graduation"] = reviews.get(member["enrollment_id"], {})
        member["graduation_review_status"] = graduation_review_status(member["graduation"])
        member["needs_attention"] = member["graduation_review_status"] in {"Review pending", "Review update needed"} if completed else member["needs_reply"] or member["needs_check"] or member["needs_reflection"]
    member_view = view if view in ({"progress", "reflection", "messages", "onboarding", "notes"} | ({"graduation"} if can_graduate else set())) else ("graduation" if completed else "progress" if selected else "onboarding")
    week_dates = [selected["start_date"] + timedelta(days=i) for i in range((selected["end_date"] - selected["start_date"]).days + 1)] if selected else []
    if focused:
        focused["whatsapp_url"] = None
        if focused.get("phone"):
            # Manual click-to-chat uses an explicit international number. Never
            # guess the country code for an applicant; allow copying instead.
            reminder = (f"Hi {first_name(focused['name'])}, just checking in. "
                        "Were you able to access your NourisHer portal? Do let me know if you need any help completing your onboarding. — Sushma"
                        if not focused["onboarding"]["steps"].get("profile") or focused["onboarding"]["count"] < focused["onboarding"]["total"]
                        else f"Hi {first_name(focused['name'])}, just checking in. How are things going this week? — Sushma")
            focused["whatsapp_message"] = reminder
            phone = focused["phone"].strip()
            if phone.startswith("00"):
                phone = "+" + phone[2:]
            digits = "".join(ch for ch in phone if ch.isascii() and ch.isdigit())
            if phone.startswith("+") and 8 <= len(digits) <= 15 and not digits.startswith("0"):
                focused["whatsapp_url"] = whatsapp_prefilled_url(phone=digits, message=reminder)
        focused["note"]=member_note(cohort["id"],focused["client_id"])
        if member_view == "graduation":
            cid=focused["client_id"]
            focus_records=[x for x in records if x["client_id"]==cid]
            progress=[(w,summarize(action_specs(cohort["id"],w["week_number"],cid),w,focus_records,today),
                       next((r for r in get_foundations_reflections_for_week(cohort["id"],w["week_number"]) if r["client_id"]==cid),None))
                      for w in weeks if w["published"] and w["start_date"]<=today]
            focused["graduation_stats"]=graduation_summary(progress)
            focused["graduation_habits"]=graduation_habits(progress)
    return templates.TemplateResponse(
        "coach/foundations_cohort.html",
        {
            "request": request,
            "active_nav": "foundations",
            "cohort": cohort, "cohorts": _cohort_choices(cohorts,today),
            "cohort_csrf": _cohort_csrf(request), "completed": completed,
            "cohort_creation_min": clock.actual,
            "cohort_status": cohort_status(cohort["start_date"],today) if cohort else "",
            "programme_end": end_date(cohort["start_date"]) if cohort else None,
            "can_graduate": can_graduate, "graduation_questions": GRADUATION_QUESTIONS,
            "test_clock": clock,
            "test_controls": _clock_controls(request, cohort, clock),
            "members": members, "withdrawn_members": withdrawn,
            "group_messages": whatsapp_messages(cohort, current if current and current["start_date"] <= today <= current["end_date"] else None) if not focused and not completed else [],
            "weeks": weeks, "today": today, "selected": selected, "current": current, "focused": focused,
            "member_view": member_view, "week_dates": week_dates, "attention_only": attention,
            "next_week": next((w for w in weeks if w["week_number"] == max([x["week_number"] for x in weeks if x["published"]] or [0])+1), None),
        },
    )


def _get_cohort(request, cohorts=None):
    cohorts = list_cohorts() if cohorts is None else cohorts
    requested = request.query_params.get("cohort_id") if request and hasattr(request,"query_params") else None
    cohort=choose_cohort(cohorts,requested)
    if requested and not cohort:
        raise HTTPException(404,detail="Cohort not found")
    return cohort


def _cohort_choices(cohorts,today):
    return [dict(c, lifecycle=cohort_status(c["start_date"],today), end_date=end_date(c["start_date"])) for c in cohorts]


def _cohort_csrf(request):
    if not request.session.get("foundations_cohort_csrf"):
        request.session["foundations_cohort_csrf"]=secrets.token_urlsafe(32)
    return request.session["foundations_cohort_csrf"]


def _check_cohort_csrf(request, csrf):
    expected=request.session.get("foundations_cohort_csrf","")
    if not expected or not hmac.compare_digest(expected,csrf):
        raise HTTPException(403,detail="Refresh the coach workspace and try again.")


def _active_cohort_or_409(request):
    cohort=_get_cohort(request)
    if not cohort:
        raise HTTPException(404,detail="Cohort not found")
    if today_ist()>end_date(cohort["start_date"]):
        raise HTTPException(409,detail="This cohort has ended. Its records are archived.")
    return cohort


def _coach_redirect(cohort, path="", query=""):
    return RedirectResponse(f"/dashboard/foundations{path}?cohort_id={cohort['id']}{query}",status_code=303)


@router.post("/dashboard/foundations/cohorts/create")
def foundations_create_cohort(request: Request, name: str=Form(...), start_date: str=Form(...),
                              capacity: int=Form(10), source_id: int=Form(...), csrf: str=Form(...)):
    if not coach_is_logged_in(request):
        raise HTTPException(403)
    _check_cohort_csrf(request,csrf)
    try:
        name,start,capacity=validate_new_cohort(name,start_date,capacity,real_today())
        cid=create_cohort(name,start,capacity,source_id)
    except ValueError as exc:
        raise HTTPException(400,detail=str(exc)) from exc
    return _coach_redirect({"id":cid})


def _clock_controls(request, cohort, clock):
    if not clock.enabled or not cohort:
        return None
    csrf = request.session.get("foundations_clock_csrf")
    if not csrf:
        csrf = secrets.token_urlsafe(32)
        request.session["foundations_clock_csrf"] = csrf
    start = cohort["start_date"]
    earliest, latest = date_range(start)
    return dict(
        csrf=csrf, earliest=earliest, latest=latest,
        day_one=start, end_week_one=start + timedelta(days=6),
        week_two=start + timedelta(days=7),
        final_day=start + timedelta(days=111),
        after_programme=start + timedelta(days=112),
        date_value=clock.simulated or start,
    )


@router.post("/dashboard/foundations/test-clock")
def foundations_set_test_clock(
    request: Request, csrf: str = Form(...), simulated_date: str = Form(""),
    command: str = Form("set"),
):
    if not test_mode_enabled():
        raise HTTPException(404)
    if not coach_is_logged_in(request):
        raise HTTPException(403)
    expected = request.session.get("foundations_clock_csrf", "")
    if not expected or not hmac.compare_digest(expected.encode(), csrf.encode()):
        raise HTTPException(403, detail="Refresh the coach workspace and try again.")
    cohort = _get_cohort(request)
    if not cohort:
        raise HTTPException(404, detail="Cohort not found")
    if command == "real":
        selected = None
    elif command == "set":
        try:
            selected = validate_test_date(simulated_date, cohort["start_date"])
        except ValueError as exc:
            raise HTTPException(400, detail=str(exc)) from exc
    else:
        raise HTTPException(400, detail="Invalid test clock command")
    save_test_date(selected)
    return _coach_redirect(cohort)


@router.get("/dashboard/foundations/curriculum", response_class=HTMLResponse)
@router.get("/dashboard/foundations/planning", response_class=HTMLResponse)
@router.get("/dashboard/foundations/workspace", response_class=HTMLResponse)
def foundations_workspace(request: Request, tab: str = "manage", week: int | None = None, section: str = "Teaching", copy_from: int | None = None):
    if not coach_is_logged_in(request):
        return RedirectResponse("/coach/login", status_code=303)
    if templates is None:
        raise RuntimeError("Templates are not configured")

    cohort = _get_cohort(request)
    if not cohort:
        return RedirectResponse("/dashboard/foundations", status_code=303)

    weeks = get_foundations_weeks(cohort["id"])
    clock = clock_state()
    completed = clock.today > end_date(cohort["start_date"])
    if week is None:
        today = clock.today
        current = next((w for w in weeks if w["start_date"] <= today <= w["end_date"]), None)
        week = current["week_number"] if current else (weeks[-1]["week_number"] if weeks and today > weeks[-1]["end_date"] else 1)
    week = max(1, min(16, week))
    selected = get_foundations_week(cohort["id"], week)
    curriculum, resource = programme_content(cohort["id"],week)
    planning = request.url.path.endswith("/planning") or section in {"Actions","Sessions"}
    options = session_copy_options(weeks, selected) if planning and selected and not completed else []
    copy_source, session_values, copy_revision = None, selected, ""
    if copy_from is not None:
        copy_source = next((w for w in options if w["week_number"] == copy_from), None)
        if not copy_source:
            raise HTTPException(400, detail="Choose a scheduled earlier week in this cohort.")
        session_values = copied_sessions(copy_source, selected)
        copy_revision = session_copy_revision(copy_source, selected)

    return templates.TemplateResponse(
        "coach/foundations_workspace.html",
        {
            "request": request,
            "active_nav": "foundations",
            "cohort": cohort, "cohorts": _cohort_choices(list_cohorts(),clock.today),
            "completed": completed, "cohort_status": cohort_status(cohort["start_date"],clock.today),
            "programme_end": end_date(cohort["start_date"]),
            "test_clock": clock,
            "test_controls": _clock_controls(request, cohort, clock),
            "weeks": weeks,
            "selected_week": selected,
            "tab": "manage",
            "planning": planning,
            "resource": resource,
            "session_slots": SESSION_SLOTS, "cohort_csrf": _cohort_csrf(request),
            "session_copy_options": options, "session_values": session_values,
            "session_copy_source": copy_source, "session_copy_revision": copy_revision,
            "session_target_has_schedule": has_session_schedule(selected) if selected else False,
            "section": section if section in ({"Actions","Sessions"} if planning else {"Teaching","Resources"}) else ("Actions" if planning else "Teaching"),
            "specs": action_specs(cohort["id"],week),
            "curriculum": curriculum,
            "next_week": next((w for w in weeks if w["week_number"] == max([x["week_number"] for x in weeks if x["published"]] or [0])+1), None),
        },
    )


@router.post("/dashboard/foundations/workspace/manage")
async def foundations_manage_week(request: Request, week: int = Form(...)):
    if not coach_is_logged_in(request):
        return RedirectResponse("/coach/login", status_code=303)
    cohort = _active_cohort_or_409(request)
    existing = get_foundations_week(cohort["id"], week) if cohort else None
    if not existing:
        raise HTTPException(404, detail="Programme week not found")
    form = await request.form()
    _check_cohort_csrf(request, str(form.get("csrf", "")))
    copying = form.get("copy_from") is not None
    try:
        if copying:
            source_week = int(form["copy_from"])
            if not 1 <= source_week < week:
                raise ValueError("Choose a scheduled earlier week in this cohort.")
            source = get_foundations_week(cohort["id"], source_week)
            if not source:
                raise ValueError("Source week not found in this cohort.")
            if form.get("copy_revision") != session_copy_revision(source, existing):
                raise HTTPException(409, detail="The schedule changed since you opened the copy. Refresh and try again.")
            if has_session_schedule(existing) and form.get("replace_confirmed") != "yes":
                raise ValueError("Confirm replacement of the existing schedule before saving.")
            sessions = validate_copied_sessions(form, source, existing)
        else:
            sessions = validate_sessions(form, existing["start_date"], existing["end_date"])
    except (ValueError, TypeError) as error:
        raise HTTPException(400, detail=str(error)) from error
    if not save_sessions(cohort["id"], week, sessions, expected=existing if copying else None):
        raise HTTPException(409 if copying else 404, detail="The schedule changed. Refresh and try again." if copying else "Programme week not found")
    return _coach_redirect(cohort,"/planning",f"&week={week}&section=Sessions&saved=1")


@router.post("/dashboard/foundations/workspace/reflection-comment")
def foundations_reflection_comment(request: Request, reflection_id: int = Form(...), week: int = Form(...), coach_comment: str = Form(...)):
    if not coach_is_logged_in(request):
        return RedirectResponse("/coach/login", status_code=303)
    cohort = _active_cohort_or_409(request)
    reflection = next((x for x in get_foundations_reflections_for_week(cohort["id"],week) if x["id"] == reflection_id),None) if cohort else None
    if not reflection:
        raise HTTPException(404)
    set_foundations_reflection_comment(reflection_id, coach_comment)
    return _coach_redirect(cohort,'',f"&week={week}&member_id={reflection['client_id']}&view=reflection")

@router.post("/dashboard/foundations/open-next")
def foundations_open_next(request: Request, week: int = Form(...)):
    if not coach_is_logged_in(request):
        return RedirectResponse("/coach/login", status_code=303)
    cohort = _active_cohort_or_409(request)
    if cohort:
        open_next_week(cohort["id"], week)
    return _coach_redirect(cohort,'/planning',f"&week={week}")

@router.post("/dashboard/foundations/curriculum/action/add")
def curriculum_add_action(request: Request, week: int=Form(...), body: str=Form(...), frequency: str=Form(...), target: int=Form(1)):
    if not coach_is_logged_in(request):
        raise HTTPException(403)
    cohort=_active_cohort_or_409(request)
    selected=get_foundations_week(cohort["id"],week) if cohort else None
    if not selected or not body.strip() or len(body)>2000 or frequency not in {"daily","weekly","once"} or not 1<=target<=7:
        raise HTTPException(400)
    if selected["published"]:
        raise HTTPException(409,detail="Add actions in an upcoming unopened week to preserve existing tracking")
    add_curriculum_action(cohort["id"],week,body.strip(),frequency,target if frequency=="weekly" else 1)
    return _coach_redirect(cohort,'/planning',f"&week={week}&section=Actions")

@router.post("/dashboard/foundations/curriculum/action/remove")
def curriculum_remove_action(request: Request,week: int=Form(...),action_id: int=Form(...)):
    if not coach_is_logged_in(request):
        raise HTTPException(403)
    cohort=_active_cohort_or_409(request)
    selected=get_foundations_week(cohort["id"],week) if cohort else None
    if not selected or selected["published"]:
        raise HTTPException(409,detail="Remove actions from an upcoming unopened week to preserve existing tracking")
    if not any(x["id"]==action_id for x in action_specs(cohort["id"],week)):
        raise HTTPException(404)
    retire_curriculum_action(cohort["id"],week,action_id)
    return _coach_redirect(cohort,'/planning',f"&week={week}&section=Actions")

@router.post("/dashboard/foundations/curriculum/save")
async def foundations_save_curriculum(request: Request):
    if not coach_is_logged_in(request):
        raise HTTPException(403)
    form=await request.form()
    try:
        week=int(form.get("week",0))
    except (ValueError,TypeError):
        raise HTTPException(400)
    cohort=_active_cohort_or_409(request)
    if not cohort or not get_foundations_week(cohort["id"],week):
        raise HTTPException(404)
    curriculum,_=programme_content(cohort["id"],week)
    teaching=[]
    for key in ("group","coaching","strength","milestone"):
        for item in curriculum[key]:
            teaching.append(dict(section=key,title=item["title"],body=str(form.get("teaching_"+str(item["id"]),item["body"]))))
    save_programme_content(cohort["id"],week,str(form.get("member_content","")),teaching)
    return _coach_redirect(cohort,'/curriculum',f"&week={week}&section=Resources")

@router.post("/dashboard/foundations/planning/action/edit")
def planning_edit_action(request: Request, week: int=Form(...), action_id: int=Form(...), body: str=Form(...), frequency: str=Form(...), target: int=Form(1)):
    if not coach_is_logged_in(request):
        raise HTTPException(403)
    cohort=_active_cohort_or_409(request)
    selected=get_foundations_week(cohort["id"],week) if cohort else None
    if not selected or selected["published"]:
        raise HTTPException(409,detail="Edit actions in an unopened week")
    if not body.strip() or len(body)>2000 or frequency not in {"daily","weekly","once"} or not 1<=target<=7:
        raise HTTPException(400)
    if not any(x["id"]==action_id for x in action_specs(cohort["id"],week)):
        raise HTTPException(404)
    if not edit_planned_action(cohort["id"],week,action_id,body.strip(),frequency,target if frequency=="weekly" else 1):
        raise HTTPException(404)
    return _coach_redirect(cohort,'/planning',f"&week={week}&section=Actions")

def checked_member(request,client_id):
    if not coach_is_logged_in(request):
        raise HTTPException(403)
    cohort=_get_cohort(request)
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
    return _coach_redirect(cohort,'',f"&week={week}&member_id={client_id}")

@router.post("/dashboard/foundations/member/{client_id}/note")
def foundations_note(request: Request,client_id: int,week: int=Form(1),note: str=Form("")):
    cohort=checked_member(request,client_id)
    save_note(cohort["id"],client_id,note)
    return _coach_redirect(cohort,'',f"&week={week}&member_id={client_id}&view=notes")

@router.post("/dashboard/foundations/member/{client_id}/reply")
def foundations_reply(request: Request,client_id: int,week: int=Form(1),body: str=Form(...)):
    cohort=checked_member(request,client_id)
    if today_ist()>end_date(cohort["start_date"]):
        raise HTTPException(409,detail="This conversation is archived.")
    if body.strip():
        add_foundations_private_message(client_id,cohort["id"],"coach",body)
    return _coach_redirect(cohort,'',f"&week={week}&member_id={client_id}&view=messages")

@router.post("/dashboard/foundations/member/{client_id}/graduation")
def foundations_graduation_review(request: Request, client_id: int, coach_message: str=Form(...), csrf: str=Form(...)):
    cohort=checked_member(request,client_id)
    _check_cohort_csrf(request,csrf)
    final=get_foundations_week(cohort["id"],16)
    if not graduation_available(cohort["start_date"],today_ist(),bool(final and final["published"])):
        raise HTTPException(409,detail="Graduation reviews open in Week 16.")
    message=coach_message.strip()
    if not message or len(message)>10000:
        raise HTTPException(400,detail="Enter a personal message of 1–10000 characters.")
    member=next(m for m in get_foundations_cohort_members(cohort["id"]) if m["client_id"]==client_id and m["enrollment_status"]=="enrolled")
    save_graduation_message(member["enrollment_id"],message)
    return _coach_redirect(cohort,"",f"&member_id={client_id}&view=graduation")

@router.post("/dashboard/foundations/member/{client_id}/graduation/reopen")
def foundations_graduation_reopen(request: Request, client_id: int, revision: int=Form(...), csrf: str=Form(...)):
    cohort=checked_member(request,client_id)
    _check_cohort_csrf(request,csrf)
    final=get_foundations_week(cohort["id"],16)
    if not graduation_available(cohort["start_date"],today_ist(),bool(final and final["published"])):
        raise HTTPException(409,detail="Graduation reviews open in Week 16.")
    if not 0 <= revision < 2**63-1:
        raise HTTPException(400,detail="Invalid reflection revision.")
    member=next(m for m in get_foundations_cohort_members(cohort["id"]) if m["client_id"]==client_id and m["enrollment_status"]=="enrolled")
    if not reopen_graduation_reflection(member["enrollment_id"],revision):
        raise HTTPException(409,detail="The reflection has changed. Refresh the member's final review.")
    return _coach_redirect(cohort,"",f"&member_id={client_id}&view=graduation")
