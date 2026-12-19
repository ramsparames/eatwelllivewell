import ast
from datetime import date, time
from pathlib import Path
import unittest
from unittest.mock import Mock

from app.foundations_sessions import validate_sessions, member_sessions, safe_meeting_url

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


class CapacityTest(unittest.TestCase):
    # Load only the SQL helper, avoiding database config/import at test time.
    # These tests assert decision branches, not PostgreSQL lock behavior.
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parents[1] / "app" / "database.py"
        tree = ast.parse(path.read_text())
        helper = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_enroll_foundations")
        ns = {}
        exec(compile(ast.Module(body=[helper], type_ignores=[]), str(path), "exec"), ns)
        cls.enroll = staticmethod(ns["_enroll_foundations"])

    def cursor(self, count, matches=()):
        cur = Mock()
        cur.fetchone.side_effect = [{"id": 1, "capacity": 10}, {"count": count}]
        cur.fetchall.return_value = list(matches)
        return cur

    def test_tenth_member_allowed(self):
        cur = self.cursor(9)
        self.assertTrue(self.enroll(cur, 12, "January"))
        self.assertIn("FOR UPDATE", cur.execute.call_args_list[0].args[0])
        self.assertIn("INSERT", cur.execute.call_args.args[0])

    def test_eleventh_member_blocked(self):
        cur = self.cursor(10)
        with self.assertRaisesRegex(ValueError, "full"):
            self.enroll(cur, 13, "January")
        self.assertFalse(any("INSERT" in call.args[0] for call in cur.execute.call_args_list))

    def test_existing_enrollment_is_idempotent(self):
        cur = self.cursor(10, [{"application_id": 12, "status": "enrolled"}])
        self.assertTrue(self.enroll(cur, 12, "January"))
        self.assertEqual(cur.execute.call_count, 2)

    def test_duplicate_email_blocked(self):
        cur = self.cursor(8, [{"application_id": 11, "status": "enrolled"}])
        with self.assertRaisesRegex(ValueError, "already enrolled"):
            self.enroll(cur, 12, "January")


if __name__ == "__main__":
    unittest.main()
