"""Exercise the actual dashboard lead endpoint and its template.

Use isolated mocks for database/booking functions so no member data, mail,
or live services are touched. The main router mount test catches shadowing
of this page by the legacy lead workspace.
"""
import ast
import hmac
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
import secrets
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock
from zoneinfo import ZoneInfo

from jinja2 import ChoiceLoader, DictLoader, Environment, FileSystemLoader, select_autoescape
from app.foundations_cohorts import enrolment_cohort_options, is_foundations_application
from test_foundations_confirm_enrolment import load_functions

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2027, 1, 17)


class FormParser(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.forms = {}
        self.current = None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form":
            assert self.current is None, "Nested form"
            self.current = attrs.get("action")
            self.forms[self.current] = []
        elif self.current and tag in {"input", "select", "button", "option"}:
            self.forms[self.current].append((tag, attrs))

    def handle_endtag(self, tag):
        if tag == "form":
            self.current = None


class LiveRouteRegistrationTest(TestCase):
    def test_main_mounts_live_details_and_only_dedicated_enrolment_router(self):
        main = ast.parse((ROOT / "app/main.py").read_text())
        imports = {alias.asname or alias.name: (node.module, alias.name)
                   for node in main.body if isinstance(node, ast.ImportFrom)
                   for alias in node.names}
        mounted = {node.value.args[0].id for node in main.body
                   if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
                   and isinstance(node.value.func, ast.Attribute)
                   and node.value.func.attr == "include_router"
                   and isinstance(node.value.args[0], ast.Name)}
        handlers = {}
        for name in mounted:
            module, router_name = imports.get(name, ("", ""))
            if module not in {"app.dashboard", "app.coach.leads", "app.coach.dashboard"}:
                continue
            source = ast.parse((ROOT / (module.replace(".", "/") + ".py")).read_text())
            for function in source.body:
                if not isinstance(function, ast.FunctionDef):
                    continue
                for dec in function.decorator_list:
                    if (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute)
                            and isinstance(dec.func.value, ast.Name) and dec.func.value.id == router_name
                            and dec.args and isinstance(dec.args[0], ast.Constant)):
                        handlers.setdefault((dec.func.attr, dec.args[0].value), []).append(
                            (module, function.name))
        self.assertEqual(handlers[("get", "/dashboard/leads")], [("app.dashboard", "dashboard")])
        self.assertEqual(handlers[("get", "/dashboard/leads/{lead_type}/{lead_id}")],
                         [("app.dashboard", "lead_profile")])
        self.assertEqual(handlers[("post", "/dashboard/leads/{lead_type}/{lead_id}/update")],
                         [("app.dashboard", "update_lead")])
        self.assertEqual(handlers[("post", "/dashboard/leads/application/{application_id}/confirm-foundations")],
                         [("app.coach.leads", "confirm_foundations_lead")])


class HTTPError(Exception):
    def __init__(self, status_code, detail=""):
        self.status_code = status_code
        self.detail = detail


def redirect(url, status_code):
    return SimpleNamespace(url=url, status_code=status_code)


class LiveLeadPageTest(TestCase):
    def setUp(self):
        self.application_id = 17
        self.path = "/dashboard/leads/application/17"
        self.confirm_path = self.path + "/confirm-foundations"
        self.update_path = self.path + "/update"
        self.cohort = dict(id=9, name="January 2027 test", start_date=date(2027, 1, 18),
                           capacity=10, enrolled_count=2)
        self.lead = dict(name="Fictional member", application_id=17, total_score=None,
                         application_data={"form_type": "foundations_application", "program": "Foundations"},
                         status="new", coach_notes="Original note", follow_up_date=TODAY)
        self.request = SimpleNamespace(authenticated=True, session={}, query_params={})
        self.membership = Mock(return_value=None)
        self.cohorts = Mock(return_value=[self.cohort])
        self.confirm_db = Mock(return_value=True)
        self.welcome = Mock(return_value="suppressed")
        self.update_db = Mock(return_value=True)
        self.profile_db = Mock(side_effect=lambda **kw: dict(self.lead))
        self.env = Environment(loader=ChoiceLoader([
            DictLoader({"coach/base.html": "{% block title %}{% endblock %}{% block content %}{% endblock %}"}),
            FileSystemLoader(ROOT / "templates")]), autoescape=select_autoescape())
        self.render = Mock(side_effect=lambda template, ctx: self.env.get_template(template).render(**ctx))
        namespace = dict(Request=object, HTTPException=HTTPError, RedirectResponse=redirect,
                         Form=lambda value: value, coach_is_logged_in=lambda req: req.authenticated,
                         secrets=secrets, hmac=hmac, clock_state=lambda: SimpleNamespace(today=TODAY),
                         list_cohorts=self.cohorts, application_cohort=self.membership,
                         is_foundations_application=is_foundations_application,
                         enrolment_cohort_options=enrolment_cohort_options,
                         confirm_foundations_enrolment=self.confirm_db,
                         attempt_welcome=self.welcome,
                         update_lead_crm=self.update_db)
        shared = load_functions(ROOT / "app/coach/leads.py",
                                {"lead_enrolment_context", "_enrolment_csrf", "_check_enrolment_csrf",
                                 "confirm_foundations_lead"}, namespace)
        self.confirm = shared["confirm_foundations_lead"]
        dashboard = load_functions(ROOT / "app/dashboard.py", {"lead_profile", "update_lead"},
                                   dict(shared, templates=SimpleNamespace(TemplateResponse=self.render),
                                        get_lead_profile=self.profile_db, get_lead_events=lambda **kw: [],
                                        os=SimpleNamespace(getenv=lambda key, default="": default),
                                        resolve_synamate_calendar_id=lambda **kw: None,
                                        datetime=datetime, timezone=timezone, timedelta=timedelta,
                                        ZoneInfo=ZoneInfo))
        self.profile = dashboard["lead_profile"]
        self.update = dashboard["update_lead"]

    def page(self, lead_type="application", lead_id=17):
        html = self.profile(self.request, lead_type, lead_id)
        self.assertEqual(self.render.call_args.args[0], "coach/lead.html")
        return html

    def test_actual_new_lead_page_confirms_and_displays_membership_after_redirect(self):
        html = self.page()
        self.assertIn("Foundations applicant", html)
        self.assertIn("Foundations enrolment", html)
        self.assertLess(html.index(">Confirm enrolment<"), html.index(">Lead status<"))
        self.assertNotIn('value="joined_foundations"', html)
        parsed = FormParser(html)
        self.assertEqual(set(parsed.forms), {self.confirm_path, self.update_path})
        fields = parsed.forms[self.confirm_path]
        csrf = next(a["value"] for tag, a in fields if tag == "input" and a.get("name") == "csrf")
        self.assertEqual(csrf, self.request.session["foundations_enrolment_csrf"])
        self.assertTrue(any(a.get("value") == "9" and "selected" in a for tag, a in fields if tag == "option"))
        self.assertFalse(any(a.get("name") == "cohort_id" for tag, a in parsed.forms[self.update_path]))

        self.assertIn('name="payment_status" required',html)
        response = self.confirm(self.request, self.application_id, 9, csrf, "paid")
        self.confirm_db.assert_called_once_with(self.application_id, 9, TODAY, "paid")
        self.welcome.assert_called_once_with(self.application_id, 9)
        self.assertEqual(response.url, self.path + "?enrolled=1")
        self.assertEqual(response.status_code, 303)
        # Simulate the database's successfully committed membership for the next GET.
        self.membership.return_value = dict(self.cohort, client_id=42, portal_exists=True, portal_enabled=True)
        self.lead["status"] = "joined_foundations"
        self.request.query_params = {"enrolled": "1"}
        html = self.page()
        self.assertIn("Foundations enrolment confirmed", html)
        self.assertIn("Open member workspace", html)
        self.assertIn('cohort_id=9&amp;member_id=42&amp;view=onboarding', html)
        self.assertNotIn(self.confirm_path, html)
        self.assertIn('value="joined_foundations" selected', html)
        self.assertEqual(self.cohorts.call_count, 1)

    def test_two_cohorts_full_and_completed_cohorts(self):
        self.cohorts.return_value = [self.cohort, dict(self.cohort, id=10)]
        html = self.page()
        self.assertIn('<option value="" selected disabled>Choose a cohort</option>', html)
        self.assertIn(">Confirm enrolment<", html)
        self.cohorts.return_value = [dict(self.cohort, enrolled_count=10)]
        html = self.page()
        self.assertIn('value="9" disabled', html)
        self.assertIn("No seats available", html)
        self.assertNotIn(">Confirm enrolment<", html)
        self.cohorts.return_value = [dict(self.cohort, start_date=TODAY - timedelta(days=112))]
        html = self.page()
        self.assertIn("No active or upcoming cohorts", html)
        self.assertNotIn(">Confirm enrolment<", html)

    def test_normal_crm_save_uses_live_handler_and_error_appears_in_live_template(self):
        self.lead["status"] = "joined_foundations"
        self.membership.return_value = dict(self.cohort, client_id=42, portal_exists=True, portal_enabled=True)
        response = self.update(self.request, "application", 17, "joined_foundations", "New note", "2027-01-21")
        self.assertEqual(response.url, self.path + "?saved=1")
        self.update_db.assert_called_once_with(lead_type="application", lead_id=17,
                                               status="joined_foundations", coach_notes="New note",
                                               follow_up_date="2027-01-21")
        self.confirm_db.assert_not_called()
        self.update_db.side_effect = ValueError("Use Confirm enrolment")
        response = self.update(self.request, "application", 17, "joined_foundations", "", "")
        self.assertEqual(response.url, self.path + "?save_failed=1")
        html = self.page()
        self.assertIn("Use Confirm enrolment Lead details were not saved.", html)
        self.assertNotIn("lead_update_error", self.request.session)

    def test_enrolment_conflict_shows_message_and_retains_new_status(self):
        self.page()
        self.confirm_db.side_effect = ValueError("Cohort is full.")
        response = self.confirm(self.request, 17, 9, self.request.session["foundations_enrolment_csrf"])
        self.assertEqual(response.url, self.path + "?enrolment_failed=1")
        html = self.page()
        self.assertIn("Cohort is full. No new enrolment was confirmed.", html)
        self.assertIn('value="new" selected', html)
        self.assertNotIn("foundations_enrolment_error", self.request.session)

    def test_unrelated_leads_and_existing_legacy_memberships(self):
        self.lead["application_data"] = {"program": "Transformation"}
        html = self.page()
        self.assertNotIn(self.confirm_path, html)
        self.assertNotIn('value="joined_foundations"', html)
        self.assertIn('value="joined_transformation"', html)
        self.lead["status"] = "joined_foundations"
        self.membership.return_value = dict(self.cohort, client_id=42, portal_exists=True, portal_enabled=False)
        html = self.page()
        self.assertIn("Portal access is disabled", html)
        self.assertNotIn(self.confirm_path, html)
        self.membership.return_value = dict(self.cohort, client_id=None, portal_exists=False, portal_enabled=False)
        html = self.page()
        self.assertIn("Complete enrolment setup", html)
        self.assertIn('name="cohort_id" value="9"', html)

    def test_linked_assessment_displays_and_saves_application_crm_fields(self):
        self.lead.update(application_status="contacted", application_coach_notes="Application note",
                         application_follow_up_date=date(2027, 1, 20))
        html = self.page("assessment", 4)
        self.assertIn('value="contacted" selected', html)
        self.assertIn("Application note", html)
        self.assertIn('value="2027-01-20"', html)
        self.assertIn(f'action="{self.update_path}"', html)
        self.assertNotIn('action="/dashboard/leads/assessment/4/update"', html)

    def test_unauthenticated_and_csrf_rejection(self):
        self.request.authenticated = False
        self.assertEqual(self.profile(self.request, "application", 17).url, "/coach/login")
        with self.assertRaises(HTTPError) as err:
            self.confirm(self.request, 17, 9, "")
        self.assertEqual(err.exception.status_code, 403)
        self.request.authenticated = True
        self.page()
        with self.assertRaises(HTTPError) as err:
            self.confirm(self.request, 17, 9, "wrong")
        self.assertEqual(err.exception.status_code, 403)
        self.confirm_db.assert_not_called()

    def test_live_member_operational_forms_and_status(self):
        self.lead["status"]="joined_foundations"
        self.membership.return_value=dict(self.cohort,client_id=42,portal_enabled=True,portal_exists=True,
                    payment_status="arranged",email_status="failed",email_attempt_id=20)
        html=self.page()
        self.assertIn("Payment · Arrangement agreed",html)
        self.assertIn("Failed — retry available",html)
        self.assertIn("Retry welcome email",html)
        parsed=FormParser(html)
        welcome_fields=parsed.forms[self.path+"/foundations-welcome"]
        self.assertTrue(any(a.get("name")=="expected_attempt_id" and a.get("value")=="20" for _,a in welcome_fields))
        self.assertIn(self.path+"/foundations-payment",parsed.forms)
        self.assertIn(self.path+"/foundations-withdraw",parsed.forms)
        self.assertNotIn(self.confirm_path,parsed.forms)
        self.membership.return_value["portal_enabled"]=False
        self.assertNotIn(self.path+"/foundations-welcome",FormParser(self.page()).forms)
