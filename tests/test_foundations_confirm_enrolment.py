"""One-click coach enrolment: routing, template and transactional SQL decisions."""
import ast
from datetime import date, datetime, timedelta, timezone
import hmac
import secrets
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, Mock

from jinja2 import ChoiceLoader, DictLoader, Environment, FileSystemLoader, select_autoescape

from app.foundations_cohorts import enrolment_cohort_options, is_foundations_application

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2027, 1, 17)
START = date(2027, 1, 18)
FOUNDATIONS = {"form_type": "foundations_application", "program": "Foundations"}
COHORT = dict(id=9, name="January test", start_date=START, capacity=10, enrolled_count=9)


def load_functions(path, names, ns):
    nodes = [n for n in ast.parse(path.read_text()).body
             if isinstance(n, ast.FunctionDef) and n.name in names]
    for node in nodes:
        node.decorator_list = []
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), "exec"), ns)
    return ns


class EnrolmentOptionsTest(TestCase):
    def test_only_foundations_applications_and_available_seats(self):
        self.assertTrue(is_foundations_application(FOUNDATIONS))
        self.assertTrue(is_foundations_application('{"program":" foundations "}'))
        for invalid in (None, "not json", [], {"program":"Transformation"}, {"form_type":"event_lead"}):
            self.assertFalse(is_foundations_application(invalid))
        full = dict(COHORT, id=10, enrolled_count=10)
        unlimited = dict(COHORT, id=11, capacity=None, enrolled_count=30, start_date=date(2027,1,15))
        ended = dict(COHORT, id=12, start_date=TODAY-timedelta(days=112))
        options = enrolment_cohort_options([COHORT, full, unlimited, ended], TODAY)
        self.assertEqual([c["id"] for c in options], [9,10,11])
        self.assertEqual([c["can_enrol"] for c in options], [True,False,True])
        self.assertEqual([c["seats_remaining"] for c in options], [1,0,None])
        self.assertEqual([c["lifecycle"] for c in options], ["Upcoming","Upcoming","Active"])


class AtomicConfirmationTest(TestCase):
    def setUp(self):
        self.connection = MagicMock()
        self.cursor = self.connection.__enter__.return_value.cursor.return_value.__enter__.return_value
        self.enroll = Mock(return_value=True)
        self.follow_up = date(2027,1,20)
        self.ns = load_functions(ROOT/"app/database.py", {"confirm_foundations_enrolment","update_lead_crm"},
                                 dict(date=date, timedelta=timedelta, get_connection=lambda:self.connection,
                                      _enroll_foundations=self.enroll, is_foundations_application=is_foundations_application))
        self.confirm = self.ns["confirm_foundations_enrolment"]

    def arrange(self, status="new", data=FOUNDATIONS, assigned=None, target=COHORT):
        self.cursor.reset_mock()
        self.enroll.reset_mock()
        self.enroll.side_effect = None
        self.cursor.fetchone.side_effect = [
            dict(status=status, coach_notes="Keep this note", follow_up_date=self.follow_up),
            dict(application_data=data), assigned, target,
        ]

    def sql(self, fragment):
        return [c.args for c in self.cursor.execute.call_args_list if fragment in c.args[0]]

    def test_confirm_locks_application_allocates_and_records_once_preserving_crm(self):
        self.arrange()
        self.assertTrue(self.confirm(17,9,TODAY,"paid"))
        self.assertIn("FOR NO KEY UPDATE",self.cursor.execute.call_args_list[0].args[0])
        self.enroll.assert_called_once_with(self.cursor,17,"January test","paid")
        update = self.sql("UPDATE transformation_applications")
        self.assertEqual(update[0][1],("joined_foundations",None,"2027-01-20",17))
        self.assertIn("COALESCE(%s, coach_notes)",update[0][0])
        event = self.sql("INSERT INTO lead_events")
        self.assertEqual(len(event),1)
        self.assertEqual(event[0][1][:4],(None,17,"joined_foundations","Joined Foundations"))
        self.assertIn("Cohort: January test",event[0][1][4])
        self.arrange(status="joined_foundations",assigned=COHORT)
        self.assertTrue(self.confirm(17,9,TODAY,"paid"))
        self.assertEqual(self.sql("INSERT INTO lead_events"),[])

    def test_legacy_joined_stage_without_member_records_new_confirmation(self):
        self.arrange(status="joined_foundations")
        self.assertTrue(self.confirm(17,9,TODAY,"paid"))
        self.assertEqual(len(self.sql("INSERT INTO lead_events")),1)

    def test_rejects_wrong_cohort_closed_cohort_and_nonfoundations_without_status_update(self):
        for assigned,target,data,match in [
            (dict(COHORT,id=10),COHORT,FOUNDATIONS,"already enrolled in another cohort"),
            (None,dict(COHORT,start_date=TODAY-timedelta(days=112)),FOUNDATIONS,"has ended"),
            (None,None,FOUNDATIONS,"not found"),
            (None,COHORT,{"program":"Transformation"},"Only Foundations"),
        ]:
            with self.subTest(match=match):
                self.arrange(assigned=assigned,target=target,data=data)
                with self.assertRaisesRegex(ValueError,match):
                    self.confirm(17,9,TODAY,"paid")
                self.enroll.assert_not_called()
                self.assertFalse(self.sql("UPDATE transformation_applications"))
                self.assertFalse(self.sql("INSERT INTO lead_events"))

    def test_full_or_duplicate_rejection_leaves_crm_unchanged(self):
        for msg in ("Foundations cohort is full", "This email is already enrolled"):
            self.arrange()
            self.enroll.side_effect=ValueError(msg)
            with self.assertRaisesRegex(ValueError,msg):
                self.confirm(17,9,TODAY,"paid")
            self.assertFalse(self.sql("UPDATE transformation_applications"))
            self.assertFalse(self.sql("INSERT INTO lead_events"))
            self.assertIs(self.connection.__exit__.call_args.args[0],ValueError)

    def test_ordinary_save_on_joined_stage_never_reopens_enrolment(self):
        for lead_type, table in (("application", "transformation_applications"),
                                 ("assessment", "snapshot_submissions")):
            with self.subTest(lead_type=lead_type):
                self.arrange(status="joined_foundations", data={})
                self.cursor.fetchone.side_effect = [
                    dict(status="joined_foundations", coach_notes="Old", follow_up_date=self.follow_up)
                ]
                self.assertTrue(self.ns["update_lead_crm"](
                    lead_type, 17, "joined_foundations", "New note", "2027-01-21"))
                self.assertEqual(self.sql("UPDATE " + table)[0][1],
                                 ("joined_foundations", "New note", "2027-01-21", 17))
                self.assertFalse(self.sql("foundations_enrollments"))
                self.enroll.assert_not_called()
                events = self.sql("INSERT INTO lead_events")
                self.assertEqual([e[1][2] for e in events], ["coach_note", "follow_up"])

    def test_ordinary_save_cannot_create_membership_even_with_cohort_id(self):
        self.arrange(status="new")
        with self.assertRaisesRegex(ValueError, "Use Confirm enrolment"):
            self.ns["update_lead_crm"]("application", 17, "joined_foundations", None, None, 9, TODAY)
        self.enroll.assert_not_called()
        self.assertFalse(self.sql("UPDATE transformation_applications"))
        self.assertFalse(self.sql("foundations_enrollments"))

    def test_existing_legacy_membership_can_be_repaired_explicitly(self):
        self.arrange(status="joined_foundations", data={}, assigned=COHORT)
        self.assertTrue(self.confirm(17, 9, TODAY))
        self.enroll.assert_called_once_with(self.cursor, 17, "January test", "")
        self.assertFalse(self.sql("INSERT INTO lead_events"))

    def test_new_enrolment_requires_payment_decision(self):
        self.arrange()
        with self.assertRaisesRegex(ValueError,"Confirm payment"):
            self.confirm(17,9,TODAY,"")
        self.enroll.assert_not_called()
        self.assertFalse(self.sql("UPDATE transformation_applications"))
        self.arrange()
        self.assertTrue(self.confirm(17,9,TODAY,"arranged"))

    def test_missing_application_or_cohort(self):
        self.cursor.fetchone.side_effect=[None]
        self.assertFalse(self.confirm(17,9,TODAY,"paid"))
        self.enroll.assert_not_called()
        with self.assertRaises(ValueError): self.confirm(17,0,TODAY)


class ConfirmRouteTest(TestCase):
    def setUp(self):
        class HTTPError(Exception):
            def __init__(self,status_code,detail=""):
                self.status_code=status_code
        self.HTTPError=HTTPError
        self.confirm=Mock(return_value=True)
        self.ns=load_functions(ROOT/"app/coach/leads.py",{"_enrolment_csrf","_check_enrolment_csrf","confirm_foundations_lead","update_lead"},
            dict(Request=object,Form=lambda x:x,HTTPException=HTTPError,
                 coach_is_logged_in=lambda req:req.auth, hmac=hmac, secrets=secrets,
                 confirm_foundations_enrolment=self.confirm,attempt_welcome=Mock(),clock_state=lambda:SimpleNamespace(today=TODAY),
                 RedirectResponse=lambda url,status_code:SimpleNamespace(url=url,status_code=status_code)))
        self.update = Mock(return_value=True)
        self.ns["update_lead_crm"] = self.update
        self.request=SimpleNamespace(auth=True,session={})
        self.csrf=self.ns["_enrolment_csrf"](self.request)
        self.route=self.ns["confirm_foundations_lead"]

    def test_confirm_route_checks_csrf_and_auth_then_redirects_to_application(self):
        self.request.auth=False
        with self.assertRaises(self.HTTPError) as err:
            self.route(self.request,17,9,self.csrf)
        self.assertEqual(err.exception.status_code,403)
        self.request.auth=True
        for invalid in ("wrong","", "é"):
            with self.assertRaises(self.HTTPError) as err:
                self.route(self.request,17,9,invalid)
            self.assertEqual(err.exception.status_code,403)
        self.confirm.assert_not_called()
        response=self.route(self.request,17,9,self.csrf)
        self.confirm.assert_called_once_with(17,9,TODAY,"")
        self.assertEqual(response.status_code,303)
        self.assertEqual(response.url,"/dashboard/leads/application/17?enrolled=1")

    def test_regular_save_does_not_require_enrolment_csrf_or_call_confirmation(self):
        self.request.session.clear()
        response=self.ns["update_lead"](self.request,"application",17,"joined_foundations","New note","2027-01-21")
        self.assertEqual(response.url,"/dashboard/leads/application/17?saved=1")
        self.update.assert_called_once_with(lead_type="application", lead_id=17,
            status="joined_foundations", coach_notes="New note", follow_up_date="2027-01-21")
        self.confirm.assert_not_called()

    def test_regular_save_conflict_shows_inline_error(self):
        self.update.side_effect=ValueError("Use Confirm enrolment")
        response=self.ns["update_lead"](self.request,"application",17,"joined_foundations","","")
        self.assertEqual(response.url,"/dashboard/leads/application/17?save_failed=1")
        self.assertEqual(self.request.session["lead_update_error"],
                         {"lead_type":"application","lead_id":17,"message":"Use Confirm enrolment"})

    def test_conflict_returns_actionable_error_to_same_lead(self):
        self.confirm.side_effect=ValueError("Foundations cohort is full.")
        response=self.route(self.request,17,9,self.csrf)
        self.assertEqual(response.status_code,303)
        self.assertEqual(response.url,"/dashboard/leads/application/17?enrolment_failed=1")
        self.assertEqual(self.request.session["foundations_enrolment_error"],
                         {"application_id":17,"message":"Foundations cohort is full."})
        self.confirm.side_effect=None
        self.confirm.return_value=False
        with self.assertRaises(self.HTTPError) as err:
            self.route(self.request,18,9,self.csrf)
        self.assertEqual(err.exception.status_code,404)


class LeadWorkspaceContextTest(TestCase):
    def test_lead_workspace_uses_actual_application_and_programme_date(self):
        lead=dict(name="Fictional member", application_id=17, application_data=FOUNDATIONS,
                  status="new")
        cohorts=Mock(return_value=[COHORT,dict(COHORT,id=12,start_date=TODAY-timedelta(days=112))])
        membership=Mock(return_value=None)
        ns=load_functions(ROOT/"app/coach/leads.py",{"lead_workspace","_enrolment_csrf","_lead_stage_label","lead_enrolment_context"},
            dict(Request=object, coach_is_logged_in=lambda r:True, get_lead_profile=lambda **kw:lead,
                 get_lead_events=lambda **kw:[],datetime=datetime,timezone=timezone,
                 timedelta=timedelta,_format_assessment_answers=lambda x:[],
                 clock_state=lambda:SimpleNamespace(today=TODAY),list_cohorts=cohorts,
                 application_cohort=membership,is_foundations_application=is_foundations_application,
                 enrolment_cohort_options=enrolment_cohort_options,secrets=secrets,
                 templates=SimpleNamespace(TemplateResponse=lambda template,context:context)))
        request=SimpleNamespace(query_params={"enrolment_failed":"1"},
                                session={"foundations_enrolment_error":{"application_id":17,"message":"Cohort is full"}})
        context=ns["lead_workspace"](request,"application",17)
        self.assertTrue(context["is_foundations"])
        self.assertEqual(context["foundations_application_id"],17)
        self.assertEqual([c["id"] for c in context["available_cohorts"]],[9])
        self.assertEqual(context["enrolment_error"],"Cohort is full")
        self.assertNotIn("foundations_enrolment_error",request.session)
        membership.assert_called_once_with(17)
        self.assertTrue(context["enrolment_csrf"])
        lead["status"]="joined_foundations"
        membership.return_value=dict(COHORT,client_id=42,portal_enabled=True,portal_exists=True)
        request.query_params={"enrolled":"1"}
        context=ns["lead_workspace"](request,"application",17)
        self.assertTrue(context["enrolment_confirmed"])
        self.assertEqual(context["available_cohorts"],[])
        self.assertEqual(cohorts.call_count,1)
        lead["application_data"]={}
        context=ns["lead_workspace"](request,"application",17)
        self.assertTrue(context["is_foundations"])
        self.assertEqual(context["assigned_cohort"]["id"],9)
        self.assertEqual(context["available_cohorts"],[])
        membership.return_value=None
        request.session["lead_update_error"]={"lead_type":"application","lead_id":17,"message":"Please confirm"}
        context=ns["lead_workspace"](request,"application",17)
        self.assertFalse(context["is_foundations"])
        self.assertEqual(context["lead_update_error"],"Please confirm")
        self.assertNotIn("lead_update_error",request.session)


class EnrolmentTemplateTest(TestCase):
    def render(self, **kw):
        env=Environment(loader=ChoiceLoader([DictLoader({
            "coach/base.html":"{% block content %}{% endblock %}{% block scripts %}{% endblock %}",
            "coach/components/ui.html":"""{% macro tab_button(a,b,c=false) %}{{ b }}{% endmacro %}
            {% macro panel_header(a,b) %}{{ b }}{% endmacro %}
            {% macro empty_state(a,b) %}{{ a }}{% endmacro %}""",
        }),FileSystemLoader(ROOT/"templates")]),autoescape=select_autoescape())
        context=dict(lead=dict(name="Fictional member",application_data=FOUNDATIONS,total_score=None),
                     lead_type="application",lead_id=17,effective_status="new",stage_label="New",
                     effective_notes="Keep this note",effective_follow_up=self.follow_up,
                     is_foundations=True,foundations_application_id=17,assigned_cohort=None,
                     available_cohorts=enrolment_cohort_options([COHORT,dict(COHORT,id=10,enrolled_count=10)],TODAY),
                     enrolment_csrf="test",events=[],timeline_groups={},saved=False)
        context.update(kw)
        return env.get_template("coach/lead_workspace.html").render(**context)

    follow_up=date(2027,1,20)

    def test_one_available_cohort_preselected_full_disabled_and_stage_not_required(self):
        html=self.render()
        self.assertIn("Confirm enrolment",html)
        self.assertIn('/dashboard/leads/application/17/confirm-foundations',html)
        self.assertIn('value="9" selected',html)
        self.assertIn('value="10" disabled',html)
        self.assertIn("1 seat left",html)
        self.assertIn('name="csrf" value="test"',html)
        self.assertNotIn('value="joined_foundations"',html)
        self.assertIn("It does not collect payment",html)

    def test_multiple_available_cohorts_require_explicit_selection(self):
        html=self.render(available_cohorts=enrolment_cohort_options([COHORT,dict(COHORT,id=12)],TODAY))
        self.assertIn('<option value="" selected disabled>',html)
        self.assertNotIn('value="9" selected',html)
        self.assertNotIn('value="12" selected',html)

    def test_full_or_no_cohorts_and_unrelated_leads(self):
        for options in ([],enrolment_cohort_options([dict(COHORT,enrolled_count=10)],TODAY)):
            self.assertNotIn(">Confirm enrolment<",self.render(available_cohorts=options))
        self.assertNotIn("/confirm-foundations",self.render(is_foundations=False,lead=dict(name="Other",application_data={},total_score=None)))

    def test_enrolled_state_opens_member_workspace_without_second_confirmation(self):
        assigned=dict(COHORT,client_id=42,portal_enabled=True,portal_exists=True)
        html=self.render(assigned_cohort=assigned, effective_status="joined_foundations",
                         enrolment_confirmed=True)
        self.assertIn("Foundations enrolment confirmed",html)
        self.assertIn('cohort_id=9&amp;member_id=42&amp;view=onboarding',html)
        self.assertNotIn("/confirm-foundations",html)
        repair=self.render(assigned_cohort=dict(assigned,client_id=None,portal_exists=False,portal_enabled=False),
                           effective_status="joined_foundations")
        self.assertIn("Complete enrolment setup",repair)
        self.assertIn('name="cohort_id" value="9"',repair)
        disabled=self.render(assigned_cohort=dict(assigned,portal_enabled=False),effective_status="joined_foundations")
        self.assertIn("Portal access is disabled",disabled)
        self.assertNotIn("/confirm-foundations",disabled)

    def test_old_joined_stage_without_enrolment_is_clearly_marked(self):
        html=self.render(effective_status="joined_foundations")
        self.assertIn("no confirmed cohort enrolment",html)
        self.assertIn("Confirm enrolment",html)
        self.assertIn('value="joined_foundations" selected',html)
        self.assertNotIn('name="foundations_cohort_id"',html)
        self.assertNotIn('name="enrolment_csrf"',html)
        unknown=self.render(effective_status="joined_foundations",is_foundations=False)
        self.assertIn("no confirmed cohort enrolment",unknown)
        self.assertNotIn("/confirm-foundations",unknown)

    def test_linked_assessment_saves_to_application_whose_status_is_displayed(self):
        html=self.render(lead_type="assessment",lead_id=4,foundations_application_id=17)
        self.assertIn('action="/dashboard/leads/application/17/update"',html)
        self.assertNotIn('action="/dashboard/leads/assessment/4/update"',html)
