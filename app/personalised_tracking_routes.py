from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, HTMLResponse
from fastapi.templating import Jinja2Templates
from app.auth import coach_is_logged_in
from app.services.client_service import ClientService
from app.services.client_portal_service import get_client_by_token, get_editable_week_dates, get_week_completion
from app.services.personalised_tracking import METRICS, eligible, enabled_metrics, configure, save_values, history, metric_summary

router=APIRouter()
templates=Jinja2Templates(directory=str(Path(__file__).resolve().parents[1]/"templates"))

def local_today(client):
    try:
        zone=ZoneInfo(client.get("timezone") or "Asia/Kolkata")
    except Exception:
        zone=ZoneInfo("Asia/Kolkata")
    return datetime.now(zone).date()

def coach_client(client_id):
    profile=ClientService.profile(client_id)
    if not profile or not eligible(profile["client"]):
        raise HTTPException(404, "Transformation client not found")
    return profile["client"]

def portal_client(token):
    client=get_client_by_token(token)
    if not client or not eligible(client):
        raise HTTPException(404,"Client not found")
    return client

@router.get("/dashboard/clients/{client_id}/personalised-tracking",response_class=HTMLResponse)
def coach_tracking(request:Request,client_id:int,period:str="30"):
    if not coach_is_logged_in(request):
        return RedirectResponse("/coach/login",303)
    client=coach_client(client_id)
    today=local_today(client)
    enabled=enabled_metrics(client_id)
    days={"7":7,"30":30,"all":None}.get(period,30)
    rows=history(client_id,today,days)
    summaries={}
    for key in METRICS:
        summaries[key]={
            "current":metric_summary(rows,key,today-timedelta(days=6),today),
            "previous":metric_summary(rows,key,today-timedelta(days=13),today-timedelta(days=7)),
        }
    # Weekly comparison is independent of selected chart range.
    if days==7:
        comparison=history(client_id,today,14)
        for key in METRICS:
            summaries[key]["previous"]=metric_summary(comparison,key,today-timedelta(days=13),today-timedelta(days=7))
    series={key:[r for r in rows if r["metric"]==key] for key in METRICS}
    return templates.TemplateResponse("coach/personalised_tracking.html",{"request":request,"active_nav":"clients","client":client,"metrics":METRICS,"enabled":enabled,"series":series,"summaries":summaries,"period":period,"saved":request.query_params.get("saved")=="1"})

@router.post("/dashboard/clients/{client_id}/personalised-tracking")
def coach_configure(request:Request,client_id:int,metrics:list[str]=Form(default=[])):
    if not coach_is_logged_in(request):
        return RedirectResponse("/coach/login",303)
    coach_client(client_id)
    try:
        configure(client_id,metrics)
    except ValueError as exc:
        raise HTTPException(400,str(exc))
    return RedirectResponse(f"/dashboard/clients/{client_id}/personalised-tracking?saved=1",303)

@router.get("/client/{access_token}/personalised-tracking",response_class=HTMLResponse)
def client_tracking(request:Request,access_token:str,day:str=""):
    client=portal_client(access_token)
    enabled=enabled_metrics(client["id"])
    if not enabled:
        return RedirectResponse(f"/client/{access_token}/data",303)
    today=local_today(client)
    editable=get_editable_week_dates(client["id"],today)
    editable=[d for d in editable if d<=today and (not client.get("start_date") or d>=client["start_date"])]
    try:
        selected=date.fromisoformat(day) if day else today
    except ValueError:
        selected=today
    if selected>today:
        selected=today
    rows=history(client["id"],today)
    values={r["metric"]:r["value"] for r in rows if r["tracked_on"]==selected}
    return templates.TemplateResponse("client/personalised_tracking.html",{"request":request,"client":client,"access_token":access_token,"active_tab":"data","portal_week_number":get_week_completion(client["id"],on_date=today)["week_number"],"metrics":METRICS,"enabled":enabled,"editable":editable,"selected":selected,"can_edit":selected in editable,"values":values,"rows":[r for r in reversed(rows) if r["metric"] in enabled],"saved":request.query_params.get("saved")=="1"})

@router.post("/client/{access_token}/personalised-tracking")
def client_save(access_token:str,tracked_on:date=Form(...),sleep_score:str|None=Form(None),sleep_minutes:str|None=Form(None),sleep_quality:str|None=Form(None)):
    client=portal_client(access_token)
    today=local_today(client)
    if tracked_on not in get_editable_week_dates(client["id"],today) or tracked_on>today or (client.get("start_date") and tracked_on<client["start_date"]):
        raise HTTPException(400,"Only current coaching week dates through today can be edited")
    values={k:v for k,v in {"sleep_score":sleep_score,"sleep_minutes":sleep_minutes,"sleep_quality":sleep_quality}.items() if v is not None}
    try:
        save_values(client["id"],tracked_on,values)
    except ValueError as exc:
        raise HTTPException(400,str(exc))
    return RedirectResponse(f"/client/{access_token}/personalised-tracking?day={tracked_on.isoformat()}&saved=1",303)
