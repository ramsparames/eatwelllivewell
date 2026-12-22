"""Lifecycle, cohort isolation and graduation render checks (no live database)."""
import unittest
import ast
from unittest.mock import MagicMock, patch
import sys
import asyncio
from datetime import date, timedelta
from jinja2 import Environment, FileSystemLoader, select_autoescape
from pathlib import Path
from types import SimpleNamespace

from app.foundations_cohorts import (cohort_status, graduation_available, validate_new_cohort, graduation_summary, choose_cohort, create_cohort, end_date, GRADUATION_QUESTIONS)

START = date(2027,1,18)
COHORT = {"id":1,"name":"January","start_date":START}
SECOND = {"id":2,"name":"May","start_date":date(2027,5,17)}

class LifecycleTest(unittest.TestCase):
    def test_end_date_is_inclusive(self):
        self.assertEqual(cohort_status(START, date(2027,1,17)), "Upcoming")
        self.assertEqual(cohort_status(START, date(2027,5,9)), "Active")
        self.assertEqual(cohort_status(START, date(2027,5,10)), "Completed")
        self.assertFalse(graduation_available(START,date(2027,5,2),True))
        self.assertTrue(graduation_available(START,date(2027,5,3),True))
        self.assertTrue(graduation_available(START,date(2027,5,10),False))

    def test_explicit_cohort_selection_does_not_fall_back(self):
        self.assertEqual(choose_cohort([COHORT,SECOND],"2"),SECOND)
        self.assertEqual(choose_cohort([COHORT,SECOND],None),COHORT)
        self.assertIsNone(choose_cohort([COHORT],"2"))
        self.assertIsNone(choose_cohort([COHORT],"bad"))

    def test_new_cohort_validation(self):
        self.assertEqual(validate_new_cohort(" May 2027 ","2027-05-17",10,date(2027,5,10)),
                         ("May 2027",date(2027,5,17),10))
        for name,start,capacity in [("", "2027-05-17",10),("May","2027-05-09",10),
                                     ("May","nonsense",10),("May","2027-05-17",0)]:
            with self.assertRaises(ValueError):
                validate_new_cohort(name,start,capacity,date(2027,5,10))

    def test_graduation_summary_does_not_count_future_data_or_invent_completion(self):
        week={"week_number":1}
        days=[dict(done=2,updates=2,due=2,future=False),dict(done=0,updates=1,due=2,future=False),
              dict(done=7,updates=7,due=7,future=True)]
        result=graduation_summary([(week,{"days":days},{"reflection":"A real reflection"})])
        self.assertEqual(result,dict(weeks_opened=1,days_logged=2,actions_completed=2,reflections=1))

    def test_member_portal_rejects_another_cohort(self):
        root=Path(__file__).resolve().parents[1]
        source=root/"app/database.py"
        node=next(n for n in ast.parse(source.read_text()).body if isinstance(n,ast.FunctionDef) and n.name=="get_foundations_member_by_client_token")
        memberships=[{"cohort_id":1,"enrollment_id":7},{"cohort_id":4,"enrollment_id":8}]
        ns={"get_foundations_members_by_client_token":lambda token: memberships if token=="valid" else [],"Any":object}
        exec(compile(ast.Module(body=[node],type_ignores=[]),str(source),"exec"),ns)
        lookup=ns[node.name]
        self.assertEqual(lookup("valid","4")["enrollment_id"],8)
        self.assertEqual(lookup("valid")["enrollment_id"],7)
        self.assertIsNone(lookup("valid","2"))
        self.assertIsNone(lookup("invalid","4"))

    def test_archived_member_write_guard_blocks_stale_requests(self):
        source=Path(__file__).resolve().parents[1]/"app/foundations_member.py"
        node=next(n for n in ast.parse(source.read_text()).body if isinstance(n,ast.FunctionDef) and n.name=="_archive_guard")
        class HTTPError(Exception):
            def __init__(self,status_code,detail): self.status_code=status_code
        ns=dict(today_ist=lambda: date(2027,5,10),end_date=end_date,HTTPException=HTTPError)
        exec(compile(ast.Module(body=[node],type_ignores=[]),str(source),"exec"),ns)
        with self.assertRaises(HTTPError) as e:
            ns[node.name]({"cohort_start_date":START})
        self.assertEqual(e.exception.status_code,403)
        ns[node.name]({"cohort_start_date":SECOND["start_date"]})

    def test_create_copies_configuration_not_personal_records(self):
        db=SimpleNamespace(get_connection=MagicMock())
        cur=db.get_connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
        cur.fetchone.side_effect=[{"id":1},{"n":16},{"id":2}]
        with patch.dict(sys.modules,{"app.database":db}):
            self.assertEqual(create_cohort("May",SECOND["start_date"],10,1),2)
        inserts=[call.args for call in cur.execute.call_args_list if "INSERT INTO" in call.args[0]]
        self.assertEqual(len(inserts),5)
        week_insert=next(c for c in inserts if "INSERT INTO foundations_weeks" in c[0])
        self.assertEqual(week_insert[1],(2,SECOND["start_date"],SECOND["start_date"],1))
        self.assertNotIn("session_url",week_insert[0])
        self.assertNotIn("published",week_insert[0])
        for sql,params in inserts:
            self.assertNotIn("foundations_enrollments",sql)
            self.assertNotIn("foundations_habit_logs",sql)
            self.assertNotIn("foundations_graduations",sql)
        self.assertEqual(inserts[-1][1],(2,1))

    def test_graduation_submission_is_bound_to_enrollment_and_week16(self):
        source=Path(__file__).resolve().parents[1]/"app/foundations_member.py"
        node=next(n for n in ast.parse(source.read_text()).body if isinstance(n,ast.AsyncFunctionDef) and n.name=="foundations_member_graduation")
        node.decorator_list=[]
        class HTTPError(Exception):
            def __init__(self,status_code,detail): self.status_code=status_code
        saved=[]
        async def form(): return {"proud":"I got stronger"}
        ns=dict(Request=object,HTTPException=HTTPError,
                _member_or_404=lambda token,req: {"enrollment_id":7,"cohort_id":1,"cohort_start_date":START},
                get_foundations_week=lambda *a: {"published":True},graduation_available=graduation_available,
                today_ist=lambda: date(2027,5,2),GRADUATION_QUESTIONS=GRADUATION_QUESTIONS,
                save_graduation_reflection=lambda e,answers:saved.append((e,answers)),
                _member_redirect=lambda *a:303)
        exec(compile(ast.Module(body=[node],type_ignores=[]),str(source),"exec"),ns)
        request=SimpleNamespace(form=form)
        with self.assertRaises(HTTPError) as e:
            asyncio.run(ns[node.name](request,"valid"))
        self.assertEqual(e.exception.status_code,403)
        self.assertEqual(saved,[])
        ns["today_ist"]=lambda:date(2027,5,10)
        self.assertEqual(asyncio.run(ns[node.name](request,"valid")),303)
        self.assertEqual(saved[0][0],7)
        self.assertEqual(saved[0][1]["proud"],"I got stronger")

    def test_graduation_template_has_member_control_and_personal_feedback(self):
        root=Path(__file__).resolve().parents[1]
        env=Environment(loader=FileSystemLoader(root/"templates"),autoescape=select_autoescape())
        html=env.get_template("foundations/_graduation.html").render(
            member={"name":"Ananya","cohort_start_date":START,"cohort_id":1},
            graduation={"reflection":{"proud":"I got stronger"},"coach_message":"A personal reply"},
            graduation_stats=dict(weeks_opened=16,days_logged=23,actions_completed=54,reflections=9),
            graduated=True,programme_end=date(2027,5,9),graduation_questions=[("proud","What are you proud of?")],
            request=SimpleNamespace(path_params=SimpleNamespace(access_token="test")),cohort_q="cohort_id=1&")
        self.assertIn("I got stronger",html)
        self.assertIn("A personal reply",html)
        self.assertIn("9 May 2027",html)
        self.assertIn("54",html)
        self.assertIn('name="proud"',html)
        self.assertIn("/graduation?cohort_id=1",html)

if __name__=="__main__":
    unittest.main()
