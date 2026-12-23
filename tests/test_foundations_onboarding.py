from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, MagicMock, patch
import sys
import ast
import unittest
from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT = Path(__file__).resolve().parents[1]

class OnboardingTest(unittest.TestCase):
    def test_five_steps_and_saved_profile(self):
        from app.foundations_onboarding import onboarding_state
        self.assertEqual(onboarding_state(None)["count"], 0)
        state = onboarding_state(dict(welcome_done=True, routine_done=True,
            community_done=True, support_done=True, profile_goal="Build strength"))
        self.assertEqual(state["count"], 5)
        self.assertEqual(state["status"], "Ready")
        self.assertEqual(state["profile_goal"], "Build strength")

    def test_prelaunch_even_if_week_is_published(self):
        from app.foundations_onboarding import show_onboarding_home
        start = date(2027,1,18)
        self.assertTrue(show_onboarding_home(date(2027,1,17), start, True))
        self.assertTrue(show_onboarding_home(start, start, False))
        self.assertFalse(show_onboarding_home(start, start, True))

    def test_private_profile_validation(self):
        from app.foundations_onboarding import validate_profile
        self.assertEqual(validate_profile("  feel stronger ", "work", "")[0], "feel stronger")
        for bad in [" ", "x"*2001]:
            with self.assertRaises(ValueError):
                validate_profile(bad, "", "")

    def test_member_handler_uses_authenticated_enrollment(self):
        tree = ast.parse((ROOT / "app/foundations_member.py").read_text())
        handler = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                       and n.name == "foundations_member_onboarding")
        handler.decorator_list = []
        save = Mock()
        class HTTPError(Exception):
            pass
        ns = dict(Request=object, Form=lambda x: x, HTTPException=HTTPError,
            RedirectResponse=lambda url,status_code: (url,status_code),
            _member_or_404=lambda token, request: {"enrollment_id": 7, "client_id": 13},
            _archive_guard=lambda m: None, _member_redirect=lambda *a: ("ok",303),
            save_onboarding_step=save, save_onboarding_profile=Mock())
        exec(compile(ast.Module(body=[handler],type_ignores=[]),"member.py","exec"),ns)
        ns["foundations_member_onboarding"](None,"token","welcome",True)
        save.assert_called_once_with(7,13,"welcome",True)

    def test_step_and_profile_writes_are_scoped_and_do_not_overwrite_each_other(self):
        from app.foundations_onboarding import save_onboarding_step, save_onboarding_profile
        db = SimpleNamespace(get_connection=MagicMock())
        cur = db.get_connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
        cur.rowcount = 1
        with patch.dict(sys.modules, {"app.database":db}):
            save_onboarding_step(7,13,"welcome",True)
            sql, params = cur.execute.call_args.args
            self.assertEqual(params, (True,7,13))
            self.assertIn("status='enrolled'", sql)
            self.assertIn("SET welcome_done=EXCLUDED.welcome_done", sql)
            with self.assertRaisesRegex(ValueError,"Invalid onboarding step"):
                save_onboarding_step(7,13,"profile",True)
            save_onboarding_profile(7,13,"goal","routine","support")
            sql, params = cur.execute.call_args.args
            self.assertEqual(params, ("goal","routine","support",7,13))
            self.assertNotIn("welcome_done",sql)
            cur.rowcount=0
            with self.assertRaisesRegex(ValueError,"no longer active"):
                save_onboarding_step(7,13,"routine",True)

    def test_coach_view_displays_only_focused_member_answers(self):
        from app.foundations_onboarding import onboarding_state
        from jinja2 import ChoiceLoader, DictLoader
        env = Environment(loader=ChoiceLoader([DictLoader({"coach/base.html":"{% block content %}{% endblock %}"}),
                FileSystemLoader(ROOT/"templates")]),autoescape=select_autoescape())
        first = dict(name="Ananya",client_id=13,enrollment_status="enrolled",
                     onboarding=onboarding_state({"profile_goal":"Private goal A"}),messages=[])
        second = dict(name="Another",client_id=14,enrollment_status="enrolled",
                     onboarding=onboarding_state({"profile_goal":"Private goal B"}),messages=[])
        html = env.get_template("coach/foundations_cohort.html").render(
            cohort={"name":"January","capacity":10,"enrolled_count":2}, members=[first,second],
            today=date(2027,1,17), weeks=[], focused=first, selected=None, test_controls=None)
        self.assertIn("Private goal A",html)
        self.assertNotIn("Private goal B",html)
        self.assertIn("1/5",html)

    def test_welcome_screen_replaces_week_actions(self):
        from app.foundations_onboarding import onboarding_state
        env = Environment(loader=FileSystemLoader(ROOT/"templates"),autoescape=select_autoescape())
        html = env.get_template("foundations/member_portal.html").render(
            member={"name":"Ananya"}, tz_label="IST", tab="this-week",
            onboarding=onboarding_state(None), onboarding_home=True,
            onboarding_start=date(2027,1,18), onboarding_sessions=[], today=date(2027,1,17),
            request=SimpleNamespace(path_params=SimpleNamespace(access_token="test"),query_params={}))
        self.assertIn("Let’s get you ready",html)
        self.assertIn("18 January 2027",html)
        self.assertIn("Save your answers",html)
        self.assertNotIn("Your week is not open yet",html)
        self.assertNotIn("Your actions",html)

if __name__ == "__main__":
    unittest.main()
