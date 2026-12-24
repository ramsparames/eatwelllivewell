"""Private member-link recovery. No public name-based bearer links."""
import hashlib
import hmac
import logging
import os
import secrets

from fastapi import APIRouter, BackgroundTasks, Form, Request
from fastapi.templating import Jinja2Templates

from app.foundations_communications import (
    first_name, member_email_html, portal_link, recovery_url, send_personal_email,
    sending_policy, valid_address,
)

router = APIRouter()
templates = Jinja2Templates(directory="templates")
logger = logging.getLogger(__name__)

# Limits apply to all requests, including unknown addresses, and persist across
# multiple workers/restarts. No raw addresses or IPs are stored in this table.
LIMIT_LOCK = 782160991
ADDRESS_PER_HOUR = 3
IP_PER_HOUR = 12
GLOBAL_PER_HOUR = 80
GLOBAL_PER_DAY = 300


def claim_recovery(email, ip):
    from app.database import get_connection
    secret = os.getenv("SESSION_SECRET")
    if not secret:
        return None
    address_key = hmac.new(secret.encode(), ("foundations-email:" + email).encode(), hashlib.sha256).hexdigest()
    ip_key = hmac.new(secret.encode(), ("foundations-ip:" + ip).encode(), hashlib.sha256).hexdigest()
    with get_connection() as conn, conn.cursor() as cur:
        # Serialize the count and insert; do not hold the lock for network I/O.
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (LIMIT_LOCK,))
        cur.execute("DELETE FROM foundations_access_requests WHERE requested_at < NOW() - INTERVAL '24 hours'")
        cur.execute("""SELECT
            COUNT(*) FILTER (WHERE address_key=%s AND requested_at >= NOW()-INTERVAL '1 hour') AS address_count,
            COUNT(*) FILTER (WHERE ip_key=%s AND requested_at >= NOW()-INTERVAL '1 hour') AS ip_count,
            COUNT(*) FILTER (WHERE requested_at >= NOW()-INTERVAL '1 hour') AS hour_count,
            COUNT(*) AS day_count FROM foundations_access_requests""", (address_key, ip_key))
        counts = cur.fetchone()
        if (counts["address_count"] >= ADDRESS_PER_HOUR or counts["ip_count"] >= IP_PER_HOUR
                or counts["hour_count"] >= GLOBAL_PER_HOUR or counts["day_count"] >= GLOBAL_PER_DAY):
            return None
        cur.execute("""INSERT INTO foundations_access_requests(address_key, ip_key) VALUES (%s,%s)""",
                    (address_key, ip_key))
        # Fail closed if the address identifies multiple client records. Match
        # both the client AND the application, and never include a withdrawn
        # or disabled cohort. Multiple eligible cohorts share the existing
        # client token; the newest is the default and the portal allows switching.
        cur.execute("""SELECT c.email, c.name, p.access_token, co.id AS cohort_id
            FROM clients c
            JOIN client_portal_access p ON p.client_id=c.id
            JOIN foundations_enrollments e ON e.client_id=c.id
            JOIN foundations_cohorts co ON co.id=e.cohort_id
            JOIN transformation_applications a ON a.id=e.application_id
            WHERE LOWER(BTRIM(c.email))=%s AND LOWER(BTRIM(a.email))=%s
              AND (SELECT COUNT(*) FROM clients other WHERE LOWER(BTRIM(other.email))=%s)=1
              AND e.status='enrolled' AND p.enabled=TRUE AND co.program='foundations'
              AND p.access_token IS NOT NULL AND p.access_token<>''
            ORDER BY co.start_date DESC, co.id DESC, e.id DESC LIMIT 1""", (email, email, email))
        return cur.fetchone()


def recover_member(email, ip):
    """Runs after the identical public response; no eligibility/timing oracle."""
    email = str(email or "").strip().lower()
    if len(email) > 254 or not valid_address(email) or sending_policy()[0] == "suppressed":
        return
    try:
        member = claim_recovery(email, ip)
        if not member or str(member["email"]).strip().lower() != email:
            return
        url = portal_link(member["access_token"], member["cohort_id"])
        body = (f"Hi {first_name(member['name'])},\n\n"
                "Here's your personal link to NourisHer Foundations.\n\n"
                f"{url}\n\n"
                "Please keep your link private. You can always request it again at:\n"
                f"{recovery_url(url)}\n\n"
                "If you didn't request this email, you can ignore it.\n\n"
                "Warmly,\nSushma\nNourisHer | Eat Well Live Well")
        send_personal_email(email, "Your NourisHer Foundations portal link", body,
                            "foundations-recovery/" + secrets.token_urlsafe(24),
                            html_body=member_email_html(body, url, "Open my Foundations portal"))
    except Exception:
        # No addresses, tokens, SQL exception details, or provider body in logs.
        logger.warning("Foundations access recovery did not complete")


def render_login(request, submitted=False):
    return templates.TemplateResponse(request=request, name="foundations/login.html", context={
        "request": request, "submitted": submitted,
        "csrf": request.session.get("foundations_login_csrf", ""),
    }, headers={
        "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
        "X-Robots-Tag": "noindex, nofollow", "X-Frame-Options": "DENY",
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
    })


@router.get("/foundations/login", include_in_schema=False)
def show_login(request: Request):
    request.session.setdefault("foundations_login_csrf", secrets.token_urlsafe(32))
    return render_login(request)


@router.post("/foundations/login", include_in_schema=False)
def submit_login(request: Request, background_tasks: BackgroundTasks, email: str = Form(""),
                 csrf: str = Form(""), website: str = Form("")):
    expected = request.session.get("foundations_login_csrf", "")
    if expected and len(csrf) <= 100 and hmac.compare_digest(expected.encode(), csrf.encode()) and not website:
        # Do not trust an arbitrary X-Forwarded-For header. Use the peer
        # supplied by the ASGI server and enforce address/global caps too.
        ip = request.client.host if request.client else "unknown"
        background_tasks.add_task(recover_member, email, ip)
    return render_login(request, submitted=True)
