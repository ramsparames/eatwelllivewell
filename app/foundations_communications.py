"""Minimal transactional communications for Foundations; no scheduled campaigns."""
import logging
from html import escape
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from email.utils import parseaddr
from urllib.parse import quote, urlsplit

import requests

from app.foundations_test_clock import LIVE_BRANCHES, test_mode_enabled

logger = logging.getLogger(__name__)

WELCOME_SUBJECT = "Welcome to NourisHer Foundations!"
EMAIL_STATUS_LABELS = {
    "sent": "Welcome email sent",
    "test_sent": "Test welcome email sent to configured test inbox",
    "suppressed": "Welcome email suppressed (test mode or sending disabled)",
    "failed": "Welcome email failed — review configuration and retry",
    "sending": "Welcome email sending",
    "unknown": "Previous welcome email outcome unknown",
}


def valid_address(value):
    value = str(value or "").strip()
    return bool(re.fullmatch(r"[^\s<>@,;]+@[^\s<>@,;]+\.[^\s<>@,;]+", value))


def sending_policy(environ=None):
    """Preview must never send to the applicant. Production requires opt-in."""
    env = os.environ if environ is None else environ
    if test_mode_enabled(env):
        target = env.get("FOUNDATIONS_TEST_EMAIL_TO", "").strip()
        return ("test", target) if valid_address(target) else ("suppressed", None)
    branch = env.get("RENDER_GIT_BRANCH", "").lower()
    # An incorrectly configured preview or test-mode flag must fail closed.
    if (env.get("FOUNDATIONS_TEST_MODE") == "1"
            or (branch and branch not in LIVE_BRANCHES)
            or env.get("APP_ENV", "").lower() in {"preview", "test", "development", "dev"}
            or env.get("FOUNDATIONS_MEMBER_EMAILS_ENABLED") != "1"):
        return "suppressed", None
    return "live", None


def portal_link(access_token, cohort_id, environ=None):
    env = os.environ if environ is None else environ
    base = (env.get("FOUNDATIONS_MEMBER_PORTAL_BASE_URL") or env.get("APP_BASE_URL") or "").strip().rstrip("/")
    parsed = urlsplit(base)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or parsed.path
            or any(ch.isspace() for ch in base) or not access_token):
        raise ValueError("Configure the HTTPS member portal base URL.")
    return f"{base}/foundations/member/{quote(str(access_token), safe='')}?cohort_id={int(cohort_id)}"


def first_name(name):
    first = " ".join(str(name or "").split()).split(" ", 1)[0]
    if not first:
        return "there"
    return first.title() if first.isupper() or first.islower() else first


def recovery_url(url):
    parsed = urlsplit(url)
    return f"{parsed.scheme}://{parsed.netloc}/foundations/login"


def member_email_html(body, url, button_label):
    """Keep the plain-text message as fallback; escape all personalised content."""
    paragraphs = []
    for paragraph in body.split("\n\n"):
        safe = escape(paragraph).replace("\n", "<br>")
        if url in paragraph:
            button = (f'<a href="{escape(url, quote=True)}" style="display:inline-block;background:#386047;'
                      f'color:white;padding:13px 22px;border-radius:8px;text-decoration:none;'
                      f'font-weight:bold">{escape(button_label)}</a>')
            safe = safe.replace(escape(url), button)
        recovery = recovery_url(url)
        safe = safe.replace(escape(recovery), f'<a href="{escape(recovery, quote=True)}" style="color:#386047">{escape(recovery)}</a>')
        paragraphs.append(f'<p style="margin:0 0 18px;line-height:1.65">{safe}</p>')
    return ('<div style="background:#f4f7f3;padding:20px 12px;font-family:Arial,sans-serif;color:#263028">'
            '<div style="max-width:560px;margin:auto;background:white;border:1px solid #dde7de;'
            'border-radius:16px;padding:28px"><div style="color:#386047;font-size:13px;'
            'font-weight:bold;border-bottom:1px solid #dde7de;padding-bottom:14px;margin-bottom:22px">'
            'NourisHer Foundations · Eat Well Live Well</div>' + "".join(paragraphs) + '</div></div>')


def welcome_text(name, start_date, url):
    return (
        f"Hi {first_name(name)},\n\n"
        "I'm so happy to have you join NourisHer Foundations.\n\n"
        "Over the next 16 weeks, we will work together on your nutrition, strength, sleep, stress "
        "and building healthy habits that work for you and your lifestyle.\n\n"
        "My aim is to help you feel stronger, healthier and more confident in taking care of yourself.\n\n"
        f"We officially begin on {start_date.strftime('%d %B %Y').lstrip('0')}.\n\n"
        "I've created your personal NourisHer space, where you will find everything you need throughout the programme.\n\n"
        f"Access your personal NourisHer portal:\n{url}\n\n"
        "Before we begin, please take a few minutes to complete your onboarding. "
        "This will help me understand you better and know how best to support you.\n\n"
        "Please keep your personal link private. If you ever lose it, you can request it again using your registered email at:\n"
        f"{recovery_url(url)}\n\n"
        "If you have any questions, simply reply to this email.\n\n"
        "I'm looking forward to getting to know you and working together over the next 16 weeks.\n\n"
        "Warmly,\nSushma\nNourisHer | Eat Well Live Well"
    )


def acknowledgement_text(name):
    return (
        f"Hi {first_name(name)},\n\n"
        "Thank you for applying to NourisHer Foundations. I've received your application and will be in touch "
        "with you about the next step.\n\n"
        "I'm looking forward to speaking with you.\n\n"
        "Warmly,\nSushma\nNourisHer | Eat Well Live Well"
    )


def send_personal_email(recipient, subject, body, request_key, environ=None, *, html_body=None):
    """A bounded Resend request; accepted is not proof of inbox delivery.

    No secrets, email addresses or portal URLs are logged. Test recipients
    are always overridden by the explicitly configured test inbox.
    """
    env = os.environ if environ is None else environ
    mode, target = sending_policy(env)
    if mode == "suppressed":
        return "suppressed", None
    sender = parseaddr(env.get("RESEND_FROM_EMAIL", ""))[1]
    reply_to = (env.get("FOUNDATIONS_REPLY_TO_EMAIL") or env.get("COACH_NOTIFICATION_EMAIL") or "").strip()
    to = target if mode == "test" else recipient
    key = env.get("RESEND_API_KEY", "")
    if not key or not all(valid_address(a) for a in (sender, reply_to, to)):
        return "failed", None
    if mode == "test":
        subject = "[TEST] " + subject
        body = "Test message from the isolated Foundations preview.\n\n" + body
    payload = {"from": f"Sushma | NourisHer <{sender}>", "to": [to], "reply_to": reply_to,
               "subject": subject, "text": body}
    if html_body:
        payload["html"] = ('<p>Test message from the isolated Foundations preview.</p>' if mode == "test" else "") + html_body
    try:
        response = requests.post("https://api.resend.com/emails", json=payload,
            headers={"Authorization": f"Bearer {key}", "Idempotency-Key": request_key},
            timeout=(3, 12))
        if not 200 <= response.status_code < 300:
            return "failed", None
        email_id = response.json().get("id")
        if not isinstance(email_id, str) or not email_id:
            return "failed", None
        return ("test_sent" if mode == "test" else "sent"), email_id
    except Exception:
        # The provider may have accepted a timed-out request. Retry with the
        # same idempotency key inside its 24-hour window.
        logger.warning("Foundations personal email request did not complete")
        return "failed", None


def _recent(at, seconds):
    return bool(at and datetime.now(timezone.utc) - at < timedelta(seconds=seconds))


def claim_welcome(application_id, cohort_id, manual=False, expected_attempt_id=0):
    """Claim one send in a committed transaction, before external I/O.

    A stale form cannot send twice. Failed/uncertain attempts reuse the
    provider key for up to 23 hours; an explicit resend after success uses a
    new key. No backfill or scheduled retries.
    """
    from app.database import get_connection
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""SELECT e.id AS enrollment_id, e.welcome_pending, a.name, a.email,
                       c.email AS client_email, co.start_date, p.access_token, p.enabled
                FROM foundations_enrollments e
                JOIN foundations_cohorts co ON co.id=e.cohort_id
                JOIN transformation_applications a ON a.id=e.application_id
                LEFT JOIN clients c ON c.id=e.client_id
                LEFT JOIN client_portal_access p ON p.client_id=e.client_id
                WHERE e.application_id=%s AND e.cohort_id=%s AND e.status='enrolled'
                  AND co.program='foundations' FOR UPDATE OF e""", (application_id, cohort_id))
        member = cur.fetchone()
        if not member or (not manual and not member["welcome_pending"]):
            return None
        enrollment_id = member["enrollment_id"]
        cur.execute("""SELECT id, status, request_key, started_at,
                           (SELECT MIN(a.started_at) FROM foundations_welcome_attempts a
                            WHERE a.enrollment_id=w.enrollment_id AND a.request_key=w.request_key) AS key_started_at
                    FROM foundations_welcome_attempts w
                    WHERE enrollment_id=%s ORDER BY id DESC LIMIT 1""", (enrollment_id,))
        last = cur.fetchone()
        if manual and expected_attempt_id != (last["id"] if last else 0):
            return None
        if last and last["status"] == "sending" and _recent(last["started_at"], 120):
            return None
        # A pending re-enrolment is a new welcome, not a retry of an old one.
        retry = bool(last and not member["welcome_pending"]
                     and last["status"] in {"failed", "sending", "unknown"}
                     and _recent(last["key_started_at"], 23 * 3600))
        if last and last["status"] == "sending":
            cur.execute("""UPDATE foundations_welcome_attempts SET status='unknown',finished_at=NOW()
                        WHERE id=%s AND status='sending'""", (last["id"],))
        request_key = last["request_key"] if retry else "foundations-welcome/" + secrets.token_urlsafe(24)
        cur.execute("""INSERT INTO foundations_welcome_attempts (enrollment_id, request_key)
                    VALUES (%s,%s) RETURNING id""", (enrollment_id, request_key))
        attempt_id = cur.fetchone()["id"]
        cur.execute("UPDATE foundations_enrollments SET welcome_pending=FALSE WHERE id=%s", (enrollment_id,))
        return dict(member, attempt_id=attempt_id, request_key=request_key)


def finish_welcome(application_id, attempt_id, status, provider_id):
    from app.database import get_connection
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""UPDATE foundations_welcome_attempts SET status=%s,provider_id=%s,finished_at=NOW()
                    WHERE id=%s AND status='sending' RETURNING id""", (status, provider_id, attempt_id))
        if cur.fetchone():
            cur.execute("""INSERT INTO lead_events (application_id,event_type,title,details)
                        VALUES (%s,'foundations_welcome_email',%s,%s)""",
                        (application_id, EMAIL_STATUS_LABELS[status],
                         "Provider acceptance does not confirm inbox delivery." if status == "sent" else ""))


def attempt_welcome(application_id, cohort_id, manual=False, expected_attempt_id=0):
    """Never roll back enrolment due to network failure."""
    claimed = claim_welcome(application_id, cohort_id, manual, expected_attempt_id)
    if not claimed:
        return None
    status, provider_id = "failed", None
    email = str(claimed["email"] or "").strip()
    client_email = str(claimed["client_email"] or "").strip()
    # Never send a credential to an address that differs from its client.
    if claimed["enabled"] and claimed["access_token"] and email and email.lower() == client_email.lower():
        if sending_policy()[0] == "suppressed":
            status = "suppressed"
        else:
            try:
                url = portal_link(claimed["access_token"], cohort_id)
                body = welcome_text(claimed["name"], claimed["start_date"], url)
                status, provider_id = send_personal_email(email, WELCOME_SUBJECT,
                    body, claimed["request_key"], html_body=member_email_html(body, url, "Open my Foundations portal"))
            except (ValueError, TypeError):
                status = "failed"
    finish_welcome(application_id, claimed["attempt_id"], status, provider_id)
    return status


def record_payment(application_id, cohort_id, payment_status):
    from app.database import get_connection
    if payment_status not in {"paid", "arranged"}:
        raise ValueError("Choose payment received or an agreed arrangement.")
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""UPDATE foundations_enrollments e SET payment_status=%s,payment_confirmed_at=NOW()
                    FROM foundations_cohorts co WHERE e.cohort_id=co.id AND co.program='foundations'
                    AND e.application_id=%s AND e.cohort_id=%s AND e.status='enrolled'
                    AND e.payment_status IS DISTINCT FROM %s RETURNING e.id""",
                    (payment_status, application_id, cohort_id, payment_status))
        if cur.fetchone():
            cur.execute("""INSERT INTO lead_events (application_id,event_type,title,details)
                        VALUES (%s,'foundations_payment','Foundations payment updated',%s)""",
                        (application_id, "Payment received" if payment_status == "paid" else "Agreed payment arrangement"))
            return True
        return False


def withdraw_membership(application_id, cohort_id):
    """Release exactly one seat, revoke that cohort only, retain all history."""
    from app.database import get_connection
    with get_connection() as conn, conn.cursor() as cur:
        # Same lock order as confirmation to serialize seat allocation/withdrawal.
        cur.execute("SELECT id FROM transformation_applications WHERE id=%s FOR NO KEY UPDATE", (application_id,))
        if not cur.fetchone():
            return False
        cur.execute("SELECT name FROM foundations_cohorts WHERE id=%s AND program='foundations' FOR UPDATE", (cohort_id,))
        cohort = cur.fetchone()
        if not cohort:
            return False
        cur.execute("""SELECT id FROM foundations_enrollments WHERE application_id=%s AND cohort_id=%s
                    AND status='enrolled' FOR UPDATE""", (application_id, cohort_id))
        member = cur.fetchone()
        if not member:
            return False
        cur.execute("""SELECT id FROM foundations_welcome_attempts WHERE enrollment_id=%s
                    AND status='sending' AND started_at > NOW() - INTERVAL '2 minutes' LIMIT 1""", (member["id"],))
        if cur.fetchone():
            raise ValueError("The welcome email is sending. Wait a moment before withdrawing.")
        cur.execute("""UPDATE foundations_enrollments SET status='withdrawn',withdrawn_at=NOW(),welcome_pending=FALSE
                    WHERE id=%s""", (member["id"],))
        cur.execute("""UPDATE transformation_applications a SET status='closed'
                    WHERE a.id=%s AND a.status='joined_foundations'
                    AND NOT EXISTS (SELECT 1 FROM foundations_enrollments e
                                    WHERE e.application_id=a.id AND e.status='enrolled')""", (application_id,))
        cur.execute("""INSERT INTO lead_events (application_id,event_type,title,details)
                    VALUES (%s,'foundations_withdrawn','Withdrew from Foundations',%s)""",
                    (application_id, cohort["name"] + " — seat released; records retained."))
        return True


def whatsapp_messages(cohort, week):
    """Copyable group texts only; never include a private member link."""
    if not cohort:
        return []
    start = cohort["start_date"].strftime("%d %b %Y")
    result = [("Welcome / programme start",
               f"Hi everyone! Welcome to NourisHer Foundations. We begin on {start}. "
               "Please complete your onboarding in your personal portal before we start. "
               "I'm looking forward to our journey together. — Sushma")]
    if week:
        from app.foundations_sessions import member_sessions
        number = week["week_number"]
        result.append(("New week announcement", f"Hi everyone! Week {number} is open in your NourisHer portal. "
                       "Take a few minutes to go through this week's learning and actions. — Sushma"))
        sessions = []
        for session in member_sessions(week):
            if session.get("date") and session.get("time"):
                sessions.append(f"{session['title']}: {session['date'].strftime('%a %d %b')}, "
                                f"{session['time'].strftime('%I:%M %p').lstrip('0')} IST")
        if sessions:
            result.append(("Session reminders", "Hi everyone! Here are our upcoming sessions:\n" +
                           "\n".join(sessions) + "\nYou can find the joining links in your own portal. — Sushma"))
    return result
