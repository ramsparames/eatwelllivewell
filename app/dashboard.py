import os
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from app.auth import coach_is_logged_in
from app.coach.leads import lead_enrolment_context
from app.database import (
    get_transformation_interests,
    get_clarity_appointment_for_interest,
    get_pending_paid_transformation_interests,
    get_pending_international_interests,
    get_transformation_interest_payment,
    upsert_clarity_call_appointment,
    get_all_leads,
    get_lead_profile,
    get_lead_events,
    update_lead_crm,
    get_synamate_appointments_between,
    get_next_synamate_appointment_for_person,
    get_synamate_calendar_summary,
    get_synamate_calendar_resolution,
    resolve_synamate_calendar_id,
)
from app.services.client_service import ClientService
from app.services.client_portal_service import get_client_operations_status
from app.services.coaching_insights_service import get_dashboard_client_coaching_signals
from app.services.client_nudge_service import (
    default_nudge_message,
    get_latest_client_nudges,
    nudge_is_recent,
    record_client_nudge,
    whatsapp_prefilled_url,
)
from fastapi import Form
from app.config import APP_BASE_URL
from app.database import get_transformation_interest_by_id
from app.transformation_interest import (
    make_interest_application_token,
    qualify_transformation_interest_if_ready,
    CLARITY_CALENDAR_ID,
    reconcile_paid_interest_from_synamate,
)
from app.admin_recovery import (
    can_manually_recover,
    build_manual_recovery_appointment,
)

router = APIRouter()

templates: Jinja2Templates | None = None


def set_templates(template_engine: Jinja2Templates) -> None:
    global templates
    templates = template_engine


def _lead_submission_sort_key(lead):
    value = lead.get("submitted_at") or lead.get("application_submitted_at") or lead.get("assessment_submitted_at")
    if isinstance(value, datetime):
        return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).timestamp()
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time(), tzinfo=timezone.utc).timestamp()
    return float("-inf")


def _enquiry_source_label(source):
    raw = (source or "").strip().lower()
    region = "India"
    channel = raw
    if raw.startswith(("international:", "international-v2:")):
        region = "International"
        channel = raw.split(":", 1)[1]
    elif raw.startswith("india:"):
        channel = raw.split(":", 1)[1]
    labels = {
        "meta": "Meta Ads", "facebook": "Facebook", "fb": "Facebook",
        "instagram": "Instagram", "ig": "Instagram", "google": "Google",
        "google_ads": "Google Ads", "whatsapp": "WhatsApp",
        "assessment": "Via assessment", "direct": "Direct enquiry",
        "referral": "Referral", "linkedin": "LinkedIn",
        "": "Source not recorded",
    }
    return region + " · " + labels.get(channel, channel.replace("_", " ").replace("-", " ").title())


@router.get("/dashboard/leads", response_class=HTMLResponse)
def dashboard(
    request: Request,
    q: str = "",
    recovery: str = "",
):
    if not coach_is_logged_in(request):
        return RedirectResponse(
            "/coach/login",
            status_code=303,
        )

    if templates is None:
        raise RuntimeError("Templates are not configured")

    all_leads = get_all_leads()
    for pending in get_pending_international_interests():
        qualify_transformation_interest_if_ready(interest_id=pending['id'])
    transformation_interests = get_transformation_interests()
    pending_international_interests = get_pending_international_interests()
    pending_paid_interests = get_pending_paid_transformation_interests()
    today = date.today()

    interest_lead_items = []
    for interest in transformation_interests:
        interest_lead_items.append({
            "lead_type": "interest",
            "interest_id": interest.get("id"),
            "snapshot_id": interest.get("snapshot_id"),
            "name": interest.get("name") or "Lead",
            "phone": interest.get("phone"),
            "email": None,
            "source": interest.get("source") or "direct",
            "status": interest.get("status") or "new",
            "submitted_at": interest.get("submitted_at"),
            "follow_up_date": None,
            "has_application": False,
        })

    # If an assessment lead subsequently submits a Transformation enquiry,
    # the enquiry is the current pipeline stage. Keep the assessment record
    # intact, but do not present the older assessment row as the current lead.
    interest_snapshot_ids = {
        item.get("snapshot_id")
        for item in interest_lead_items
        if item.get("snapshot_id")
    }

    pipeline_leads = [
        lead
        for lead in all_leads
        if not (
            lead.get("snapshot_id")
            and lead.get("snapshot_id") in interest_snapshot_ids
        )
    ] + interest_lead_items

    total_leads = len(pipeline_leads)

    total_applications = sum(
        1
        for lead in all_leads
        if lead.get("has_application")
    )

    new_leads = 0
    clarity_calls_booked = 0

    # These lists will power the new Action Centre.
    today_followups = []
    new_applications = []
    priority_applicants = []

    for lead in all_leads:
        status = (
            lead.get("application_status")
            or lead.get("status")
            or "new"
        )

        follow_up_date = (
            lead.get("application_follow_up_date")
            or lead.get("follow_up_date")
        )

        # Use the assessment route when an assessment exists.
        # Otherwise, open the direct application route.
        if lead.get("snapshot_id"):
            lead_type = "assessment"
            lead_id = lead["snapshot_id"]
        else:
            lead_type = "application"
            lead_id = lead.get("application_id")

        if status == "new":
            new_leads += 1

        if status == "clarity_call_booked":
            clarity_calls_booked += 1

        # Due today or overdue.
        if (
            follow_up_date
            and follow_up_date <= today
            and status not in {
                "joined_foundations",
                "joined_transformation",
                "closed",
            }
        ):
            today_followups.append(
                {
                    "name": lead.get("name") or "Lead",
                    "phone": lead.get("phone"),
                    "follow_up_date": follow_up_date,
                    "is_overdue": follow_up_date < today,
                    "lead_type": lead_type,
                    "lead_id": lead_id,
                }
            )

        # Newly submitted Transformation applications.
        if lead.get("has_application") and status == "new":
            new_applications.append(
                {
                    "name": lead.get("name") or "Lead",
                    "phone": lead.get("phone"),
                    "email": lead.get("email"),
                    "submitted_at": lead.get(
                        "application_submitted_at"
                    ),
                    "lead_type": lead_type,
                    "lead_id": lead_id,
                }
            )

        # Applicants with a lower assessment score may need
        # faster personal attention.
        total_score = lead.get("total_score")

        if (
            lead.get("has_application")
            and total_score is not None
            and total_score < 45
            and status not in {
                "joined_foundations",
                "joined_transformation",
                "closed",
            }
        ):
            priority_applicants.append(
                {
                    "name": lead.get("name") or "Lead",
                    "phone": lead.get("phone"),
                    "total_score": total_score,
                    "opportunity": lead.get("opportunity"),
                    "lead_type": lead_type,
                    "lead_id": lead_id,
                }
            )

    # Detail lists for clickable lead summary cards.
    new_lead_items = []
    application_leads = []

    for lead in all_leads:
        status = (
            lead.get("application_status")
            or lead.get("status")
            or "new"
        )

        if lead.get("snapshot_id"):
            lead_type = "assessment"
            lead_id = lead["snapshot_id"]
        else:
            lead_type = "application"
            lead_id = lead.get("application_id")

        application_source = None

        if lead.get("has_application"):
            application_data = lead.get("application_data") or {}
            if isinstance(application_data, str):
                try:
                    import json
                    application_data = json.loads(application_data)
                except Exception:
                    application_data = {}

            form_type = application_data.get("form_type")
            program = str(application_data.get("program") or "").strip().lower()

            if form_type == "event_lead":
                application_source = "event"
            elif form_type == "foundations_application" or program == "foundations":
                application_source = "foundations"
            elif lead.get("interest_id"):
                application_source = "enquiry"
            elif lead.get("snapshot_id"):
                application_source = "assessment"
            else:
                application_source = "direct"

        lead["application_source"] = application_source

        item = {
            "name": lead.get("name") or "Lead",
            "email": lead.get("email"),
            "phone": lead.get("phone"),
            "status": status,
            "lead_type": lead_type,
            "lead_id": lead_id,
            "application_source": application_source,
            "submitted_at": (
                lead.get("application_submitted_at")
                or lead.get("assessment_submitted_at")
            ),
        }

        if status == "new":
            new_lead_items.append(item)

        if lead.get("has_application"):
            application_leads.append(item)

    # Transformation interest enquiries are also treated as new leads.
    # They remain stored in transformation_interest_leads and are not
    # duplicated in the main leads table.
    for interest in transformation_interests:
        if (interest.get("status") or "new") == "new":
            new_lead_items.append(
                {
                    "name": interest.get("name") or "Lead",
                    "email": None,
                    "phone": interest.get("phone"),
                    "status": "new",
                    "lead_type": "interest",
                    "lead_id": interest.get("id"),
                    "submitted_at": interest.get("submitted_at"),
                }
            )

    # Overdue follow-ups appear before today's follow-ups.
    today_followups.sort(
        key=lambda item: item["follow_up_date"]
    )

    new_applications.sort(
        key=lambda item: item["submitted_at"] or date.min,
        reverse=True,
    )

    priority_applicants.sort(
        key=lambda item: item["total_score"]
    )

    follow_ups_due = len(today_followups)

    # Transformation interest enquiries are stored separately from
    # assessment/application leads, but should also appear in All Leads.
    interest_lead_rows = []

    for interest in transformation_interests:
        has_application = bool(interest.get("application_id"))

        interest_lead_rows.append(
            {
                "snapshot_id": interest.get("snapshot_id"),
                "application_id": interest.get("application_id"),
                "interest_id": interest.get("id"),
                "lead_type": "application" if has_application else "interest",
                "name": (
                    interest.get("application_name")
                    or interest.get("name")
                    or "Lead"
                ),
                "email": interest.get("application_email") or interest.get("email"),
                "phone": (
                    interest.get("application_phone")
                    or interest.get("phone")
                ),
                "total_score": None,
                "opportunity": None,
                "strength": None,
                "status": (
                    interest.get("application_status")
                    or interest.get("status")
                    or "new"
                ),
                "application_status": interest.get("application_status"),
                "has_application": has_application,
                "application_source": ("enquiry" if has_application else (interest.get("source") or "direct")),
                "source": interest.get("source"),
                "follow_up_date": None,
                "application_follow_up_date": None,
                "submitted_at": (
                    interest.get("application_submitted_at")
                    or interest.get("submitted_at")
                ),
            }
        )

    # Once an assessment lead submits a Transformation enquiry, the enquiry
    # is the current pipeline stage. Keep the assessment record in the
    # database, but don't display it as a second current lead.
    interest_snapshot_ids = {
        row.get("snapshot_id")
        for row in interest_lead_rows
        if row.get("snapshot_id")
    }

    current_assessment_leads = [
        lead
        for lead in all_leads
        if not (
            lead.get("snapshot_id")
            and lead.get("snapshot_id") in interest_snapshot_ids
        )
    ]

    display_leads = current_assessment_leads + interest_lead_rows
    for lead in display_leads:
        if lead.get("lead_type") == "interest" or lead.get("source") and lead.get("interest_id"):
            lead["source_label"] = _enquiry_source_label(lead.get("source"))
    display_leads.sort(key=_lead_submission_sort_key, reverse=True)

    # Unified pipeline: summary counts must match the leads shown below.
    total_leads = len(display_leads)

    total_applications = sum(
        1
        for lead in display_leads
        if lead.get("has_application")
    )

    new_leads = sum(
        1
        for lead in display_leads
        if (
            (
                lead.get("application_status")
                if lead.get("has_application")
                and lead.get("application_status")
                else lead.get("status")
            )
            or "new"
        ) == "new"
    )

    search_query = q.strip().lower()
    leads = display_leads

    if search_query:
        filtered_leads = []

        for lead in display_leads:
            searchable_values = [
                lead.get("name"),
                lead.get("phone"),
                lead.get("email"),
                lead.get("opportunity"),
                lead.get("strength"),
                lead.get("status"),
                lead.get("application_status"),
                lead.get("source"),
                lead.get("source_label"),
                lead.get("application_source"),
            ]

            searchable_text = " ".join(
                str(value)
                for value in searchable_values
                if value is not None
            ).lower()

            if search_query in searchable_text:
                filtered_leads.append(lead)

        leads = filtered_leads

    today_focus = []

    if follow_ups_due:
        today_focus.append(
            f"🔴 {follow_ups_due} follow-up"
            + ("s" if follow_ups_due != 1 else "")
            + " due"
        )

    if clarity_calls_booked:
        today_focus.append(
            f"📞 {clarity_calls_booked} clarity call"
            + ("s" if clarity_calls_booked != 1 else "")
            + " booked"
        )

    if new_leads:
        today_focus.append(
            f"🆕 {new_leads} new lead"
            + ("s" if new_leads != 1 else "")
        )

    return templates.TemplateResponse(
        "coach/leads.html",
        {
            "request": request,
            "leads": leads,
            "search_query": q,
            "total_leads": total_leads,
            "total_applications": total_applications,
            "new_leads": new_leads,
            "clarity_calls_booked": clarity_calls_booked,
            "follow_ups_due": follow_ups_due,
            "today": today,
            "today_focus": today_focus,

            # New Action Centre data
            "today_followups": today_followups,
            "new_applications": new_applications,
            "priority_applicants": priority_applicants,
            "transformation_interests": transformation_interests,
            "pending_paid_interests": pending_paid_interests,
            "pending_international_interests": pending_international_interests,
            "recovery_result": recovery,
            "new_lead_items": new_lead_items,
            "application_leads": application_leads,
        },
    )
    
@router.post("/dashboard/leads/interest/{interest_id}/recover-booking")
def recover_transformation_interest_booking(
    request: Request,
    interest_id: int,
):
    """Admin-only escape hatch for a paid booking visible in Synamate."""
    if not coach_is_logged_in(request):
        return RedirectResponse("/coach/login", status_code=303)

    interest = get_transformation_interest_by_id(interest_id)
    if interest is None:
        raise HTTPException(
            status_code=404,
            detail="Transformation enquiry not found",
        )

    payment = get_transformation_interest_payment(interest_id)
    if not can_manually_recover(interest, payment):
        reason = (
            "already_qualified"
            if (interest.get("status") or "pending") != "pending"
            else "payment_missing"
        )
        return RedirectResponse(
            f"/dashboard/leads?recovery={reason}",
            status_code=303,
        )

    appointment = build_manual_recovery_appointment(
        interest,
        calendar_id=CLARITY_CALENDAR_ID,
    )
    upsert_clarity_call_appointment(**appointment)

    qualified = qualify_transformation_interest_if_ready(
        interest_id=interest_id
    )
    outcome = "recovered" if qualified else "failed"
    return RedirectResponse(
        f"/dashboard/leads?recovery={outcome}",
        status_code=303,
    )


@router.get(
    "/dashboard/leads/interest/{interest_id}",
    response_class=HTMLResponse,
)
def transformation_interest_profile(
    request: Request,
    interest_id: int,
):
    if not coach_is_logged_in(request):
        return RedirectResponse(
            "/coach/login",
            status_code=303,
        )

    if templates is None:
        raise RuntimeError("Templates are not configured")

    from app.database import get_transformation_interest_by_id

    interest = get_transformation_interest_by_id(interest_id)

    if interest is None:
        raise HTTPException(
            status_code=404,
            detail="Transformation enquiry not found",
        )

    appointment = get_clarity_appointment_for_interest(interest_id, CLARITY_CALENDAR_ID)
    if appointment:
        appointment = dict(appointment)
        appointment["manual_recovery"] = str(appointment.get("external_appointment_id") or "").startswith("manual-recovery:")
        appointment["local_start_time"] = appointment["start_time"].astimezone(ZoneInfo("Asia/Kolkata"))
        appointment["upcoming"] = appointment["start_time"] >= datetime.now(timezone.utc)
    return templates.TemplateResponse(
        "transformation_interest.html",
        {
            "request": request,
            "interest": interest,
            "appointment": appointment,
            "source_label": _enquiry_source_label(interest.get("source")),
        },
    )


@router.get(
    "/dashboard/leads/{lead_type}/{lead_id}",
    response_class=HTMLResponse,
)
def lead_profile(
    request: Request,
    lead_type: str,
    lead_id: int,
):
    if not coach_is_logged_in(request):
        return RedirectResponse(
            "/coach/login",
            status_code=303,
        )

    if templates is None:
        raise RuntimeError("Templates are not configured")

    if lead_type == "assessment":
        lead = get_lead_profile(snapshot_id=lead_id)

    elif lead_type == "application":
        lead = get_lead_profile(application_id=lead_id)

    else:
        raise HTTPException(
            status_code=404,
            detail="Lead type not found",
        )

    if lead is None:
        raise HTTPException(
            status_code=404,
            detail="Lead not found",
        )

    # When an assessment is linked to an application, show and edit that
    # application's CRM fields consistently, rather than the snapshot stage.
    lead = dict(lead)
    application_id = lead.get("application_id")
    if lead_type == "assessment" and application_id:
        lead["status"] = lead.get("application_status")
        lead["coach_notes"] = lead.get("application_coach_notes")
        lead["follow_up_date"] = lead.get("application_follow_up_date")
    lead["status"] = lead.get("status") or "new"
    enrolment = lead_enrolment_context(request, lead, lead_type, lead_id, lead["status"])

    events = get_lead_events(
        snapshot_id=lead.get("snapshot_id") or (lead_id if lead_type == "assessment" else None),
        application_id=application_id or (lead_id if lead_type == "application" else None),
    )
    clarity_booking_url = os.getenv("SYNAMATE_CLARITY_CALL_URL", "").strip()
    clarity_calendar_id = resolve_synamate_calendar_id(
        role="clarity",
        expected_name=os.getenv(
            "SYNAMATE_CLARITY_CALENDAR_NAME",
            "Clarity Call with Sushma",
        ).strip(),
        explicit_calendar_id=os.getenv(
            "SYNAMATE_CLARITY_CALENDAR_ID",
            "",
        ).strip(),
    )

    next_clarity_call = (
        get_next_synamate_appointment_for_person(
            email=lead.get("email"),
            phone=lead.get("phone") or lead.get("application_phone"),
            calendar_id=clarity_calendar_id,
        )
        if clarity_calendar_id
        else None
    )
    if next_clarity_call and next_clarity_call.get("start_time"):
        next_clarity_call = dict(next_clarity_call)
        next_clarity_call["local_start_time"] = next_clarity_call["start_time"].astimezone(
            ZoneInfo("Asia/Kolkata")
        )
    now = datetime.now(timezone.utc)
    today_date = now.date()
    yesterday_date = today_date - timedelta(days=1)
    
    timeline_groups = {
        "Today": [],
        "Yesterday": [],
        "Earlier": [],
    }
    
    for event in events:
        created_at = event.get("created_at")
    
        if not created_at:
            timeline_groups["Earlier"].append(event)
            continue
    
        event_date = created_at.date()
    
        if event_date == today_date:
            timeline_groups["Today"].append(event)
    
        elif event_date == yesterday_date:
            timeline_groups["Yesterday"].append(event)
    
        else:
            timeline_groups["Earlier"].append(event)
    return templates.TemplateResponse(
        "coach/lead.html",
        {
            "request": request,
            "lead": lead,
            "lead_type": lead_type,
            "lead_id": lead_id,
            "saved": request.query_params.get("saved") == "1",
            "events": events,
            "timeline_groups": timeline_groups,
            "clarity_booking_url": clarity_booking_url,
            "next_clarity_call": next_clarity_call,
            **enrolment,
        },
    )


@router.post("/dashboard/leads/{lead_type}/{lead_id}/update")
def update_lead(
    request: Request,
    lead_type: str,
    lead_id: int,
    status: str = Form(...),
    coach_notes: str = Form(""),
    follow_up_date: str = Form(""),
):
    if not coach_is_logged_in(request):
        return RedirectResponse(
            "/coach/login",
            status_code=303,
        )

    try:
        updated = update_lead_crm(
            lead_type=lead_type,
            lead_id=lead_id,
            status=status,
            coach_notes=coach_notes.strip() or None,
            follow_up_date=follow_up_date or None,
        )

    except ValueError as error:
        request.session["lead_update_error"] = {
            "lead_type": lead_type, "lead_id": lead_id, "message": str(error)
        }
        return RedirectResponse(
            f"/dashboard/leads/{lead_type}/{lead_id}?save_failed=1",
            status_code=303,
        )

    if not updated:
        raise HTTPException(
            status_code=404,
            detail="Lead not found",
        )

    return RedirectResponse(
        url=f"/dashboard/leads/{lead_type}/{lead_id}?saved=1",
        status_code=303,
    )
@router.get(
    "/dashboard",
    response_class=HTMLResponse,
)
def dashboard_home(request: Request):
    if not coach_is_logged_in(request):
        return RedirectResponse("/coach/login", status_code=303)

    clients = ClientService.dashboard_clients()
    active_clients = [
        dict(client)
        for client in clients
        if client.get("status") == "active"
    ]

    clarity_calendar_id = resolve_synamate_calendar_id(
        role="clarity",
        expected_name=os.getenv(
            "SYNAMATE_CLARITY_CALENDAR_NAME",
            "Clarity Call with Sushma",
        ).strip(),
        explicit_calendar_id=os.getenv(
            "SYNAMATE_CLARITY_CALENDAR_ID",
            "",
        ).strip(),
    )

    coaching_calendar_id = resolve_synamate_calendar_id(
        role="coaching",
        expected_name=os.getenv(
            "SYNAMATE_COACHING_CALENDAR_NAME",
            "Coaching Call with Sushma",
        ).strip(),
        explicit_calendar_id=os.getenv(
            "SYNAMATE_COACHING_CALENDAR_ID",
            "",
        ).strip(),
    )

    local_tz = ZoneInfo("Asia/Kolkata")
    local_now = datetime.now(local_tz)
    local_start = datetime.combine(
        local_now.date(),
        datetime.min.time(),
        tzinfo=local_tz,
    )
    local_end = local_start + timedelta(days=1)

    calls_today = []

    def normalized_phone(value):
        return "".join(ch for ch in (value or "") if ch.isdigit())

    coaching_calls = (
        get_synamate_appointments_between(
            local_start.astimezone(timezone.utc),
            local_end.astimezone(timezone.utc),
            calendar_id=coaching_calendar_id,
        )
        if coaching_calendar_id
        else []
    )

    for call in coaching_calls:
        item = dict(call)
        local_start_time = item["start_time"].astimezone(local_tz)
        matched_client = None
        call_email = (item.get("email") or "").strip().lower()
        call_phone = normalized_phone(item.get("phone"))

        for client in active_clients:
            email_match = (
                call_email
                and (client.get("email") or "").strip().lower() == call_email
            )
            phone_match = (
                call_phone
                and normalized_phone(client.get("phone")) == call_phone
            )
            if email_match or phone_match:
                matched_client = client
                break

        item["name"] = (
            item.get("name")
            or (matched_client or {}).get("name")
            or "Coaching client"
        )
        item["next_call_time"] = local_start_time.strftime("%I:%M %p").lstrip("0")
        item["call_type"] = "Coaching Call"
        item["sort_time"] = local_start_time
        item["href"] = (
            f"/dashboard/clients/{matched_client['id']}?tab=weekly"
            if matched_client
            else "/dashboard/clients"
        )
        calls_today.append(item)

    clarity_calls = (
        get_synamate_appointments_between(
            local_start.astimezone(timezone.utc),
            local_end.astimezone(timezone.utc),
            calendar_id=clarity_calendar_id,
        )
        if clarity_calendar_id
        else []
    )

    for call in clarity_calls:
        item = dict(call)
        local_start_time = item["start_time"].astimezone(local_tz)
        item["name"] = item.get("name") or "Clarity Call"
        item["next_call_time"] = local_start_time.strftime("%I:%M %p").lstrip("0")
        item["call_type"] = "Clarity Call · Lead"
        item["sort_time"] = local_start_time
        item["href"] = "/dashboard/leads"
        calls_today.append(item)

    calls_today.sort(key=lambda item: item.get("sort_time") or local_now)

    week_start = local_start - timedelta(days=local_start.weekday())
    week_end = week_start + timedelta(days=7)

    coaching_week_calls = (
        get_synamate_appointments_between(
            week_start.astimezone(timezone.utc),
            week_end.astimezone(timezone.utc),
            calendar_id=coaching_calendar_id,
        )
        if coaching_calendar_id
        else []
    )
    clarity_week_calls = (
        get_synamate_appointments_between(
            week_start.astimezone(timezone.utc),
            week_end.astimezone(timezone.utc),
            calendar_id=clarity_calendar_id,
        )
        if clarity_calendar_id
        else []
    )

    # Build display-ready weekly schedule rows, not just raw appointment rows.
    calls_this_week = []

    for call in coaching_week_calls:
        item = dict(call)
        local_start_time = item["start_time"].astimezone(local_tz)
        matched_client = None
        call_email = (item.get("email") or "").strip().lower()
        call_phone = normalized_phone(item.get("phone"))

        for client in active_clients:
            email_match = (
                call_email
                and (client.get("email") or "").strip().lower() == call_email
            )
            phone_match = (
                call_phone
                and normalized_phone(client.get("phone")) == call_phone
            )
            if email_match or phone_match:
                matched_client = client
                break

        item["name"] = (
            item.get("name")
            or (matched_client or {}).get("name")
            or "Coaching client"
        )
        item["call_type"] = "Coaching Call"
        item["local_start_time"] = local_start_time
        item["date_label"] = local_start_time.strftime("%a, %d %b")
        item["time_label"] = local_start_time.strftime("%I:%M %p").lstrip("0")
        item["href"] = (
            f"/dashboard/clients/{matched_client['id']}?tab=weekly"
            if matched_client
            else "/dashboard/clients"
        )
        calls_this_week.append(item)

    for call in clarity_week_calls:
        item = dict(call)
        local_start_time = item["start_time"].astimezone(local_tz)
        item["name"] = item.get("name") or "Clarity Call"
        item["call_type"] = "Clarity Call · Lead"
        item["local_start_time"] = local_start_time
        item["date_label"] = local_start_time.strftime("%a, %d %b")
        item["time_label"] = local_start_time.strftime("%I:%M %p").lstrip("0")
        item["href"] = "/dashboard/leads"
        calls_this_week.append(item)

    calls_this_week.sort(
        key=lambda item: item.get("local_start_time") or local_now
    )

    # One schedule for the dashboard: upcoming calls from now through Sunday.
    # Today's calls stay in the same chronological list and are highlighted
    # visually by the template rather than duplicated in a separate card.
    schedule_calls = []
    for item in calls_this_week:
        starts_at = item.get("local_start_time")
        if starts_at and starts_at >= local_now:
            item = dict(item)
            item["is_today"] = starts_at.date() == local_now.date()
            item["schedule_day"] = starts_at.date()
            schedule_calls.append(item)

    # Production operations status: one rule set for dashboard + client list.
    needs_attention_clients = []
    clients_without_next_call = []
    missed_update_clients = []
    measurement_due_clients = []
    review_overdue_clients = []
    no_next_call_clients = []
    operations_counts = {
        "missed_daily": 0,
        "measurement_due": 0,
        "weekly_review_overdue": 0,
        "no_next_call": 0,
        "low_adherence": 0,
        "workouts_behind": 0,
    }

    for client in active_clients:
        # Existing operational alerts: missed updates, measurements,
        # overdue review and no next call.
        ops = dict(
            get_client_operations_status(
                client,
                local_now.date(),
            )
        )
        ops["reasons"] = list(ops.get("reasons") or [])

        # Add coaching intelligence using this client's own coaching-week
        # boundaries, not calendar Monday-Sunday weeks.
        coaching_signals = {
            "action_percent": None,
            "low_adherence": False,
            "workouts_assigned": 0,
            "workouts_completed": 0,
            "workouts_behind": False,
            "reasons": [],
        }

        if ops.get("week_start") and ops.get("week_end"):
            coaching_signals = get_dashboard_client_coaching_signals(
                client["id"],
                ops["week_start"],
                ops["week_end"],
                local_now.date(),
            )

        ops["coaching_signals"] = coaching_signals

        for reason in coaching_signals.get("reasons") or []:
            if reason not in ops["reasons"]:
                ops["reasons"].append(reason)

        if coaching_signals.get("low_adherence"):
            operations_counts["low_adherence"] += 1

        if coaching_signals.get("workouts_behind"):
            operations_counts["workouts_behind"] += 1

        # Coaching signals should bring a client into the SAME Needs attention
        # list even if operational housekeeping is otherwise up to date.
        if (
            coaching_signals.get("low_adherence")
            or coaching_signals.get("workouts_behind")
        ):
            ops["health_key"] = "attention"
            ops["health_label"] = "Needs attention"

        ops["attention_count"] = len(ops["reasons"])

        client["operations"] = ops
        client["current_week"] = ops["week_number"]
        client["has_synced_next_call"] = not ops["no_next_call"]

        if ops["no_next_call"]:
            clients_without_next_call.append(client)
            no_next_call_clients.append(client)
            operations_counts["no_next_call"] += 1
        if ops["missed_daily_count"] >= 2:
            missed_update_clients.append(client)
            operations_counts["missed_daily"] += 1
        if ops["measurement_due"]:
            measurement_due_clients.append(client)
            operations_counts["measurement_due"] += 1
        if ops["weekly_review_overdue"]:
            review_overdue_clients.append(client)
            operations_counts["weekly_review_overdue"] += 1
        if ops["health_key"] == "attention":
            needs_attention_clients.append(client)

    needs_attention_clients.sort(
        key=lambda client: (
            -client["operations"]["attention_count"],
            client.get("name") or "",
        )
    )

    # Dashboard presentation is intentionally simpler than the raw operations
    # engine. "Needs follow-up" means Sushma should actively intervene:
    # missed tracking (2+ days) or low commitment adherence.
    # "Ready for review" is kept separate so it does not disappear inside
    # the broader Needs attention bucket.
    latest_nudges = get_latest_client_nudges(
        [client["id"] for client in active_clients]
    )
    follow_up_clients = []
    review_ready_clients = []

    for client in active_clients:
        ops = client.get("operations") or {}
        signals = ops.get("coaching_signals") or {}

        follow_reasons = []
        if (ops.get("missed_daily_count") or 0) >= 2:
            missed = ops.get("missed_daily_count") or 0
            follow_reasons.append(
                f"No tracking for {missed} day"
                + ("s" if missed != 1 else "")
            )

        if signals.get("low_adherence"):
            action_percent = signals.get("action_percent")
            if action_percent is not None:
                follow_reasons.append(
                    f"Action consistency {round(action_percent)}%"
                )
            else:
                follow_reasons.append("Low action consistency")

        if follow_reasons:
            client["dashboard_follow_up_reasons"] = follow_reasons
            last_nudge = latest_nudges.get(client["id"])
            client["last_nudge"] = last_nudge
            client["nudge_recent"] = nudge_is_recent(last_nudge)
            client["suggested_nudge_reason"] = (
                "missed_tracking"
                if (ops.get("missed_daily_count") or 0) >= 2
                else "low_adherence"
            )
            follow_up_clients.append(client)

        if ops.get("weekly_review_overdue"):
            review_ready_clients.append(client)

    follow_up_clients.sort(
        key=lambda client: (
            -(client.get("operations", {}).get("missed_daily_count") or 0),
            client.get("name") or "",
        )
    )
    review_ready_clients.sort(
        key=lambda client: client.get("name") or ""
    )

    all_leads = get_all_leads()
    new_leads = 0

    for lead in all_leads:
        status = (
            lead.get("application_status")
            or lead.get("status")
            or "new"
        )
        if status == "new":
            new_leads += 1

    return templates.TemplateResponse(
        "dashboard_home.html",
        {
            "request": request,
            "active_clients": active_clients,
            "clients_without_next_call": clients_without_next_call,
            "needs_attention_clients": needs_attention_clients,
            "follow_up_clients": follow_up_clients,
            "review_ready_clients": review_ready_clients,
            "operations_counts": operations_counts,
            "missed_update_clients": missed_update_clients,
            "measurement_due_clients": measurement_due_clients,
            "review_overdue_clients": review_overdue_clients,
            "no_next_call_clients": no_next_call_clients,
            "calls_today": calls_today,
            "calls_this_week": calls_this_week,
            "schedule_calls": schedule_calls,
            "new_leads": new_leads,
            "today": local_now.date(),
            "synamate_calendar_configured": bool(
                clarity_calendar_id and coaching_calendar_id
            ),
        },
    )



@router.get("/dashboard/clients/{client_id}/nudge", response_class=HTMLResponse)
def client_nudge_preview(
    request: Request,
    client_id: int,
    reason: str = "missed_tracking",
    source: str = "dashboard",
):
    if not coach_is_logged_in(request):
        return RedirectResponse("/coach/login", status_code=303)

    client = next(
        (
            dict(row)
            for row in ClientService.dashboard_clients()
            if row.get("id") == client_id
        ),
        None,
    )
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")

    allowed_reasons = {
        "missed_tracking",
        "low_adherence",
        "workout",
        "reflection",
        "custom",
    }
    if reason not in allowed_reasons:
        reason = "custom"

    latest = get_latest_client_nudges([client_id]).get(client_id)

    return templates.TemplateResponse(
        "coach/nudge_client.html",
        {
            "request": request,
            "active_nav": "clients",
            "client": client,
            "reason": reason,
            "message": default_nudge_message(
                client_name=client.get("name"),
                reason=reason,
            ),
            "last_nudge": latest,
            "source": "clients" if source == "clients" else "dashboard",
        },
    )


@router.post("/dashboard/clients/{client_id}/nudge")
def send_client_nudge(
    request: Request,
    client_id: int,
    reason: str = Form("custom"),
    message: str = Form(...),
):
    if not coach_is_logged_in(request):
        return RedirectResponse("/coach/login", status_code=303)

    client = next(
        (
            dict(row)
            for row in ClientService.dashboard_clients()
            if row.get("id") == client_id
        ),
        None,
    )
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")

    clean_message = message.strip() or default_nudge_message(
        client_name=client.get("name"),
        reason=reason,
    )

    try:
        whatsapp_url = whatsapp_prefilled_url(
            phone=client.get("phone"),
            message=clean_message,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Record only after the WhatsApp URL has been validated successfully.
    record_client_nudge(
        client_id=client_id,
        reason=reason,
        message=clean_message,
    )

    return RedirectResponse(whatsapp_url, status_code=303)


@router.get("/dashboard/synamate-calendars", response_class=HTMLResponse)
def synamate_calendar_diagnostic(request: Request):
    if not coach_is_logged_in(request):
        return RedirectResponse("/coach/login", status_code=303)

    rows = get_synamate_calendar_summary()
    resolution = get_synamate_calendar_resolution()
    clarity_id = resolution["clarity"]["calendar_id"]
    coaching_id = resolution["coaching"]["calendar_id"]

    body_rows = []
    for row in rows:
        role = "Unassigned"
        if row.get("calendar_id") == clarity_id:
            role = "Clarity Call"
        elif row.get("calendar_id") == coaching_id:
            role = "Coaching Call"

        body_rows.append(
            "<tr>"
            f"<td>{role}</td>"
            f"<td>{row.get('calendar_name') or '—'}</td>"
            f"<td><code>{row.get('calendar_id')}</code></td>"
            f"<td>{row.get('example_title') or '—'}</td>"
            f"<td>{row.get('appointment_count')}</td>"
            "</tr>"
        )

    html = (
        "<html><head><title>Synamate Calendars</title>"
        "<style>body{font-family:Arial,sans-serif;max-width:900px;margin:40px auto;padding:0 20px;color:#29232e}"
        "table{width:100%;border-collapse:collapse}th,td{padding:10px;border-bottom:1px solid #ddd;text-align:left}"
        "code{background:#f6f1f8;padding:3px 6px;border-radius:5px}</style></head><body>"
        "<h1>Synamate calendar IDs</h1>"
        "<p>NourisHer automatically maps webhook calendars by name. Expected names: <b>Clarity Call with Sushma</b> and <b>Coaching Call with Sushma</b>.</p>"
        "<table><tr><th>Role</th><th>Calendar name</th><th>Calendar ID</th><th>Example appointment</th><th>Appointments</th></tr>"
        + "".join(body_rows)
        + "</table>"
        "<h2>Render environment variables</h2>"
        "<p><code>SYNAMATE_CLARITY_CALENDAR_ID</code></p>"
        "<p><code>SYNAMATE_COACHING_CALENDAR_ID</code></p>"
        "<p><a href='/dashboard'>← Back to dashboard</a></p>"
        "</body></html>"
    )
    return HTMLResponse(html)





@router.get(
    "/dashboard/leads/interest/{interest_id}/application-link",
    response_class=HTMLResponse,
)
def transformation_interest_application_link(
    request: Request,
    interest_id: int,
):
    if not coach_is_logged_in(request):
        return RedirectResponse("/coach/login", status_code=303)

    interest = get_transformation_interest_by_id(interest_id)
    if not interest:
        raise HTTPException(status_code=404, detail="Transformation enquiry not found")

    token = make_interest_application_token(interest_id)
    base_url = (APP_BASE_URL or str(request.base_url)).rstrip("/")
    application_url = "https://forms.gle/CZi1paoJbsUUPsko9"
    name = interest.get("name") or "this prospect"
    safe_url = application_url.replace("&", "&amp;").replace('"', "&quot;")
    safe_name = str(name).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    return HTMLResponse(f"""
    <!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>Send NourisHer Application Form | NourisHer</title>
    <style>
      body{{margin:0;background:#faf8fb;color:#302a33;font-family:Arial,sans-serif}}
      .wrap{{max-width:720px;margin:70px auto;padding:0 22px}}
      .card{{background:#fff;border:1px solid #eadfeb;border-radius:22px;padding:34px;box-shadow:0 12px 35px rgba(52,18,67,.08)}}
      h1{{margin:0 0 10px;color:#4a0872;font-size:30px}} p{{line-height:1.7;color:#665e69}}
      .box{{margin:22px 0;padding:18px;background:#f7effc;border-radius:14px;word-break:break-all;font-size:13px}}
      button,a{{display:inline-block;border:0;border-radius:999px;padding:13px 19px;font-weight:700;text-decoration:none;cursor:pointer}}
      button{{background:#5b0e91;color:#fff}} a{{background:#f2e9f6;color:#5b0e91;margin-left:8px}}
      .done{{margin-top:14px;color:#226e59;font-size:13px;min-height:20px}}
    </style></head><body><main class="wrap"><section class="card">
      <p style="color:#5b0e91;font-weight:800;letter-spacing:.08em;text-transform:uppercase;font-size:11px">NourisHer Transformation</p>
      <h1>Send the application form to {safe_name}</h1>
      <p>Use the Google Form below to send {safe_name} the full NourisHer application. The prospect will complete the form directly in Google Forms.</p>
      <div class="box" id="application-link">{safe_url}</div>
      <button type="button" onclick="copyLink()">Copy application form link</button>
      <a href="{safe_url}" target="_blank" rel="noopener">Open application form</a>
      <div class="done" id="done" aria-live="polite"></div>
      <p style="font-size:12px;margin-top:24px">Send this form link to the prospect on WhatsApp. They will complete the full application before booking a Clarity Call.</p>
    </section></main>
    <script>function copyLink(){{navigator.clipboard.writeText(document.getElementById('application-link').innerText).then(function(){{document.getElementById('done').textContent='Application form link copied.'}}).catch(function(){{document.getElementById('done').textContent='Copy failed. Select the link and copy it manually.'}})}}</script>
    </body></html>
    """)

@router.post("/dashboard/leads/interest/{interest_id}/reconcile-international")
def reconcile_international_booking(request: Request,interest_id: int):
    if not coach_is_logged_in(request):
        return RedirectResponse("/coach/login",status_code=303)
    interest=get_transformation_interest_by_id(interest_id)
    if not interest or not str(interest.get("source") or "").startswith(("international:", "international-v2:")):
        raise HTTPException(404)
    if interest.get("status")!="pending":
        return RedirectResponse("/dashboard/leads?recovery=already_qualified",303)
    qualified=qualify_transformation_interest_if_ready(interest_id=interest_id)
    if not qualified and reconcile_paid_interest_from_synamate(interest):
        qualified=qualify_transformation_interest_if_ready(interest_id=interest_id)
    return RedirectResponse("/dashboard/leads?recovery="+("recovered" if qualified else "no_booking"),303)
