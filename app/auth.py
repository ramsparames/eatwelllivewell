import hashlib
import hmac
import time

from fastapi import APIRouter, Form, Request, Query
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.config import SESSION_SECRET,
from app.config import (
    COACH_PASSWORD_HASH,
    COACH_PASSWORD_SALT,
    COACH_USERNAME,
)


router = APIRouter()
COACH_COOKIE = "ewlw_coach_auth"

def _coach_cookie_value() -> str:
    payload = str(int(time.time()))
    signature = hmac.new(SESSION_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{signature}"

def _valid_coach_cookie(value: str | None) -> bool:
    if not value or "." not in value:
        return False
    payload, signature = value.split(".", 1)
    if not payload.isdigit():
        return False
    if int(time.time()) - int(payload) > 60 * 60 * 12:
        return False
    expected = hmac.new(SESSION_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature, expected)

templates: Jinja2Templates | None = None


def set_templates(template_engine: Jinja2Templates) -> None:
    global templates
    templates = template_engine


def verify_coach_password(password: str) -> bool:
    if not COACH_PASSWORD_HASH or not COACH_PASSWORD_SALT:
        return False

    calculated_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode(),
        bytes.fromhex(COACH_PASSWORD_SALT),
        600_000,
    ).hex()

    return hmac.compare_digest(
        calculated_hash,
        COACH_PASSWORD_HASH,
    )


def coach_is_logged_in(request: Request) -> bool:
    return request.session.get("coach_authenticated") is True or _valid_coach_cookie(request.cookies.get(COACH_COOKIE))


@router.get("/coach/login", response_class=HTMLResponse)
def coach_login_page(request: Request, next: str = "/dashboard"):
    if templates is None:
        raise RuntimeError("Templates are not configured")

    if coach_is_logged_in(request):
        safe_next = next if next.startswith("/") and not next.startswith("//") else "/dashboard"
        return RedirectResponse(
            safe_next,
            status_code=303,
        )

    return templates.TemplateResponse(
        "login.html",
        {
            "request": request,
            "error": None,
            "next": next,
        },
    )


@router.post("/coach/login", response_class=HTMLResponse)
def coach_login(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    next: str = Form("/dashboard"),
):
    if templates is None:
        raise RuntimeError("Templates are not configured")

    if (
        COACH_USERNAME
        and hmac.compare_digest(username, COACH_USERNAME)
        and verify_coach_password(password)
    ):
        request.session["coach_authenticated"] = True
        safe_next = next if next.startswith("/") and not next.startswith("//") else "/dashboard"
        response = RedirectResponse(safe_next, status_code=303)
        response.set_cookie(
            COACH_COOKIE,
            _coach_cookie_value(),
            max_age=60 * 60 * 12,
            httponly=True,
            secure=False,
            samesite="lax",
            path="/",
        )
        return response

    return templates.TemplateResponse(
        "login.html",
        {
            "request": request,
            "error": "The username or password is incorrect.",
            "next": next,
        },
        status_code=401,
    )


@router.get("/coach/logout")
def coach_logout(request: Request):
    request.session.clear()
    response = RedirectResponse("/coach/login", status_code=303)
    response.delete_cookie(COACH_COOKIE, path="/")
    return response
