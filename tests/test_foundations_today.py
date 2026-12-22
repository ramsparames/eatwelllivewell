"""Render checks for the member workspace (no database needed)."""
from datetime import date, time, timedelta
from pathlib import Path
from types import SimpleNamespace
import unittest
import ast
from unittest.mock import MagicMock
from jinja2 import Environment, FileSystemLoader, select_autoescape
from app.foundations_progress import progress_overview
from app.foundations_cohorts import end_date, graduation_available, graduation_summary, graduation_habits, GRADUATION_QUESTIONS

ROOT = Path(__file__).resolve().parents[1]
WEEK = dict(week_number=1, phase="Build", title="Where am I now?",
            start_date=date(2027, 1, 18), end_date=date(2027, 1, 24),
            published=True, member_content="Learning content belongs here.")
SESSIONS = [
    dict(title=label, date=WEEK["start_date"] + timedelta(days=day),
         time=time(18), url="https://example.org/meeting")
    for label, day in [("Group coaching", 0), ("Strength session 1", 2), ("Strength session 2", 4)]
]
ACTION = dict(id=1, body="Build a protein-rich breakfast", count=0, target=1,
              today_done=False, week_count=0, day_states=["no log"]*7)
ACTIVITY = dict(daily=[ACTION], weekly=[], once=[], done=0, total=1, days=[])


def render(tab="this-week", today=date(2027, 1, 18), week=WEEK, reflection=None, progress=None, requested_week=None, all_weeks=None, **kwargs):
    env = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape())
    return env.get_template("foundations/member_portal.html").render(
        member=dict(name="Test member"), tz_label="IST", tab=tab,
        current_week=week, selected_week=week, weeks=all_weeks or ([week] if week else []),
        sessions=SESSIONS, activity=ACTIVITY, today=today, reflection=reflection,
        request=SimpleNamespace(path_params=SimpleNamespace(access_token="test"),
                                query_params={}), history=progress_overview(progress or [], requested_week, all_weeks or ([week] if week else [])), **kwargs)


class TodayRenderTest(unittest.TestCase):
    def test_today_has_actions_sessions_reflection_not_learning_card(self):
        html = render()
        for term in ["Your actions", "This week&#39;s sessions", "Strength session 2",
                     "Weekly reflection", "Save reflection", "protein-rich breakfast"]:
            # Static template text is not HTML-escaped.
            self.assertIn(term.replace("&#39;", "'"), html)
        self.assertNotIn("Learning content belongs here", html)
        self.assertNotIn("View this week's learning", html)
        self.assertIn('name="return_tab" value="this-week"', html)

    def test_today_date_in_every_member_tab(self):
        day = date(2027, 1, 19)
        for tab in ("this-week", "learn", "community", "private", "history"):
            html = render(tab=tab, today=day)
            self.assertIn('class="programme-today"', html)
            self.assertIn('<time datetime="2027-01-19">Tuesday, 19 January 2027</time>', html)
        html = render(today=day, test_clock=SimpleNamespace(enabled=True, simulated=day, today=day))
        self.assertIn("Simulated today", html)

    def test_published_future_week_shows_reflection_availability(self):
        html = render(today=date(2026, 12, 19))
        self.assertIn("Your reflection opens on 18 January 2027", html)
        self.assertIn("Preview only", html)
        self.assertNotIn("Save reflection", html)
        self.assertIn('value="true" disabled', html)

    def test_learn_keeps_learning(self):
        self.assertIn("Learning content belongs here", render(tab="learn"))

    def test_unpublished_or_missing_week(self):
        self.assertIn("Your week is not open yet", render(week=dict(WEEK, published=False)))
        self.assertIn("Your programme is being prepared", render(week=None))

    def test_saved_reflection_and_coach_response(self):
        html = render(reflection=dict(reflection="I am learning", coach_comment="Well done"))
        self.assertIn("I am learning", html)
        self.assertIn("Well done", html)

    def test_test_clock_banner_and_action_date(self):
        html = render(test_clock=SimpleNamespace(enabled=True, simulated=date(2027, 1, 18), today=date(2027, 1, 18)))
        self.assertIn("Test environment", html)
        self.assertIn("Simulated programme date", html)
        self.assertIn('name="action_date" value="2027-01-18"', html)
        self.assertNotIn("Test environment", render())

    def test_progress_card_shows_week_range_and_each_calendar_date(self):
        summary = dict(ACTIVITY, days=[
            dict(date=WEEK["start_date"] + timedelta(days=i), due=1, done=0, future=i>0)
            for i in range(7)])
        html = render(tab="history", progress=[(WEEK, summary, None)])
        self.assertIn('class="progress-week-dates">18 Jan – 24 Jan 2027', html)
        self.assertIn('<time datetime="2027-01-18">18 Jan</time>', html)
        self.assertIn('<time datetime="2027-01-24">24 Jan</time>', html)

    def test_progress_distinguishes_no_log_future_and_explicit_zero(self):
        summary = dict(ACTIVITY, days=[
            dict(date=WEEK["start_date"] + timedelta(days=i), due=1,
                 done=int(i==0), updates=int(i<2), future=i>=3)
            for i in range(7)])
        history = progress_overview([(WEEK, summary, None)], None)
        self.assertEqual((history["days_logged"], history["completed"]), (2, 1))
        html = render(tab="history", progress=[(WEEK, summary, None)])
        for label in ["1/1", "0/1", "No log", "Upcoming"]:
            self.assertIn(label, html)

    def test_progress_selects_one_week_and_preserves_reflection_and_commitments(self):
        second = dict(WEEK, week_number=2, title="My next step",
                      start_date=date(2027,1,25), end_date=date(2027,1,31))
        summary = dict(ACTIVITY, daily=[dict(ACTION, week_count=1)],
                       once=[dict(ACTION, body="Set a personal goal", count=1)],
                       weekly=[dict(ACTION, body="Strength practice", count=1,target=2)])
        progress = [(WEEK, summary, dict(reflection="First reflection",coach_comment="First reply")),
                    (second, summary, dict(reflection="Second reflection",coach_comment="Second reply"))]
        html = render(tab="history", progress=progress, all_weeks=[WEEK,second])
        self.assertIn("Second reflection", html)
        self.assertNotIn("First reflection", html)
        self.assertIn("Second reply", html)
        self.assertIn("Set a personal goal", html)
        self.assertIn("Strength practice", html)
        self.assertIn("1 day completed", html)
        self.assertEqual(html.count('href="?tab=week&week=2"'), 1)
        older = render(tab="history", progress=progress, requested_week="1", all_weeks=[WEEK,second])
        self.assertIn("First reply", older)
        self.assertNotIn("Second reflection", older)
        self.assertEqual(progress_overview(progress, "99")["selected"][0], second)

    def test_progress_individual_habits_have_dated_accessible_states(self):
        days = [dict(date=WEEK["start_date"] + timedelta(days=i), due=2,
                     done=int(i==0), updates=2 if i<2 else 0, future=i>=3)
                for i in range(7)]
        first = dict(ACTION, week_count=1, day_states=["done", "not done", "no log"]+["future"]*4)
        second = dict(ACTION, id=2, body="Personal movement goal", week_count=0,
                      day_states=["not done", "not done", "no log"]+["future"]*4)
        summary = dict(ACTIVITY, daily=[first, second], days=days)
        html = render(tab="history", progress=[(WEEK, summary, None)])
        for expected in ['aria-label="18 Jan: Completed"', 'aria-label="19 Jan: Not completed"',
                         'aria-label="20 Jan: No log"', 'aria-label="21 Jan: Upcoming"']:
            self.assertIn(expected, html)
        self.assertIn("Personal movement goal", html)
        self.assertEqual(html.count('aria-label="18 Jan: Completed"'), 1)
        self.assertIn('aria-label="18 Jan: Not completed"', html)
        self.assertIn("1 of 3 days", html)
        self.assertIn("No reflection submitted yet.", html)

    def test_overview_shows_all_four_phases_without_future_week_details(self):
        phases = ["Build", "Practise", "Adapt", "Own"]
        weeks = [dict(WEEK, week_number=i+1, phase=phases[i//4],
                      start_date=WEEK["start_date"]+timedelta(weeks=i),
                      end_date=WEEK["end_date"]+timedelta(weeks=i),
                      published=i==0, title="Future confidential teaching" if i else WEEK["title"])
                 for i in range(16)]
        html = render(tab="history", all_weeks=weeks, progress=[(weeks[0], ACTIVITY, None)])
        for phase in phases:
            self.assertIn(phase, html)
        self.assertIn("Week 1", html)
        self.assertIn("of 16", html)
        self.assertIn("Weeks 13–16", html)
        self.assertNotIn("Future confidential teaching", html)
        self.assertNotIn('href="?tab=week&week=2"', html)

    def test_progress_before_start(self):
        self.assertIn("Your progress will appear once the programme begins", render(tab="history"))

    def test_history_route_uses_only_member_records_for_started_published_weeks(self):
        source = ROOT / "app/foundations_member.py"
        node = next(n for n in ast.parse(source.read_text()).body
                    if isinstance(n, ast.FunctionDef) and n.name == "foundations_member_portal")
        node.decorator_list = []
        future = dict(WEEK, week_number=2, start_date=date(2027,1,25), end_date=date(2027,1,31))
        hidden = dict(WEEK, week_number=3, published=False)
        member = dict(cohort_id=9, client_id=42, enrollment_id=6, cohort_start_date=WEEK["start_date"])
        logs = MagicMock(return_value=["member records"])
        dashboard = MagicMock(return_value=ACTIVITY)
        reflection = MagicMock(return_value=dict(reflection="Private reflection"))
        other_read = MagicMock(side_effect=AssertionError("Unneeded history query"))
        ns = dict(Request=object, _member_or_404=lambda token, request: member,
                  get_foundations_members_by_client_token=lambda token: [member],
                  end_date=end_date, graduation_available=graduation_available,
                  graduation_summary=graduation_summary, graduation_habits=graduation_habits, GRADUATION_QUESTIONS=GRADUATION_QUESTIONS,
                  get_foundations_weeks=lambda cid: [WEEK, future, hidden],
                  get_onboarding=lambda *a: {}, clock_state=lambda: SimpleNamespace(today=WEEK["start_date"]),
                  active_week=lambda *a: WEEK, logs=logs, dashboard=dashboard,
                  get_foundations_reflection=reflection, get_foundations_curriculum=other_read,
                  get_foundations_action_state=other_read, progress_overview=progress_overview,
                  show_onboarding_home=lambda *a: False, member_sessions=lambda *a: [],
                  templates=SimpleNamespace(TemplateResponse=lambda name, context: context))
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), "exec"), ns)
        context = ns["foundations_member_portal"](SimpleNamespace(query_params={"tab":"history","week":"2"}), "valid")
        logs.assert_called_once_with(9,42)
        dashboard.assert_called_once_with(9,WEEK,["member records"],WEEK["start_date"],42)
        reflection.assert_called_once_with(42,9,1)
        self.assertEqual(context["history"]["weeks"], [WEEK])
        self.assertEqual(context["history"]["selected"][0], WEEK)
        self.assertEqual(context["history"]["selected"][2]["reflection"], "Private reflection")

    def test_portal_switches_on_first_day_after_programme_not_early(self):
        source = ROOT / "app/foundations_member.py"
        node = next(n for n in ast.parse(source.read_text()).body
                    if isinstance(n, ast.FunctionDef) and n.name == "foundations_member_portal")
        node.decorator_list=[]
        final = dict(WEEK,week_number=16,start_date=date(2027,5,3),end_date=date(2027,5,9))
        member = dict(cohort_id=9,client_id=42,enrollment_id=6,cohort_start_date=WEEK["start_date"])
        other = dict(member,cohort_id=10,enrollment_id=7,cohort_start_date=date(2027,5,17))
        members = {"9":member,"10":other}
        ns=dict(Request=object,_member_or_404=lambda token,req:members[req.query_params["cohort_id"]],
                get_foundations_members_by_client_token=lambda token:[member,other],
                get_foundations_weeks=lambda cid:[final] if cid==9 else [],
                get_onboarding=lambda *a:{},clock_state=lambda:SimpleNamespace(today=date(2027,5,10)),
                end_date=end_date,graduation_available=graduation_available,graduation_summary=graduation_summary, graduation_habits=graduation_habits,
                GRADUATION_QUESTIONS=GRADUATION_QUESTIONS,get_graduation=lambda eid:{"coach_message":"Final note"} if eid==6 else {},
                active_week=lambda *a:final if a[0] else None,logs=lambda *a:[],
                dashboard=lambda *a:ACTIVITY,get_foundations_reflection=lambda *a:None,
                progress_overview=progress_overview,show_onboarding_home=lambda *a:False,member_sessions=lambda *a:[],
                templates=SimpleNamespace(TemplateResponse=lambda name,context:context))
        exec(compile(ast.Module(body=[node],type_ignores=[]),str(source),"exec"),ns)
        archived=ns[node.name](SimpleNamespace(query_params={"cohort_id":"9"}),"token")
        self.assertEqual(archived["tab"],"graduation")
        self.assertEqual(archived["graduation"]["coach_message"],"Final note")
        self.assertTrue(archived["graduated"])
        fresh=ns[node.name](SimpleNamespace(query_params={"cohort_id":"10"}),"token")
        self.assertEqual(fresh["tab"],"this-week")
        self.assertFalse(fresh["graduated"])
        self.assertEqual(fresh["graduation"],{})

    def test_archived_member_tabs_do_not_offer_message_or_reflection_writes(self):
        for tab,form in (("community","Post to community"),("private","Send privately"),("week","Save reflection")):
            html=render(tab=tab,today=date(2027,5,10),graduated=True,
                        community_posts=[],private_messages=[])
            self.assertNotIn(form,html)
            self.assertIn("My Journey",html)
        self.assertNotIn('aria-label="Join Group coaching"',render(tab="week",today=date(2027,5,10),graduated=True))

    def test_past_sessions_are_not_joinable(self):
        html = render(today=date(2027, 1, 19))
        self.assertIn("Past session", html)
        self.assertNotIn('aria-label="Join Group coaching"', html)


if __name__ == "__main__":
    unittest.main()
