from datetime import date, timedelta
from pathlib import Path
from unittest import TestCase
from types import SimpleNamespace
import ast
from jinja2 import Environment, ChoiceLoader, DictLoader, FileSystemLoader, select_autoescape
from app.foundations_onboarding import onboarding_state

ROOT = Path(__file__).resolve().parents[1]
START = date(2027, 1, 18)
WEEK = dict(week_number=1, title="Where am I now?", start_date=START,
            end_date=START+timedelta(days=6), published=True)

def member(name, cid, done=1, needs_reply=False):
    days = [dict(date=START+timedelta(days=i), due=2, done=done if i==0 else 0,
                 updates=1 if i==0 else 0, future=i>0) for i in range(7)]
    return dict(name=name, client_id=cid, enrollment_status="enrolled",
                activity=dict(days=days,daily=[],weekly=[],once=[]),
                progress_summary=dict(daily_done=done,daily_due=2,commitments_done=0,commitments_total=0,
                                      last_logged=START), onboarding=onboarding_state(None),
                needs_reply=needs_reply, needs_attention=needs_reply, needs_reflection=False, needs_check=False, updated_today=True,
                reflection=None, messages=[dict(sender_type="member",body=f"Private message {name}")],
                portal_url=f"/foundations/member/test-{cid}", note=f"Private note {name}")

def render(members, focused=None, view="progress", cohort=None, today=START, **kw):
    env=Environment(loader=ChoiceLoader([DictLoader({"coach/base.html":"{% block content %}{% endblock %}"}),
                    FileSystemLoader(ROOT/"templates")]),autoescape=select_autoescape())
    return env.get_template("coach/foundations_cohort.html").render(
        cohort=cohort or dict(name="January cohort", enrolled_count=len(members), capacity=10),
        members=members,weeks=[WEEK],selected=WEEK,current=WEEK,today=today,
        focused=focused,member_view=view,week_dates=[START+timedelta(days=i) for i in range(7)],
        test_controls=None, **kw)

class CoachWorkspaceTest(TestCase):
    def test_overview_dates_and_member_updates_without_private_details(self):
        html=render([member("Ananya",1), member("Maya",2,2,True)])
        self.assertIn('18 Jan – 24 Jan 2027',html)
        self.assertIn('datetime="2027-01-18">18 Jan</time>',html)
        self.assertIn('datetime="2027-01-24">24 Jan</time>',html)
        self.assertIn("Ananya",html)
        self.assertIn("Maya",html)
        self.assertIn("Question to reply",html)
        self.assertNotIn("Private message Maya",html)
        self.assertNotIn("Private note Ananya",html)
        self.assertEqual(html.count('class="fc-member-row"'),2)

    def test_date_visible_on_cohort_and_focused_member_headers(self):
        a=member("Ananya",1)
        for html in (render([a]), render([a],focused=a,view="messages")):
            self.assertIn('class="programme-today"', html)
            self.assertIn('<time datetime="2027-01-18">Monday, 18 January 2027</time>',html)
        self.assertIn("Simulated today", render([a],test_clock=SimpleNamespace(enabled=True,simulated=START,today=START)))

    def test_date_on_planning_and_curriculum(self):
        env=Environment(loader=ChoiceLoader([DictLoader({"coach/base.html":"{% block content %}{% endblock %}"}),
                        FileSystemLoader(ROOT/"templates")]),autoescape=select_autoescape())
        for planning in (True,False):
            html=env.get_template("coach/foundations_workspace.html").render(
                planning=planning,weeks=[],selected_week=None,test_controls=None,
                test_clock=SimpleNamespace(enabled=True,simulated=START,today=START))
            self.assertIn('class="programme-today"',html)
            self.assertIn('<time datetime="2027-01-18">Monday, 18 January 2027</time>',html)

    def test_member_messages_view_only_selected_member(self):
        a,b=member("Ananya",1),member("Maya",2)
        html=render([a,b],focused=a,view="messages")
        self.assertIn("Private message Ananya",html)
        self.assertNotIn("Private message Maya",html)
        self.assertNotIn("Private note Ananya",html)
        self.assertIn("Send reply",html)
        self.assertIn("Back to all members",html)
        self.assertNotIn('class="fc-member-row"',html)

    def test_attention_filter_hides_members_without_pending_followups(self):
        html=render([member("Ananya",1),member("Maya",2,needs_reply=True)],attention_only=True)
        self.assertNotIn("Ananya →",html)
        self.assertIn("Maya →",html)
        self.assertIn("Question to reply",html)

    def test_completed_cohort_shows_reviews_without_live_metrics(self):
        a,b=member("Ananya",1),member("Maya",2)
        a["graduation"]={"reflection":{"proud":"My private answer"},"submitted_at":START,"coach_message":"Private final review"}
        a["graduation_review_status"]="Review sent"
        b["graduation_review_status"]="Review pending"
        b["graduation"]={}
        cohort=dict(id=2,name="January cohort",start_date=START,enrolled_count=2,capacity=10)
        html=render([a,b], cohort=cohort,today=date(2027,5,10),completed=True,can_graduate=True,
                    cohort_status="Completed",programme_end=date(2027,5,9),cohorts=[dict(cohort,lifecycle="Completed")])
        self.assertIn("Final reviews sent",html)
        self.assertIn("Review pending",html)
        self.assertNotIn("Logged today",html)
        self.assertNotIn("Private final review",html)
        self.assertNotIn("My private answer",html)
        self.assertIn("cohort_id=2",html)

    def test_focused_final_review_only_shows_selected_member(self):
        from app.foundations_cohorts import GRADUATION_QUESTIONS
        a,b=member("Ananya",1),member("Maya",2)
        a["graduation"]={"reflection":{"proud":"I feel stronger"},"submitted_at":START,"reflection_revision":1,"coach_message":"Well done"}
        a["graduation_habits"]={"daily":[dict(body="Breakfast",done=1,not_done=1,no_log=5,weeks=[1])],"weekly":[],"once":[]}
        b["graduation"]={"reflection":{"proud":"Maya private"}}
        a["graduation_stats"]=dict(days_logged=2,actions_completed=3,reflections=1)
        cohort=dict(id=2,name="January cohort",start_date=START,enrolled_count=2,capacity=10)
        html=render([a,b],focused=a,view="graduation",cohort=cohort,completed=True,can_graduate=True,
                    graduation_questions=GRADUATION_QUESTIONS)
        self.assertIn("I feel stronger",html)
        self.assertIn("Well done",html)
        self.assertIn("Breakfast",html)
        self.assertIn("5 no log",html)
        self.assertIn("Reopen reflection for editing",html)
        self.assertNotIn("Maya private",html)
        self.assertIn("/dashboard/foundations/member/1/graduation?cohort_id=2",html)
        a["graduation"].pop("submitted_at")
        html=render([a,b],focused=a,view="graduation",cohort=cohort,completed=True,can_graduate=True,graduation_questions=GRADUATION_QUESTIONS)
        self.assertNotIn("I feel stronger",html)
        self.assertNotIn("Reopen reflection for editing",html)

    def test_progress_retains_action_personalisation_and_dates(self):
        a=member("Ananya",1)
        a["activity"]["daily"]=[dict(id=7,body="Practice habit",week_count=1,
                day_states=["done"]+["future"]*6)]
        html=render([a],focused=a,view="progress")
        self.assertIn("Practice habit",html)
        self.assertIn('datetime="2027-01-24">24 Jan</time>',html)
        self.assertIn('/dashboard/foundations/member/1/setting',html)
        self.assertNotIn("Private message Ananya",html)

    def test_week_progress_uses_elapsed_days_and_commitments(self):
        tree=ast.parse((ROOT/"app/coach/foundations.py").read_text())
        node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="_member_progress")
        ns={}
        exec(compile(ast.Module(body=[node],type_ignores=[]),"coach.py","exec"),ns)
        activity=member("Ananya",1)["activity"]
        activity["weekly"]=[dict(count=1,target=2),dict(count=2,target=2)]
        activity["once"]=[dict(count=1,target=1)]
        records=[{"action_date":START},{"action_date":START+timedelta(days=1)}]
        result=ns["_member_progress"](activity,records,START)
        self.assertEqual(result["daily_done"],1)
        self.assertEqual(result["daily_due"],2)
        self.assertEqual(result["commitments_done"],2)
        self.assertEqual(result["commitments_total"],3)
        self.assertEqual(result["last_logged"],START)
