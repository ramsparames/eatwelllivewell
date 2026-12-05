
from app.dashboard import router as dashboard_router
from app.coach.clients import router as clients_router
from app.coach.leads import router as leads_router
from app.coach.foundations import router as foundations_router, set_templates as set_foundations_templates
from app.client.foundations import router as foundations_member_router
from app.dashboard import set_templates
from starlette.middleware.sessions import SessionMiddleware
from app.application import router as application_router, _verify_form_token, _rate_limit, _client_ip
from app.auth import router as auth_router, coach_is_logged_in
from app.auth import set_templates as set_auth_templates
from app.config import SESSION_SECRET, validate_required_settings
from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from app.database import (
    add_lead_event,
    create_database,
    save_snapshot,
    get_all_leads,
    get_lead_by_id,
)

from app.scoring import calculate_score
from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.responses import Response
from fastapi import HTTPException
from fastapi.templating import Jinja2Templates

from fastapi.staticfiles import StaticFiles
from pathlib import Path
from app.email import send_assessment_notification
from app.webhooks import router as webhook_router
from app.transformation_interest import router as transformation_interest_router
from app.database import create_database

create_database()

app = FastAPI()

from fastapi.responses import FileResponse

# Project root: /opt/render/project/src in production.
BASE_DIR = Path(__file__).resolve().parent.parent
SITE_URL = "https://eatwelllivewell.in"

@app.get("/sitemap.xml", include_in_schema=False)
async def sitemap():
    """Generate the public sitemap dynamically so deployment does not depend on a
    separate app/static/sitemap.xml file being present."""
    public_pages = [
        ("/", "index.html"),
        ("/transformation", "transformation.html"),
        ("/foundations", "foundations.html"),
        ("/foundations-application", "foundations-application.html"),
        ("/foundations-thank-you", "foundations-thank-you.html"),
        ("/success-stories", "success-stories.html"),
        ("/journal", "journal.html"),
        ("/assessment", "assessment.html"),
        ("/results", "results.html"),
        ("/join-form", "join-form.html"),
        ("/join", "join.html"),
        ("/thank-you", "thank-you.html"),
        ("/welcome", "welcome.html"),
        ("/menopause-coach-india", "menopause-coach-india.html"),
        ("/belly-fat-after-40", "belly-fat-after-40.html"),
        ("/nourisher", "nourisher.html"),
        ("/nourisher-training", "nourisher-training.html"),
        ("/nourisher-clarity", "nourisher-clarity.html"),
    ]

    urls = []
    for path, filename in public_pages:
        file_path = BASE_DIR / filename
        if not file_path.is_file():
            continue
        lastmod = __import__("datetime").datetime.fromtimestamp(
            file_path.stat().st_mtime, tz=__import__("datetime").timezone.utc
        ).date().isoformat()
        urls.append(
            f"  <url><loc>{SITE_URL}{path}</loc><lastmod>{lastmod}</lastmod></url>"
        )

    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(urls)
        + '\n</urlset>\n'
    )
    return Response(content=xml, media_type="application/xml")

@app.get("/robots.txt", include_in_schema=False)
async def robots():
    return Response(
        content=f"User-agent: *\nAllow: /\nSitemap: {SITE_URL}/sitemap.xml\n",
        media_type="text/plain",
    )

validate_required_settings()

templates = Jinja2Templates(
    directory=str(BASE_DIR / "templates")
)
set_templates(templates)
set_auth_templates(templates)
set_foundations_templates(templates)
app.mount(
    "/static",
    StaticFiles(directory=str(BASE_DIR / "static")),
    name="static"
)
@app.get("/transformation")
def foundations():
    return FileResponse(BASE_DIR / "transformation.html")

@app.get("/foundations")
def foundations():
    return FileResponse(BASE_DIR / "foundations.html")

@app.get("/foundations-application")
def foundations_application():
    return FileResponse(BASE_DIR / "foundations-application.html")

@app.get("/foundations-thank-you")
def foundations_thank_you():
    return FileResponse(BASE_DIR / "foundations-thank-you.html")


@app.get("/success-stories")
def success_stories():
    return FileResponse(BASE_DIR / "success-stories.html")


@app.get("/journal")
def journal():
    return FileResponse(BASE_DIR / "journal.html")


@app.get("/assessment")
def assessment():
    return FileResponse(BASE_DIR / "assessment.html")


@app.get("/results")
def results():
    return FileResponse(BASE_DIR / "results.html")

@app.get("/join-form")
def join_form():
    return FileResponse(BASE_DIR / "join-form.html")


@app.get("/transformation-interest")
def transformation_interest():
    return FileResponse(BASE_DIR / "transformation-interest.html")

@app.get("/transformation-interest-international")
def transformation_interest_international():
    return FileResponse(BASE_DIR / "transformation-interest-international.html")

@app.get("/join")
def join():
    return FileResponse(BASE_DIR / "join.html")


@app.get("/thank-you")
def thank_you():
    return FileResponse(BASE_DIR / "thank-you.html")

@app.get("/transformation-interest-thank-you")
def transformation_interest_thank_you():
    return FileResponse(BASE_DIR / "transformation-interest-thank-you.html")

@app.get("/welcome")
def welcome():
    return FileResponse(BASE_DIR / "welcome.html")

app.include_router(transformation_interest_router)

@app.middleware("http")
async def protect_coach_dashboard(request: Request, call_next):
    path = request.url.path
    if path in {"/dashboard", "/dashboard/"}:
        print(f"[Coach auth] dashboard session={dict(request.session)} cookie_present={bool(request.headers.get('cookie'))}")
        if not coach_is_logged_in(request):
            next_path = path
            response = RedirectResponse(f"/coach/login?next={next_path}", status_code=303)
            return response
    response = await call_next(request)
    if path in {"/dashboard", "/dashboard/"} and coach_is_logged_in(request):
        response.set_cookie(
            "ewlw_coach_auth",
            request.cookies.get("ewlw_coach_auth", ""),
            max_age=60 * 60 * 12,
            httponly=True,
            secure=False,
            samesite="lax",
            path="/",
        )
    return response

app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    https_only=False,
    same_site="lax",
    max_age=60 * 60 * 12,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5500",
        "http://127.0.0.1:5500"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
@app.on_event("startup")
def startup():
    create_database()

class SnapshotSubmission(BaseModel):
    name: str
    phone: str
    answers: dict[str, str]
    form_token: str
    website: str = ""

from fastapi.responses import FileResponse


@app.get("/")
def root():
    return FileResponse(BASE_DIR / "index.html")

@app.get("/health")
def health():
    return {"status": "healthy"}

@app.post("/snapshot")
def receive_snapshot(request: Request, submission: SnapshotSubmission):
    # Same invisible protection used by Transformation and Meet Sushma.
    if submission.website.strip():
        raise HTTPException(status_code=400, detail="Submission rejected.")

    if not _verify_form_token(submission.form_token, "assessment"):
        raise HTTPException(
            status_code=400,
            detail="Please refresh the assessment page and try again.",
        )

    # Generous enough for genuine retakes, but blocks automated flooding.
    ip = _client_ip(request)
    if not _rate_limit(f"assessment-ip:{ip}", limit=10, window_seconds=3600):
        raise HTTPException(
            status_code=429,
            detail="Too many assessments. Please try again later.",
        )

    result = calculate_score(submission.answers)

    submission_id = save_snapshot(
        name=submission.name,
        phone=submission.phone,
        answers=submission.answers,
        result=result,
    )
    add_lead_event(
    snapshot_id=submission_id,
    event_type="assessment_completed",
    title="Assessment completed",
    details="Completed the NourisHer assessment.",
    )
    send_assessment_notification(
        submission_id=submission_id,
        name=submission.name,
        phone=submission.phone,
        result=result,
    )

    print("Snapshot saved with ID:", submission_id)
    print("Calculated score:", result)
    return {
        "status": "saved",
        "submission_id": submission_id,
        "name": submission.name,
        "result": result,
    }

app.include_router(auth_router)
app.include_router(dashboard_router)
app.include_router(clients_router)
app.include_router(leads_router)
app.include_router(foundations_router)
app.include_router(foundations_member_router)
app.include_router(application_router)
app.include_router(webhook_router)
@app.get("/{page_name}")
def serve_html_page(page_name: str):
    # Allow both /transformation and /transformation.html
    clean_name = page_name.removesuffix(".html")

    # Basic safety check
    if not clean_name.replace("-", "").replace("_", "").isalnum():
        raise HTTPException(status_code=404, detail="Not Found")

    html_file = BASE_DIR / f"{clean_name}.html"

    if html_file.is_file():
        return FileResponse(html_file)

    raise HTTPException(status_code=404, detail="Not Found")
