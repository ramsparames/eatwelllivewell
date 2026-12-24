"""Recovery and email presentation regression tests; no real email or database."""
import os
import sys
import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch
from pathlib import Path

from app import foundations_communications as communications

ROOT = Path(__file__).resolve().parents[1]
LIVE = dict(APP_ENV="production", RENDER_GIT_BRANCH="backend",
            FOUNDATIONS_MEMBER_EMAILS_ENABLED="1", APP_BASE_URL="https://portal.example.com",
            RESEND_API_KEY="fake", RESEND_FROM_EMAIL="coach@example.com",
            FOUNDATIONS_REPLY_TO_EMAIL="coach@example.com", SESSION_SECRET="fictional-test-secret")


class AccessTest(unittest.TestCase):
    def test_welcome_personalisation_and_recovery(self):
        self.assertEqual(communications.first_name("  ANANYA Test "), "Ananya")
        self.assertEqual(communications.first_name("McKay Test"), "McKay")
        url = communications.portal_link("private-token", 9, LIVE)
        body = communications.welcome_text("ANANYA Test", date(2027, 1, 18), url)
        self.assertIn("Hi Ananya,", body)
        self.assertIn("https://portal.example.com/foundations/login", body)
        html = communications.member_email_html(body, url, "Open my Foundations portal")
        self.assertIn('href="' + url + '"', html)
        self.assertIn("Open my Foundations portal", html)
        self.assertIn("https://portal.example.com/foundations/login", html)
        self.assertNotIn("<script>", communications.member_email_html("<script>\n" + url, url, "Open portal"))

    def test_html_transport_has_plain_fallback(self):
        with patch.object(communications.requests, "post", return_value=Mock(status_code=200, json=lambda: {"id": "fake"})) as post:
            result = communications.send_personal_email("member@example.com", "Welcome", "plain", "key", LIVE, html_body="<p>hello</p>")
            self.assertEqual(result, ("sent", "fake"))
            self.assertEqual(post.call_args.kwargs["json"]["text"], "plain")
            self.assertEqual(post.call_args.kwargs["json"]["html"], "<p>hello</p>")

    def test_recovery_feature_present(self):
        self.assertTrue((ROOT / "app/foundations_access.py").is_file())
        self.assertTrue((ROOT / "templates/foundations/login.html").is_file())
        self.assertIn("include_router(foundations_access_router)", (ROOT / "app/main.py").read_text())

    def test_recovery_only_sends_to_verified_enrolled_member(self):
        from app import foundations_access as access
        with patch.dict(os.environ, LIVE, clear=True), patch.object(access, "claim_recovery", return_value={"email": "member@example.com", "name": "Ananya Test", "access_token": "private-token", "cohort_id": 9}) as claim, patch.object(access, "send_personal_email") as send:
            access.recover_member(" Member@Example.com ", "192.0.2.1")
            claim.assert_called_once_with("member@example.com", "192.0.2.1")
            self.assertEqual(send.call_args.args[0], "member@example.com")
            self.assertIn("https://portal.example.com/foundations/member/private-token?cohort_id=9", send.call_args.args[2])
            claim.return_value = None
            send.reset_mock()
            access.recover_member("unknown@example.com", "192.0.2.1")
            send.assert_not_called()

    def test_recovery_suppressed_when_disabled_or_bad_address(self):
        from app import foundations_access as access
        for env, address in [(dict(LIVE, FOUNDATIONS_MEMBER_EMAILS_ENABLED="0"), "member@example.com"), (LIVE, "bad"), (dict(LIVE, RENDER_GIT_BRANCH="preview"), "member@example.com")]:
            with patch.dict(os.environ, env, clear=True), patch.object(access, "claim_recovery") as claim, patch.object(access, "send_personal_email") as send:
                access.recover_member(address, "192.0.2.1")
                claim.assert_not_called()
                send.assert_not_called()

    def test_database_claim_rate_limit_and_eligibility(self):
        from app import foundations_access as access
        conn = MagicMock()
        cur = conn.__enter__.return_value.cursor.return_value.__enter__.return_value
        with patch.dict(os.environ, LIVE, clear=True), patch.dict(sys.modules, {"app.database": SimpleNamespace(get_connection=lambda: conn)}):
            cur.fetchone.side_effect = [{"address_count": 3, "ip_count": 0, "hour_count": 3, "day_count": 3}]
            self.assertIsNone(access.claim_recovery("member@example.com", "192.0.2.1"))
            self.assertFalse(any("INSERT INTO" in call.args[0] for call in cur.execute.call_args_list))
            cur.reset_mock()
            member = dict(email="member@example.com", name="Ananya", access_token="private", cohort_id=9)
            cur.fetchone.side_effect = [{"address_count": 0, "ip_count": 0, "hour_count": 0, "day_count": 0}, member]
            self.assertEqual(access.claim_recovery("member@example.com", "192.0.2.1"), member)
            sql = "\n".join(call.args[0] for call in cur.execute.call_args_list)
            self.assertIn("pg_advisory_xact_lock", sql)
            self.assertIn("e.status='enrolled'", sql)
            self.assertIn("p.enabled=TRUE", sql)
            self.assertIn("co.program='foundations'", sql)
            self.assertIn("LOWER(BTRIM(a.email))", sql)
            self.assertIn("COUNT(*) FROM clients", sql)
            insert = next(call.args for call in cur.execute.call_args_list if "INSERT INTO" in call.args[0])
            self.assertNotIn("member@example.com", str(insert))
            self.assertNotIn("192.0.2.1", str(insert))

    def test_recovery_form_generic_and_csrf_protected(self):
        from app import foundations_access as access
        from fastapi import BackgroundTasks
        request = SimpleNamespace(session={}, client=SimpleNamespace(host="192.0.2.1"))
        with patch.object(access, "render_login", side_effect=lambda request, submitted=False: submitted):
            self.assertFalse(access.show_login(request))
            csrf = request.session["foundations_login_csrf"]
            for address in ["member@example.com", "unknown@example.com"]:
                tasks = BackgroundTasks()
                self.assertTrue(access.submit_login(request, tasks, address, csrf, ""))
                self.assertEqual(len(tasks.tasks), 1)
                request.session["foundations_login_csrf"] = csrf
            for token, trap in [("wrong", ""), (csrf, "bot")]:
                tasks = BackgroundTasks()
                self.assertTrue(access.submit_login(request, tasks, "member@example.com", token, trap))
                self.assertEqual(len(tasks.tasks), 0)

    def test_render_preview_cannot_initialize_against_unconfirmed_database(self):
        from app.foundations_test_clock import require_safe_preview_database
        for env in [
            dict(LIVE, RENDER_GIT_BRANCH="foundations-member-access"),
            dict(LIVE, RENDER_GIT_BRANCH="foundations-member-access", FOUNDATIONS_TEST_MODE="1",
                 DATABASE_URL="production", FOUNDATIONS_TEST_DATABASE_URL="test"),
        ]:
            with self.assertRaises(RuntimeError):
                require_safe_preview_database(env)
        require_safe_preview_database(LIVE)
        require_safe_preview_database(dict(RENDER_GIT_BRANCH="foundations-member-access",
            FOUNDATIONS_TEST_MODE="1", DATABASE_URL="test", FOUNDATIONS_TEST_DATABASE_URL="test"))

    def test_http_routes_render_identical_response_and_no_secrets(self):
        import re
        from fastapi import FastAPI, Request
        from fastapi.testclient import TestClient
        from app import foundations_access as access
        app = FastAPI()
        session = {}
        @app.middleware("http")
        async def session_stub(request: Request, call_next):
            request.scope["session"] = session
            return await call_next(request)
        app.include_router(access.router)
        with TestClient(app) as client, patch.object(access, "recover_member") as recover:
            page = client.get("/foundations/login")
            self.assertEqual(page.status_code, 200)
            self.assertEqual(page.headers["cache-control"], "no-store")
            self.assertEqual(page.headers["referrer-policy"], "no-referrer")
            csrf = re.search(r'name="csrf" value="([^"]+)', page.text).group(1)
            a = client.post("/foundations/login", data={"csrf": csrf, "email": "member@example.com"})
            b = client.post("/foundations/login", data={"csrf": csrf, "email": "unknown@example.com"})
            self.assertEqual(a.status_code, 200)
            self.assertEqual(a.text, b.text)
            self.assertNotIn("member@example.com", a.text)
            self.assertEqual(recover.call_count, 2)
