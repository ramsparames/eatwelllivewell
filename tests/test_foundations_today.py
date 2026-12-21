"""Render checks for the member workspace (no database needed)."""
from datetime import date, time, timedelta
from pathlib import Path
from types import SimpleNamespace
import unittest
from jinja2 import Environment, FileSystemLoader, select_autoescape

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
              today_done=False, week_count=0)
ACTIVITY = dict(daily=[ACTION], weekly=[], once=[], done=0, total=1, days=[])


def render(tab="this-week", today=date(2027, 1, 18), week=WEEK, reflection=None, progress=None, **kwargs):
    env = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape())
    return env.get_template("foundations/member_portal.html").render(
        member=dict(name="Test member"), tz_label="IST", tab=tab,
        current_week=week, selected_week=week, weeks=[week] if week else [],
        sessions=SESSIONS, activity=ACTIVITY, today=today, reflection=reflection,
        request=SimpleNamespace(path_params=SimpleNamespace(access_token="test"),
                                query_params={}), progress=progress or [], **kwargs)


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

    def test_past_sessions_are_not_joinable(self):
        html = render(today=date(2027, 1, 19))
        self.assertIn("Past session", html)
        self.assertNotIn('aria-label="Join Group coaching"', html)


if __name__ == "__main__":
    unittest.main()
