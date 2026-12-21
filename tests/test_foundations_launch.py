import ast
from datetime import date, time
from pathlib import Path
import unittest
import secrets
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
        self.assertTrue(self.enroll(cur, 12, "January"))
        self.assertIn("FOR UPDATE", cur.execute.call_args_list[0].args[0])
        self.assertEqual(len(self.statements(cur, "INSERT INTO foundations_enrollments")), 1)

    def test_eleventh_member_blocked(self):
        cur = self.cursor(10)
        with self.assertRaisesRegex(ValueError, "full"):
            self.enroll(cur, 13, "January")
        self.assertFalse(any("INSERT" in call.args[0] for call in cur.execute.call_args_list))

    def test_new_enrollment_creates_client_and_portal_in_same_transaction(self):
        cur = self.cursor(0)
        self.assertTrue(self.enroll(cur, 12, "January"))
        client = self.statements(cur, "INSERT INTO clients")
        self.assertEqual(len(client), 1)
        self.assertIn("ananya@example.com", client[0][1])
        self.assertIn(START, client[0][1])
        portal = self.statements(cur, "INSERT INTO client_portal_access")
        self.assertEqual(len(portal), 1)
        self.assertEqual(portal[0][1][0], 42)
        enrollment = self.statements(cur, "INSERT INTO foundations_enrollments")
        self.assertIn(42, enrollment[0][1])

    def test_existing_unlinked_enrollment_repairs_at_capacity(self):
        cur = self.cursor(10, [{"application_id": 12, "status": "enrolled", "client_id": None}])
        self.assertTrue(self.enroll(cur, 12, "January"))
        self.assertEqual(len(self.statements(cur, "INSERT INTO clients")), 1)
        self.assertEqual(len(self.statements(cur, "INSERT INTO client_portal_access")), 1)
        self.assertFalse(self.statements(cur, "COUNT(*) AS count"))

    def test_existing_linked_enrollment_is_idempotent(self):
        cur = self.cursor(10, [{"application_id": 12, "status": "enrolled", "client_id": 99}])
        self.assertTrue(self.enroll(cur, 12, "January"))
        self.assertFalse(self.statements(cur, "INSERT INTO clients"))
        portal = self.statements(cur, "INSERT INTO client_portal_access")
        self.assertEqual(portal[0][1][0], 99)
        self.assertIn("ON CONFLICT (client_id) DO NOTHING", portal[0][0])
        self.assertFalse(self.statements(cur, "COUNT(*) AS count"))

    def test_reuses_unambiguous_existing_client(self):
        cur = self.cursor(0, profiles=[{"id": 77}])
        self.assertTrue(self.enroll(cur, 12, "January"))
        self.assertFalse(self.statements(cur, "INSERT INTO clients"))
        self.assertEqual(self.statements(cur, "INSERT INTO client_portal_access")[0][1][0], 77)

    def test_ambiguous_client_profiles_are_not_linked(self):
        cur = self.cursor(0, profiles=[{"id": 77}, {"id": 78}])
        with self.assertRaisesRegex(ValueError, "multiple client profiles"):
            self.enroll(cur, 12, "January")
        self.assertFalse(self.statements(cur, "INSERT INTO client_portal_access"))
        self.assertFalse(self.statements(cur, "INSERT INTO foundations_enrollments"))

    def test_duplicate_email_blocked(self):
        cur = self.cursor(8, [{"application_id": 11, "status": "enrolled", "client_id": 99}])
        with self.assertRaisesRegex(ValueError, "already enrolled"):
            self.enroll(cur, 12, "January")
        self.assertFalse(self.statements(cur, "INSERT INTO clients"))


if __name__ == "__main__":
    unittest.main()
