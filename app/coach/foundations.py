from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.auth import coach_is_logged_in
from app.database import get_foundations_cohort, get_foundations_cohort_members

router = APIRouter()
templates: Jinja2Templates | None = None


def set_templates(template_engine: Jinja2Templates) -> None:
    global templates
    templates = template_engine


@router.get("/dashboard/foundations", response_class=HTMLResponse)
def foundations_cohort(request: Request):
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

    return templates.TemplateResponse(
        "coach/foundations_cohort.html",
        {
            "request": request,
            "active_nav": "foundations",
            "cohort": cohort,
            "members": members,
        },
    )
