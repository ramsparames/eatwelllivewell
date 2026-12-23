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

from app.foundations_cohorts import (cohort_status, graduation_available, validate_new_cohort, graduation_summary, graduation_habits, graduation_review_status, save_graduation_reflection, reopen_graduation_reflection, choose_cohort, create_cohort, end_date, GRADUATION_QUESTIONS)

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

    def test_overlapping_cohorts_have_independent_completion_dates(self):
        other_start=date(2027,3,15)
        actual=date(2026,12,23)
        for start in (START,other_start):
            self.assertEqual(validate_new_cohort("Another cohort",start.isoformat(),10,actual)[1],start)
        self.assertLess(other_start,end_date(START))
        shared=date(2027,4,5)
        self.assertEqual(cohort_status(START,shared),"Active")
        self.assertEqual(cohort_status(other_start,shared),"Active")
        self.assertEqual((shared-START).days//7+1,12)
        self.assertEqual((shared-other_start).days//7+1,4)
        self.assertEqual(cohort_status(START,date(2027,5,10)),"Completed")
        self.assertEqual(cohort_status(other_start,date(2027,5,10)),"Active")
        self.assertEqual(end_date(other_start),date(2027,7,4))

    def test_create_route_uses_real_calendar_not_simulated_graduation_date(self):
        source=Path(__file__).resolve().parents[1]/"app/coach/foundations.py"
        node=next(n for n in ast.parse(source.read_text()).body if isinstance(n,ast.FunctionDef) and n.name=="foundations_create_cohort")
        node.decorator_list=[]
        class HTTPError(Exception):
            def __init__(self,status_code,detail=""): self.status_code=status_code
        create=MagicMock(return_value=2)
        csrf_check=MagicMock()
        ns=dict(Request=object,Form=lambda x:x,HTTPException=HTTPError,
                coach_is_logged_in=lambda req:req.auth,_check_cohort_csrf=csrf_check,
                validate_new_cohort=validate_new_cohort,create_cohort=create,
                real_today=lambda:date(2026,12,23),today_ist=lambda:date(2027,5,10),
                _coach_redirect=lambda cohort:cohort["id"])
        exec(compile(ast.Module(body=[node],type_ignores=[]),str(source),"exec"),ns)
        create_route=ns[node.name]
        request=SimpleNamespace(auth=True)
        self.assertEqual(create_route(request,"March","2027-03-15",10,1,"csrf"),2)
        create.assert_called_once_with("March",date(2027,3,15),10,1)
        csrf_check.assert_called_once_with(request,"csrf")
        with self.assertRaises(HTTPError) as err:
            create_route(request,"Past","2026-12-22",10,1,"csrf")
        self.assertEqual(err.exception.status_code,400)
        request.auth=False
        with self.assertRaises(HTTPError) as err:
            create_route(request,"Another","2027-03-15",10,1,"csrf")
        self.assertEqual(err.exception.status_code,403)
        self.assertEqual(create.call_count,1)

    def test_creation_form_uses_actual_calendar_date_in_test_mode(self):
        root=Path(__file__).resolve().parents[1]
        env=Environment(loader=FileSystemLoader(root/"templates"),autoescape=select_autoescape())
        html=env.get_template("coach/_foundations_create_cohort.html").render(
            cohort=COHORT,cohorts=[COHORT],today=date(2027,5,10),
            cohort_creation_min=date(2026,12,23),cohort_csrf="test",
            test_clock=SimpleNamespace(enabled=True))
        self.assertIn('min="2026-12-23"',html)
        self.assertNotIn('min="2027-05-10"',html)
        self.assertIn("Cohorts can run at the same time",html)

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
            self.assertEqual(create_cohort("March",date(2027,3,15),10,1),2)
        inserts=[call.args for call in cur.execute.call_args_list if "INSERT INTO" in call.args[0]]
        self.assertEqual(len(inserts),5)
        week_insert=next(c for c in inserts if "INSERT INTO foundations_weeks" in c[0])
        self.assertEqual(week_insert[1],(2,date(2027,3,15),date(2027,3,15),1))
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
        async def form(): return {"proud":"I got stronger","intent":"submit","revision":"0"}
        ns=dict(Request=object,HTTPException=HTTPError,
                _member_or_404=lambda token,req: {"enrollment_id":7,"cohort_id":1,"cohort_start_date":START},
                get_foundations_week=lambda *a: {"published":True},graduation_available=graduation_available,
                today_ist=lambda: date(2027,5,2),GRADUATION_QUESTIONS=GRADUATION_QUESTIONS,
                save_graduation_reflection=lambda e,answers,submit,revision: saved.append((e,answers,submit,revision)) or True,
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
        self.assertEqual(saved[0][2:],(True,0))

    def test_stale_member_form_cannot_overwrite_submission(self):
        source=Path(__file__).resolve().parents[1]/"app/foundations_member.py"
        node=next(n for n in ast.parse(source.read_text()).body if isinstance(n,ast.AsyncFunctionDef) and n.name=="foundations_member_graduation")
        node.decorator_list=[]
        write=MagicMock(return_value=False)
        async def form(): return {"proud":"Old answer","intent":"draft","revision":"1"}
        ns=dict(Request=object,HTTPException=RuntimeError,
                _member_or_404=lambda token,req:{"enrollment_id":7,"cohort_id":1,"cohort_start_date":START},
                get_foundations_week=lambda *a:{"published":True},graduation_available=graduation_available,
                today_ist=lambda:date(2027,5,10),GRADUATION_QUESTIONS=GRADUATION_QUESTIONS,
                save_graduation_reflection=write,_member_redirect=lambda *a:a[-1])
        exec(compile(ast.Module(body=[node],type_ignores=[]),str(source),"exec"),ns)
        self.assertEqual(asyncio.run(ns[node.name](SimpleNamespace(form=form),"valid")),"&conflict=1")
        write.assert_called_once()
        self.assertEqual(write.call_args.args[0],7)
        self.assertEqual(write.call_args.args[2:],(False,1))
        async def old_form(): return {"proud":"Old answer"}
        self.assertEqual(asyncio.run(ns[node.name](SimpleNamespace(form=old_form),"valid")),"&conflict=1")
        self.assertEqual(write.call_count,1)

    def test_coach_reopen_checks_auth_membership_csrf_and_cohort_date(self):
        source=Path(__file__).resolve().parents[1]/"app/coach/foundations.py"
        tree=ast.parse(source.read_text())
        functions=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in
                   {"checked_member","_check_cohort_csrf","foundations_graduation_reopen"}]
        for n in functions: n.decorator_list=[]
        class HTTPError(Exception):
            def __init__(self,status_code,detail=""): self.status_code=status_code
        import hmac
        write=MagicMock(return_value=True)
        members=[dict(client_id=9,enrollment_status="enrolled",enrollment_id=77)]
        ns=dict(Request=object,Form=lambda x:x,HTTPException=HTTPError,hmac=hmac,
                coach_is_logged_in=lambda req:req.auth,_get_cohort=lambda req:COHORT,
                get_foundations_cohort_members=lambda cid:members if cid==1 else [],
                get_foundations_week=lambda *a:{"published":True},
                graduation_available=graduation_available,today_ist=lambda:date(2027,5,10),
                reopen_graduation_reflection=write,_coach_redirect=lambda *a:303)
        exec(compile(ast.Module(body=functions,type_ignores=[]),str(source),"exec"),ns)
        reopen=ns["foundations_graduation_reopen"]
        req=SimpleNamespace(auth=True,session={"foundations_cohort_csrf":"secret"})
        for auth,client,csrf,code in [(False,9,"secret",403),(True,10,"secret",404),(True,9,"wrong",403)]:
            req.auth=auth
            with self.assertRaises(HTTPError) as err: reopen(req,client,1,csrf)
            self.assertEqual(err.exception.status_code,code)
        write.assert_not_called()
        self.assertEqual(reopen(req,9,1,"secret"),303)
        write.assert_called_once_with(77,1)
        ns["today_ist"]=lambda:date(2027,5,2)
        with self.assertRaises(HTTPError) as err: reopen(req,9,1,"secret")
        self.assertEqual(err.exception.status_code,409)
        self.assertEqual(write.call_count,1)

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
        self.assertIn('value="draft"',html)
        self.assertIn('value="submit"',html)
        html=env.get_template("foundations/_graduation.html").render(
            member={"name":"Ananya","cohort_start_date":START},
            graduation={"reflection":{"proud":"I got stronger"}, "submitted_at":START, "coach_message":"A personal reply"},
            graduation_stats={}, graduated=True, programme_end=date(2027,5,9),
            graduation_questions=[("proud","What are you proud of?")],
            request=SimpleNamespace(path_params=SimpleNamespace(access_token="test")))
        self.assertIn("Read only",html)
        self.assertIn("I got stronger",html)
        self.assertNotIn("<textarea",html)
        self.assertNotIn('name="intent"',html)

    def test_graduation_habit_summary_tracks_elapsed_and_unique_actions(self):
        def week(number, daily, weekly, once):
            days=[dict(date=START+timedelta(days=(number-1)*7+i)) for i in range(7)]
            return (dict(week_number=number),dict(days=days,daily=daily,weekly=weekly,once=once),None)
        def action(id,body,states,target=1):
            return dict(id=id,body=body,day_states=states,target=target)
        progress=[
            week(1,[action(1,"Breakfast",["done","not done"]+["no log"]*5)],
                [action(2,"Strength",["done","done"]+["no log"]*5,2)],
                [action(3,"Make a plan",["done"]+["no log"]*6)]),
            week(2,[action(1,"Breakfast",["done","no log"]+["future"]*5)],
                [action(2,"Strength",["done","no log"]+["future"]*5,3)],
                [action(3,"Make a plan",["no log"]*2+["future"]*5)]),
        ]
        result=graduation_habits(progress)
        daily=result["daily"][0]
        self.assertEqual((daily["done"],daily["not_done"],daily["no_log"]),(2,1,6))
        weekly=result["weekly"][0]
        self.assertEqual((weekly["done"],weekly["weeks_met"],weekly["finished_weeks"],weekly["target"]),(3,1,1,2))
        self.assertEqual(weekly["ongoing"],[dict(week=2,done=1,target=3)])
        self.assertEqual(len(result["once"]),1)
        self.assertTrue(result["once"][0]["completed"])
        self.assertEqual(result["once"][0]["last_done"],START)
        self.assertEqual(graduation_habits([]),dict(daily=[],weekly=[],once=[]))

    def test_full_journey_uses_actual_summarize_and_renders_all_categories(self):
        source=Path(__file__).resolve().parents[1]/"app/foundations_habits.py"
        node=next(n for n in ast.parse(source.read_text()).body if isinstance(n,ast.FunctionDef) and n.name=="summarize")
        ns=dict(timedelta=timedelta)
        exec(compile(ast.Module(body=[node],type_ignores=[]),str(source),"exec"),ns)
        records=[dict(curriculum_id=1,action_date=START,completed=True),
                 dict(curriculum_id=1,action_date=START+timedelta(days=1),completed=False),
                 dict(curriculum_id=2,action_date=START+timedelta(days=2),completed=True),
                 dict(curriculum_id=3,action_date=START+timedelta(days=3),completed=True)]
        progress=[]
        for i in range(16):
            start=START+timedelta(weeks=i)
            week=dict(week_number=i+1,start_date=start,end_date=start+timedelta(days=6))
            specs=[dict(id=1,body="Breakfast",frequency="daily",target=1),
                   dict(id=2,body="Strength",frequency="weekly",target=2),
                   dict(id=3,body="Baseline",frequency="once",target=1)]
            progress.append((week,ns["summarize"](specs,week,records,end_date(START)+timedelta(days=1)),None))
        result=graduation_habits(progress)
        self.assertEqual(result["daily"][0]["done"],1)
        self.assertEqual(result["daily"][0]["no_log"],110)
        self.assertEqual(result["daily"][0]["week_label"],"1–16")
        self.assertEqual(result["weekly"][0]["finished_weeks"],16)
        self.assertEqual(result["weekly"][0]["target"],32)
        self.assertEqual(result["once"][0]["last_done"],START+timedelta(days=3))
        self.assertEqual(len(result["once"]),1)
        root=Path(__file__).resolve().parents[1]
        env=Environment(loader=FileSystemLoader(root/"templates"),autoescape=select_autoescape())
        html=env.get_template("foundations/_graduation_habits.html").render(
            graduation_habits=result,graduation_goal="My personal goal")
        for text in ["1 of 112 days completed","110 no log","Weekly target reached in 0 of 16",
                     "32 planned completions","Recorded on 21 Jan 2027","My personal goal"]:
            self.assertIn(text,html)

    def test_changed_personal_habit_keeps_distinct_instructions(self):
        days=[dict(date=START)]
        def summary(body):
            return dict(days=days,daily=[dict(id=1,body=body,day_states=["done"],target=1)],weekly=[],once=[])
        result=graduation_habits([(dict(week_number=1),summary("Old goal"),None),
                                  (dict(week_number=2),summary("New goal"),None)])
        self.assertEqual([row["body"] for row in result["daily"]],["Old goal","New goal"])

    def test_submission_and_reopen_use_atomic_revision_and_enrollment_guards(self):
        db=SimpleNamespace(get_connection=MagicMock())
        cur=db.get_connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
        with patch.dict(sys.modules,{"app.database":db}):
            cur.fetchone.return_value={"enrollment_id":7}
            self.assertTrue(save_graduation_reflection(7,{"proud":"Progress"},False,0))
            sql,params=cur.execute.call_args.args
            self.assertIn("g.submitted_at IS NULL AND g.reflection_revision=%s",sql)
            self.assertEqual(params[-4:],(False,0,7,0))
            cur.fetchone.return_value=None
            self.assertFalse(save_graduation_reflection(7,{"proud":"Stale"},True,0))
            cur.fetchone.return_value={"enrollment_id":7}
            self.assertTrue(reopen_graduation_reflection(7,1))
            sql,params=cur.execute.call_args.args
            self.assertIn("enrollment_id=%s AND submitted_at IS NOT NULL AND reflection_revision=%s",sql)
            self.assertNotIn("coach_message",sql)
            self.assertEqual(params,(7,1))

    def test_new_submission_flags_old_review(self):
        self.assertEqual(graduation_review_status({}),"Review pending")
        self.assertEqual(graduation_review_status(dict(coach_message="Well done",reviewed_at=START,submitted_at=START+timedelta(days=1))),"Review update needed")
        self.assertEqual(graduation_review_status(dict(coach_message="Well done",reviewed_at=START,submitted_at=START)),"Review sent")

if __name__=="__main__":
    unittest.main()
