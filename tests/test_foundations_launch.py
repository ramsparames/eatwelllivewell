import ast
from datetime import date, time, timedelta
from pathlib import Path
import unittest
import secrets
from unittest.mock import Mock, MagicMock, patch
from types import SimpleNamespace
import asyncio
import sys
from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.foundations_sessions import (validate_sessions, member_sessions, safe_meeting_url,
    SESSION_KEYS, SESSION_SLOTS, has_session_schedule, copied_sessions, session_copy_options,
    session_copy_revision, validate_copied_sessions, save_sessions)

START, END = date(2027, 1, 18), date(2027, 1, 24)


class SessionsTest(unittest.TestCase):
    def test_three_independent_slots(self):
        data = validate_sessions({
            "group_session_date": "2027-01-18",
            "group_session_time": "18:00",
            "strength_session_date": "2027-01-20",
            "strength2_session_date": "2027-01-22",
            "strength2_session_url": "https://example.com/strength"
        }, START, END)
        self.assertEqual(data["group_session_date"], START)
        self.assertEqual(data["group_session_time"], time(18))
        self.assertEqual(data["strength2_session_date"], date(2027, 1, 22))
        rows = member_sessions(data)
        self.assertEqual([r["title"] for r in rows], ["Group coaching", "Strength session 1", "Strength session 2"])
        self.assertEqual(rows[2]["url"], "https://example.com/strength")

    def test_empty_and_invalid_fields(self):
        self.assertTrue(all(v is None for v in validate_sessions({}, START, END).values()))
        for field, value in [
            ("strength2_session_date", "2027-01-25"),
            ("strength2_session_time", "28:00"),
            ("group_session_url", "javascript:alert(1)"),
            ("group_session_url", "http://example.com"),
            ("group_session_url", "https://user:pass@example.com"),
        ]:
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                validate_sessions({field: value}, START, END)
        self.assertFalse(safe_meeting_url(None))
        self.assertIsNone(member_sessions({"group_session_url": "javascript:alert(1)"})[0]["url"])


class CopySessionsTest(unittest.TestCase):
    def setUp(self):
        self.source = dict(cohort_id=1, week_number=1, start_date=START, end_date=END,
                           **validate_sessions({
                               "group_session_title":"Group reflection",
                               "group_session_date":"2027-01-18", "group_session_time":"18:00",
                               "group_session_url":"https://example.org/group",
                               "strength_session_title":"Strength A",
                               "strength_session_date":"2027-01-20", "strength_session_time":"07:30",
                               "strength_session_url":"https://example.org/strength-a",
                               "strength2_session_title":"Strength B",
                               "strength2_session_date":"2027-01-22", "strength2_session_time":"07:45",
                               "strength2_session_url":"https://example.org/strength-b",
                           },START,END))
        self.target = dict(cohort_id=1, week_number=3, start_date=START+timedelta(weeks=2),
                           end_date=END+timedelta(weeks=2), **dict.fromkeys(SESSION_KEYS))
        self.form = {"copy_from":"1", "copy_revision":session_copy_revision(self.source,self.target),
                     "csrf":"valid", "group_session_title":"Tampered",
                     "group_session_date":"2027-02-03", "group_session_time":"19:30",
                     "group_session_url":"https://example.org/new"}

    def test_copy_retains_times_links_and_weekdays_for_all_three_slots(self):
        result=copied_sessions(self.source,self.target)
        for prefix, _ in SESSION_SLOTS:
            self.assertEqual(result[prefix+"_session_date"], self.source[prefix+"_session_date"]+timedelta(weeks=2))
            for field in ("title","time","url"):
                self.assertEqual(result[prefix+"_session_"+field],self.source[prefix+"_session_"+field])
        self.assertFalse(has_session_schedule(self.target))
        self.assertEqual(self.source["group_session_date"],START)

    def test_only_earlier_configured_same_cohort_weeks_are_offered(self):
        other=dict(self.source,cohort_id=2)
        later=dict(self.source,week_number=4)
        empty=dict(self.target,week_number=2)
        previous=dict(self.source,week_number=2)
        self.assertEqual(session_copy_options([self.source,other,later,empty,previous],self.target),[previous,self.source])
        for invalid in (other,later,empty,self.target):
            with self.assertRaises(ValueError): copied_sessions(invalid,self.target)

    def test_copied_names_are_server_controlled_but_scheduling_fields_editable(self):
        result=validate_copied_sessions(self.form,self.source,self.target)
        self.assertEqual(result["group_session_title"],"Group reflection")
        self.assertEqual(result["strength_session_title"],"Strength A")
        self.assertEqual(result["strength2_session_title"],"Strength B")
        self.assertEqual(result["group_session_date"],date(2027,2,3))
        self.assertEqual(result["group_session_time"],time(19,30))
        self.assertEqual(result["group_session_url"],"https://example.org/new")
        with self.assertRaises(ValueError):
            validate_copied_sessions(dict(self.form,group_session_date="2027-01-18"),self.source,self.target)
        with self.assertRaises(ValueError):
            validate_copied_sessions(dict(self.form,group_session_url="javascript:alert(1)"),self.source,self.target)
        unsafe=dict(self.source,group_session_url="http://bad.example")
        self.assertIsNone(copied_sessions(unsafe,self.target)["group_session_url"])

    def test_save_guards_session_fields_atomically_and_does_not_touch_other_data(self):
        db=SimpleNamespace(get_connection=MagicMock())
        cursor=db.get_connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
        cursor.rowcount=1
        with patch.dict(sys.modules,{"app.database":db}):
            self.assertTrue(save_sessions(1,3,copied_sessions(self.source,self.target),expected=self.target))
            sql,params=cursor.execute.call_args.args
            self.assertIn("WHERE cohort_id=%s AND week_number=%s",sql)
            self.assertEqual(sql.count("IS NOT DISTINCT FROM"),12)
            self.assertEqual(params[12:14],[1,3])
            self.assertEqual(params[14:],[None]*12)
            for forbidden in ("published","member_content","actions_enabled"):
                self.assertNotIn(forbidden,sql)
            cursor.rowcount=0
            self.assertFalse(save_sessions(1,3,copied_sessions(self.source,self.target),expected=self.target))

    def test_copy_route_rejects_stale_form_and_requires_replacement_confirmation(self):
        path=Path(__file__).resolve().parents[1]/"app/coach/foundations.py"
        node=next(n for n in ast.parse(path.read_text()).body if isinstance(n,ast.AsyncFunctionDef) and n.name=="foundations_manage_week")
        node.decorator_list=[]
        class HTTPError(Exception):
            def __init__(self,status_code,detail=""): self.status_code=status_code
        write=Mock(return_value=True)
        lookup=Mock(side_effect=lambda cid,week: {1:self.source,3:self.target}.get(week) if cid==1 else None)
        csrf_check=Mock()
        ns=dict(Request=object,Form=lambda x:x,HTTPException=HTTPError,
                coach_is_logged_in=lambda req:True,_active_cohort_or_409=lambda req:{"id":1},
                get_foundations_week=lookup,_check_cohort_csrf=csrf_check,
                session_copy_revision=session_copy_revision,has_session_schedule=has_session_schedule,
                validate_copied_sessions=validate_copied_sessions,validate_sessions=validate_sessions,
                save_sessions=write,_coach_redirect=lambda *a:303)
        exec(compile(ast.Module(body=[node],type_ignores=[]),str(path),"exec"),ns)
        def submit(form):
            async def data(): return form
            return asyncio.run(ns[node.name](SimpleNamespace(form=data),3))
        self.assertEqual(submit(self.form),303)
        self.assertEqual(write.call_args.args[:2],(1,3))
        self.assertEqual(write.call_args.args[2]["group_session_title"],"Group reflection")
        self.assertEqual(write.call_args.kwargs["expected"],self.target)
        csrf_check.assert_called_once()
        write.reset_mock()
        self.target["group_session_url"]="https://example.org/existing"
        with self.assertRaises(HTTPError) as e: submit(self.form)
        self.assertEqual(e.exception.status_code,409)
        new_form=dict(self.form,copy_revision=session_copy_revision(self.source,self.target))
        with self.assertRaises(HTTPError) as e: submit(new_form)
        self.assertEqual(e.exception.status_code,400)
        write.assert_not_called()
        self.assertEqual(submit(dict(new_form,replace_confirmed="yes")),303)
        self.assertTrue(all(c.args[0]==1 for c in lookup.call_args_list))
        with self.assertRaises(HTTPError) as e: submit(dict(new_form,copy_from="3"))
        self.assertEqual(e.exception.status_code,400)

    def test_copy_preview_renders_only_scheduling_inputs_and_cancel(self):
        from jinja2 import ChoiceLoader, DictLoader
        root=Path(__file__).resolve().parents[1]
        env=Environment(loader=ChoiceLoader([DictLoader({"coach/base.html":"{% block content %}{% endblock %}"}),
                        FileSystemLoader(root/"templates")]),autoescape=select_autoescape())
        target=dict(self.target,title="Week three",phase="Build",published=False)
        self.target["group_session_url"]="https://example.org/existing"
        html=env.get_template("coach/foundations_workspace.html").render(
            request=SimpleNamespace(query_params={}),cohort=dict(id=1,name="January"),cohorts=[],
            selected_week=target,weeks=[target],planning=True,section="Sessions",
            test_clock=SimpleNamespace(today=START,enabled=False),test_controls=None,
            completed=False,specs=[],resource="",session_slots=SESSION_SLOTS,
            session_copy_options=[self.source],session_copy_source=self.source,
            session_values=copied_sessions(self.source,target),session_copy_revision="hash",
            session_target_has_schedule=True,cohort_csrf="valid")
        self.assertIn("Copied from Week 1",html)
        self.assertIn("Group reflection",html)
        self.assertIn("Cancel copy",html)
        self.assertIn("Save copied sessions",html)
        self.assertIn('name="replace_confirmed"',html)
        self.assertNotIn('name="group_session_title"',html)
        self.assertIn('name="strength2_session_time" type="time" value="07:45"',html)
        self.assertIn('value="2027-02-05"',html)
        self.assertIn('name="group_session_url"',html)


class CapacityTest(unittest.TestCase):
    # Load only the SQL helper, avoiding database config/import at test time.
    # These tests assert decision branches, not PostgreSQL lock behavior.
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parents[1] / "app" / "database.py"
        tree = ast.parse(path.read_text())
        helpers = [n for n in tree.body if isinstance(n, ast.FunctionDef)
                   and n.name in {"_enroll_foundations", "_provision_foundations_client"}]
        ns = {"secrets": secrets}
        exec(compile(ast.Module(body=helpers, type_ignores=[]), str(path), "exec"), ns)
        cls.enroll = staticmethod(ns["_enroll_foundations"])

    def cursor(self, count, matches=(), profiles=()):
        cur = Mock()
        cur.fetchone.side_effect = lambda: {
            "cohort": {"id": 1, "capacity": 10, "start_date": START},
            "count": {"count": count},
            "application": {"name": "Ananya Test", "email": "ananya@example.com", "phone": "0000000000"},
            "new_client": {"id": 42},
        }[cur.phase]
        cur.fetchall.side_effect = lambda: list(matches if cur.phase == "matches" else profiles)

        def execute(sql, params=None):
            if "FOR UPDATE" in sql:
                cur.phase = "cohort"
            elif "JOIN transformation_applications incoming" in sql:
                cur.phase = "matches"
            elif "COUNT(*) AS count" in sql:
                cur.phase = "count"
            elif "FROM transformation_applications" in sql:
                cur.phase = "application"
            elif "FROM clients" in sql:
                cur.phase = "profiles"
            elif "INSERT INTO clients" in sql:
                cur.phase = "new_client"

        cur.execute.side_effect = execute
        return cur

    def statements(self, cur, fragment):
        return [call.args for call in cur.execute.call_args_list if fragment in call.args[0]]

    def test_tenth_member_allowed(self):
        cur = self.cursor(9)
        self.assertTrue(self.enroll(cur, 12, "January", "paid"))
        self.assertIn("FOR UPDATE", cur.execute.call_args_list[0].args[0])
        self.assertEqual(len(self.statements(cur, "INSERT INTO foundations_enrollments")), 1)

    def test_eleventh_member_blocked(self):
        cur = self.cursor(10)
        with self.assertRaisesRegex(ValueError, "full"):
            self.enroll(cur, 13, "January", "paid")
        self.assertFalse(any("INSERT" in call.args[0] for call in cur.execute.call_args_list))

    def test_new_enrollment_creates_client_and_portal_in_same_transaction(self):
        cur = self.cursor(0)
        self.assertTrue(self.enroll(cur, 12, "January", "paid"))
        client = self.statements(cur, "INSERT INTO clients")
        self.assertEqual(len(client), 1)
        self.assertIn("ananya@example.com", client[0][1])
        self.assertIn(START, client[0][1])
        lock=self.statements(cur, "pg_advisory_xact_lock")
        self.assertEqual(len(lock),1)
        self.assertEqual(lock[0][1],("ananya@example.com",))
        self.assertLess(next(i for i,c in enumerate(cur.execute.call_args_list) if "pg_advisory_xact_lock" in c.args[0]),
                        next(i for i,c in enumerate(cur.execute.call_args_list) if "INSERT INTO clients" in c.args[0]))
        portal = self.statements(cur, "INSERT INTO client_portal_access")
        self.assertEqual(len(portal), 1)
        self.assertEqual(portal[0][1][0], 42)
        enrollment = self.statements(cur, "INSERT INTO foundations_enrollments")
        self.assertIn(42, enrollment[0][1])

    def test_existing_unlinked_enrollment_repairs_at_capacity(self):
        cur = self.cursor(10, [{"application_id": 12, "status": "enrolled", "client_id": None}])
        self.assertTrue(self.enroll(cur, 12, "January", "paid"))
        self.assertEqual(len(self.statements(cur, "INSERT INTO clients")), 1)
        self.assertEqual(len(self.statements(cur, "INSERT INTO client_portal_access")), 1)
        self.assertFalse(self.statements(cur, "COUNT(*) AS count"))

    def test_existing_linked_enrollment_is_idempotent(self):
        cur = self.cursor(10, [{"application_id": 12, "status": "enrolled", "client_id": 99}])
        self.assertTrue(self.enroll(cur, 12, "January", "paid"))
        self.assertFalse(self.statements(cur, "INSERT INTO clients"))
        portal = self.statements(cur, "INSERT INTO client_portal_access")
        self.assertEqual(portal[0][1][0], 99)
        self.assertIn("ON CONFLICT (client_id) DO NOTHING", portal[0][0])
        self.assertFalse(self.statements(cur, "COUNT(*) AS count"))

    def test_reuses_unambiguous_existing_client(self):
        cur = self.cursor(0, profiles=[{"id": 77}])
        self.assertTrue(self.enroll(cur, 12, "January", "paid"))
        self.assertFalse(self.statements(cur, "INSERT INTO clients"))
        self.assertEqual(self.statements(cur, "INSERT INTO client_portal_access")[0][1][0], 77)

    def test_ambiguous_client_profiles_are_not_linked(self):
        cur = self.cursor(0, profiles=[{"id": 77}, {"id": 78}])
        with self.assertRaisesRegex(ValueError, "multiple client profiles"):
            self.enroll(cur, 12, "January", "paid")
        self.assertFalse(self.statements(cur, "INSERT INTO client_portal_access"))
        self.assertFalse(self.statements(cur, "INSERT INTO foundations_enrollments"))

    def test_duplicate_email_blocked(self):
        cur = self.cursor(8, [{"application_id": 11, "status": "enrolled", "client_id": 99}])
        with self.assertRaisesRegex(ValueError, "already enrolled"):
            self.enroll(cur, 12, "January", "paid")
        self.assertFalse(self.statements(cur, "INSERT INTO clients"))


if __name__ == "__main__":
    unittest.main()
