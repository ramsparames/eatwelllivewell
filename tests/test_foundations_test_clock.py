from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import unittest
import sys
import ast
import hmac
from pathlib import Path

from app import foundations_test_clock as clock

START = date(2027, 1, 18)
ENV = {"FOUNDATIONS_TEST_MODE": "1", "DATABASE_URL": "postgresql://test",
       "FOUNDATIONS_TEST_DATABASE_URL": "postgresql://test",
       "RENDER_GIT_BRANCH": "foundations-launch-readiness"}


class TestClockTest(unittest.TestCase):
    def test_disabled_without_explicit_opt_in_and_database_confirmation(self):
        self.assertFalse(clock.test_mode_enabled({}))
        self.assertFalse(clock.test_mode_enabled(dict(ENV, FOUNDATIONS_TEST_MODE="0")))
        self.assertFalse(clock.test_mode_enabled(dict(ENV, FOUNDATIONS_TEST_DATABASE_URL="")))
        self.assertFalse(clock.test_mode_enabled(dict(ENV, DATABASE_URL="postgresql://other")))
        self.assertTrue(clock.test_mode_enabled(ENV))

    def test_production_guard(self):
        for branch in ["main", "backend", "master", "BACKEND"]:
            self.assertFalse(clock.test_mode_enabled(dict(ENV, RENDER_GIT_BRANCH=branch)))
        self.assertFalse(clock.test_mode_enabled(dict(ENV, APP_ENV="production")))

    def test_dates(self):
        self.assertEqual(clock.date_range(START), (date(2027, 1, 17), date(2027, 5, 10)))
        self.assertEqual(clock.validate_test_date("2027-01-18", START), START)
        self.assertEqual(clock.validate_test_date("2027-05-10", START), date(2027, 5, 10))
        for bad in ["", "nonsense", "2027-01-16", "2027-05-11"]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                clock.validate_test_date(bad, START)

    def test_disabled_clock_never_connects_and_cannot_write(self):
        db = SimpleNamespace(get_connection=MagicMock(side_effect=AssertionError("unexpected DB access")))
        with patch.dict(sys.modules, {"app.database": db}), patch.dict(clock.os.environ, {}, clear=True), patch.object(clock, "real_today", return_value=date(2026, 12, 20)):
            clock.initialize_test_clock()
            self.assertEqual(clock.clock_state().today, date(2026, 12, 20))
            with self.assertRaises(PermissionError):
                clock.save_test_date(START)
            db.get_connection.assert_not_called()

    def test_shared_read_and_write(self):
        db = SimpleNamespace(get_connection=MagicMock())
        cur = db.get_connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
        with patch.dict(sys.modules, {"app.database": db}), patch.dict(clock.os.environ, ENV, clear=True):
            clock.initialize_test_clock()
            self.assertIn("CREATE TABLE IF NOT EXISTS", cur.execute.call_args.args[0])
            cur.fetchone.return_value = None
            self.assertEqual(clock.clock_state().today, clock.real_today())
            clock.save_test_date(START)
            self.assertEqual(cur.execute.call_args.args[1], (START,))
            cur.fetchone.return_value = {"simulated_date": START}
            self.assertEqual(clock.clock_state().today, START)
            clock.save_test_date(None)
            self.assertEqual(cur.execute.call_args.args[1], (None,))
            cur.fetchone.return_value = {"simulated_date": None}
            self.assertEqual(clock.clock_state().today, clock.real_today())


class RouteDecisionTest(unittest.TestCase):
    """Exercise handler decisions with mocked dependencies, not a live HTTP/DB server."""
    class HTTPError(Exception):
        def __init__(self, status_code, detail=None):
            self.status_code = status_code
            super().__init__(detail)

    def handler(self, path, name, namespace):
        source = Path(__file__).resolve().parents[1] / path
        tree = ast.parse(source.read_text())
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
        node.decorator_list = []
        ns = dict(Request=object, Form=lambda value: value, HTTPException=self.HTTPError,
                  RedirectResponse=lambda url, status_code: (url, status_code), **namespace)
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), "exec"), ns)
        return ns[name]

    def test_coach_only_csrf_bound_set_and_reset(self):
        save = MagicMock()
        request = SimpleNamespace(session={"foundations_clock_csrf": "secret"})
        handler = self.handler("app/coach/foundations.py", "foundations_set_test_clock",
            dict(test_mode_enabled=lambda: True, coach_is_logged_in=lambda r: True,
                 hmac=hmac, _get_cohort=lambda request: {"id":1,"start_date": START},
                 _coach_redirect=lambda cohort: ("/dashboard/foundations?cohort_id=1",303), validate_test_date=clock.validate_test_date,
                 save_test_date=save))
        with self.assertRaises(self.HTTPError) as err:
            handler(request, "wrong", "2027-01-18")
        self.assertEqual(err.exception.status_code, 403)
        save.assert_not_called()
        self.assertEqual(handler(request, "secret", "2027-01-18")[1], 303)
        save.assert_called_with(START)
        handler(request, "secret", command="real")
        save.assert_called_with(None)
        handler.__globals__["coach_is_logged_in"] = lambda r: False
        with self.assertRaises(self.HTTPError) as err:
            handler(request, "secret", "2027-01-18")
        self.assertEqual(err.exception.status_code, 403)
        handler.__globals__["test_mode_enabled"] = lambda: False
        with self.assertRaises(self.HTTPError) as err:
            handler(request, "secret", "2027-01-18")
        self.assertEqual(err.exception.status_code, 404)

    def test_action_is_written_on_simulated_day_and_stale_page_refused(self):
        day = date(2027, 1, 19)
        save = MagicMock()
        handler = self.handler("app/foundations_member.py", "foundations_member_action",
            dict(_member_or_404=lambda token, request: {"cohort_id": 1, "client_id": 2},
                 _member_redirect=lambda *a: ("/foundations/member/test?cohort_id=1&tab=this-week",303),
                 get_foundations_week=lambda c,w: {"published": True, "start_date": START, "end_date": date(2027, 1, 24)},
                 clock_state=lambda: clock.ClockState(True, date(2026, 12, 20), day),
                 action_specs=lambda *args: [{"id": 3, "frequency": "daily"}],
                 logs=lambda *args: [], dashboard=lambda *args: {"daily": [{"id": 3}]}, save_log=save))
        with self.assertRaises(self.HTTPError) as err:
            handler(None, "test", 3, 1, True, "2027-01-18")
        self.assertEqual(err.exception.status_code, 409)
        save.assert_not_called()
        self.assertEqual(handler(None, "test", 3, 1, True, "2027-01-19")[1], 303)
        save.assert_called_once_with(1, 2, 3, day, True)


if __name__ == "__main__":
    unittest.main()
